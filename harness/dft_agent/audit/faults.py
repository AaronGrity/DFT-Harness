"""Reconcile an explicitly named, uncollapsed Tessent fault list against final total counts."""

import gzip
import hashlib
import re
import zlib
from collections import Counter
from contextlib import nullcontext

from dft_agent.audit.jobs import _native
from dft_agent.core.errors import require
from dft_agent.core.files import stable_stream
from dft_agent.core.text import clean
from dft_agent.diagnostics.coverage import FAULT_CLASSES, FAULT_SUBCLASSES

_HEADER = (
    r"FaultInformation\s*\{",
    r"version\s*:\s*1\s*;",
    r"FaultType\s*\((Stuck|Transition)\)\s*\{",
    r"FaultList\s*\{",
    r"FaultCollapsing\s*:\s*FALSE\s*;",
    r"Format\s*:\s*Identifier,\s*Class,\s*Location\s*;",
    r'Instance\s*\(""\)\s*\{',
)
_ROW = re.compile(r'([01]),\s*([A-Z]{2}(?:\.[A-Z0-9_]{1,32})?),\s*"(/[^"\x00-\x1f\x7f]+)";')
_CATEGORIES = FAULT_CLASSES | FAULT_SUBCLASSES["UC+UO"] | {"AU." + sub for sub in FAULT_SUBCLASSES["AU"]}


def _parts(name):
    parts = name.split("/")
    require(parts[0] == "" and all(p not in ("", ".", "..") for p in parts[1:]), "需要完整的 / 层级路径")
    return tuple(parts[1:])


def _rows(src, model):
    """Only a single root instance, v1 and the observed three-field format are supported."""
    phase = end = size = number = 0
    last = None
    while True:
        raw = src.readline(65537)
        if not raw:
            break
        size += len(raw)
        number += 1
        require(size <= 2**31 and len(raw) <= 65536, "清单超过 2 GiB 或单行超过 64 KiB")
        line = raw.decode("ascii").strip()
        if not line:
            continue
        if phase < len(_HEADER):
            matched = re.fullmatch(_HEADER[phase], line)
            require(matched, f"L{number} 需要未折叠的单实例 FaultInformation v1 清单")
            if phase == 2:
                require(matched[1].lower() == model, "清单与报告的故障模型不一致")
            phase += 1
        elif line == "}":
            end += 1
        else:
            found = _ROW.fullmatch(line)
            require(found and not end, f"L{number} 故障行格式不支持")
            value, code, location = found.groups()
            eq = code == "EQ"
            # EQ inherits the representative class, never the representative location.
            if not eq:
                last = code
            require(last and last.partition(".")[0] in FAULT_CLASSES, f"L{number} 无有效代表故障或类别")
            yield number, last, _parts(location)[:-1], value, eq
    require(phase == len(_HEADER) and end == 4, "故障清单结束不完整")


def _selected(category, code):
    if category in FAULT_CLASSES:
        return code.partition(".")[0] == category
    if category in FAULT_SUBCLASSES["UC+UO"]:
        return code in ("UC." + category, "UO." + category)
    return code == ("AU" if category == "AU.Unclassified" else category)


def _reconcile(facts, classes, subclasses):
    total = facts["faults"].get("total")
    require(sum(classes.values()) == total and total, "清单行数与 FU(total) 不符")
    summary = {k: v.get("total") for k, v in facts["fault_classes"].items()}
    require(
        all(type(n) is int for n in summary.values())
        and classes == Counter({k: n for k, n in summary.items() if n}),
        "清单与报告的父类计数不一致，或报告缺少 total 列",
    )
    for parent, values in facts["fault_subclasses"].items():
        for sub, count in values.items():
            label = sub if parent == "UC+UO" else parent + "." + sub
            observed = sum(n for code, n in subclasses.items() if _selected(label, code))
            require(count.get("total") == observed, "清单与报告的子类计数不符 " + label)
    return total


def localize(args):
    require(
        1 <= args.depth <= 16 and 1 <= args.limit <= 100 and args.min_faults >= 1,
        "请检查层数、分组个数与最小样本数",
    )
    require(args.category in _CATEGORIES, "故障类可选 " + "、".join(sorted(_CATEGORIES)))
    prefix = () if args.prefix == "/" else _parts(args.prefix)
    info = _native(args.log)
    require(
        info["exit"] == 0
        and info["normal_exit"]
        and not info["error_count"]
        and info["fault_model"]
        and info["atpg_test_patterns"],
        "请提供同次完整的 ATPG 报告与退出记录",
    )
    classes, subclasses = Counter(), Counter()
    groups = {}
    scope = selected = eq_count = 0
    path = args.faults_file
    digest = hashlib.sha256()
    try:
        with stable_stream(path.parent.resolve(strict=True), path.name) as raw:
            for chunk in iter(lambda: raw.read(2**20), b""):
                digest.update(chunk)
            raw.seek(0)
            compressed = raw.peek(2)[:2] == b"\x1f\x8b"
            with gzip.GzipFile(fileobj=raw, mode="rb") if compressed else nullcontext(raw) as src:
                for n, code, parts, polarity, eq in _rows(src, info["fault_model"]):
                    eq_count += int(eq)
                    classes[code.partition(".")[0]] += 1
                    subclasses[code] += 1
                    if parts[: len(prefix)] != prefix:
                        continue
                    scope += 1
                    key = parts[: len(prefix) + args.depth]
                    group = groups.setdefault(key, [0, 0, 0, 0, 0])
                    require(
                        len(groups) <= 100000 and len(subclasses) <= 2048,
                        "分组过多，请缩小 --depth 或指定 --prefix",
                    )
                    group[0] += 1
                    if _selected(args.category, code):
                        selected += 1
                        group[1] += 1
                        group[2 + int(polarity)] += 1
                        if not group[4]:
                            group[4] = n
    except (UnicodeDecodeError, gzip.BadGzipFile, EOFError, zlib.error):
        raise ValueError("故障清单压缩或编码无效") from None
    total = _reconcile(info, classes, subclasses)
    require(scope, "清单中没有匹配该层级的故障")

    def key(item):
        path, (all_rows, count, *rest) = item
        return (-(count / all_rows) if args.sort == "ratio" else -count, -count, path)

    rows = []
    for group, (all_rows, count, zeros, ones, first) in sorted(groups.items(), key=key):
        if not count or all_rows < args.min_faults:
            continue
        row = dict(
            total=all_rows,
            selected=count,
            identifier_0=zeros,
            identifier_1=ones,
            first_line=first,
            pct_of_group=round(100 * count / all_rows, 5),
            pct_of_selected=round(100 * count / selected, 5),
        )
        if args.names:
            row["instance"] = "/" + "/".join(group)
        rows.append(row)
        if len(rows) == args.limit:
            break
    return dict(
        schema=1,
        scope="local_fault_counts",
        fault_model=info["fault_model"],
        category=args.category,
        total=total,
        scoped_total=scope,
        selected=selected,
        equivalent_rows=eq_count,
        groups=rows,
        omitted_selected=selected - sum(r["selected"] for r in rows),
        depth=args.depth,
        log_sha256=info["sha256"],
        fault_list_sha256=digest.hexdigest(),
        names_included=args.names,
        site_verified=False,
        execution_authorized=False,
        signoff_granted=False,
    )


def render(result):

    lines = [
        f"DFT  /  {result['fault_model']}  /  {result['category']}",
        f"FU(total) {result['total']}  ·  其中 EQ {result['equivalent_rows']}  ·  所选范围 {result['selected']} / {result['scoped_total']}",
        "组内占比     选中 / 组内 FU      首条所在行    实例",
    ]
    for i, r in enumerate(result["groups"], 1):
        instance = clean(r.get("instance", f"#{i}"))
        lines.append(
            f"{r['pct_of_group']:7.2f}%  {r['selected']:7} / {r['total']:<9} L{r['first_line']:<10}  {instance}"
        )
    lines.append(f"未列出的选中故障 {result['omitted_selected']}。按故障位置分组，EQ 沿用代表故障类别。")
    if not result["names_included"]:
        lines.append("默认隐藏实例路径。在可信终端加 --names 查看。")
    lines.append(
        "仅对照故障模型、总量和已报告的分类计数，未认证来源。组内占比不能代替覆盖率或根因判断。未签核。"
    )
    return "\n".join(lines) + "\n"
