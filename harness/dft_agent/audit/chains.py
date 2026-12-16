"""Compare two saved, complete Tessent report_scan_cells -all sections, without evaluating Tcl."""

import hashlib
import re
from collections import defaultdict

from dft_agent.audit.jobs import _native
from dft_agent.core.errors import require
from dft_agent.core.files import stable_stream
from dft_agent.core.text import clean

_TRACE = re.compile(r"//\s+Chain = (\S+) successfully traced with scan_cells = (\d{1,9})\.")
_TOTAL = re.compile(r"//\s+(\d{1,9}) scan cells? have been identified in (\d{1,9}) scan chains?\.")
_COMMAND = re.compile(r"//\s+command:\s+(.+)")
_MODE = re.compile(r"import_scan_mode\s+(\w+)(?:\s+-fast_capture_mode\s+(on|off))?")
_MAX_ROWS = 500000


def _table(path):
    facts = _native(path)
    require(
        facts["exit"] == 0
        and facts["normal_exit"]
        and facts["checked_drc"]
        and not facts["error_count"]
        and facts["tessent"]
        and facts["design"]
        and facts["scan_mode"],
        "需要同次完整的 Tessent 扫描报告、DRC、模式和退出码",
    )
    digest = hashlib.sha256()
    counts, totals, modes = {}, [], []
    cells = defaultdict(dict)
    design_count = sections = header = size = 0
    active = False
    with stable_stream(path.parent.resolve(strict=True), path.name) as src:
        for number, raw in enumerate(iter(lambda: src.readline(2**20 + 1), b""), 1):
            require(len(raw) <= 2**20, "单行扫描报告超过 1 MiB")
            digest.update(raw)
            line = raw.decode("utf-8", "strict").strip()
            if not line:
                continue
            cmd = _COMMAND.fullmatch(line)
            if cmd:
                active = cmd[1] == "report_scan_cells -all"
                sections += int(active)
                design_count += int(cmd[1].startswith("set_current_design "))
                if cmd[1].startswith("import_scan_mode "):
                    m = _MODE.fullmatch(cmd[1])
                    require(m, "需要明确的 import_scan_mode 命令")
                    modes.append(m.groups())
                continue
            if active:
                if line.startswith("cell#"):
                    require(
                        "instance_name" in line and "shift_clock" in line and "gate#" in line,
                        "扫描表头不支持",
                    )
                    header += 1
                    continue
                if line.startswith(("---", "SHADOW ", "TLA ", "COPY ", "SCI TLA ")):
                    continue
                fields = line.split()
                require(
                    len(fields) == 12
                    and fields[2] == "MASTER"
                    and fields[0].isascii()
                    and fields[0].isdigit()
                    and len(fields[0]) <= 9
                    and fields[5].isdigit()
                    and fields[9].startswith("/")
                    and all(all(32 < ord(c) < 127 for c in v) for v in fields),
                    f"L{number} 需要标准的 MASTER 行或已知辅助行",
                )
                position, chain = int(fields[0]), fields[1]
                rows = cells[chain]
                # A library sub-chain can have several MASTER rows under one external instance.
                # Keep the internal name and pin pair. Numeric gate ids are session-local.
                identity = tuple(fields[9:12])
                require(position == len(rows) and identity not in rows, f"L{number} 单元编号不连续或标识重复")
                props = tuple(fields[3:5] + fields[6:9])
                rows[identity] = (position, number, props)
                size += 1
                require(size <= _MAX_ROWS, "单份报告超过 500000 个 MASTER，需缩小复核范围")
                continue
            traced = _TRACE.fullmatch(line)
            if traced:
                require(traced[1] not in counts and len(counts) < _MAX_ROWS, "需要单次完整的追链结果")
                counts[traced[1]] = int(traced[2])
            total = _TOTAL.fullmatch(line)
            if total:
                totals.append(tuple(map(int, total.groups())))
    require(digest.hexdigest() == facts["sha256"], "扫描报告在读取中变化")
    require(
        design_count == sections == header == len(modes) == 1 and modes[0][0] == facts["scan_mode"],
        "每份日志需要单个设计、模式和一次 report_scan_cells -all",
    )
    require(
        size and totals == [(size, len(cells))] and counts == {k: len(v) for k, v in cells.items()},
        "逐链追踪、总计与 MASTER 行数不一致",
    )
    return (
        facts,
        cells,
        dict(sha256=digest.hexdigest(), chains=len(cells), cells=size, fast_capture=modes[0][1]),
    )


def _diff(name, a, b, show, remaining):
    shared = a.keys() & b.keys()
    left = [k for k in a if k in shared]
    right = [k for k in b if k in shared]
    changed = sum(a[k][2] != b[k][2] for k in shared)
    if len(shared) == len(a) == len(b) and left == right and not changed:
        return None
    examples = []

    def add(kind, rows, key):
        if len(examples) >= remaining:
            return
        pos, line, _ = rows[key]
        item = dict(side=kind, line=line, position=pos)
        if show:
            item.update(instance=key[0], subcell=key[1], pins=key[2])
        examples.append(item)

    for kind, rows in (("left", a), ("right", b)):
        for k in rows:
            if k not in shared:
                add(kind, rows, k)
    for lkey, rkey in zip(left, right):
        if lkey != rkey or a[lkey][2] != b[lkey][2]:
            add("left", a, lkey)
            add("right", b, lkey)
    first = next(iter(a.values() if a else b.values()))
    r = dict(
        left_length=len(a),
        right_length=len(b),
        only_left=len(a) - len(shared),
        only_right=len(b) - len(shared),
        order_changed=left != right,
        properties_changed=changed,
        first_line=first[1],
        source="left" if a else "right",
        examples=examples,
    )
    if show:
        r["chain"] = name
    return r


def compare(args):
    require(1 <= args.limit <= 100, "显示数量应为 1 至 100")
    lf, a, left = _table(args.left)
    rf, b, right = _table(args.right)
    require(lf["tessent"] == rf["tessent"] and lf["design"] == rf["design"], "两份报告的设计或工具版本不同")
    names = list(a) + [k for k in b if k not in a]
    remaining = args.limit
    changes = []
    count = 0
    for name in names:
        row = _diff(name, a.get(name, {}), b.get(name, {}), args.names, remaining)
        if row:
            count += 1
            if len(changes) < args.limit:
                changes.append(row)
                remaining -= len(row["examples"])
    return dict(
        schema=1,
        left=left,
        right=right,
        tessent=lf["tessent"],
        same_scan_mode=lf["scan_mode"] == rf["scan_mode"],
        same_atpg_mode=(lf["atpg_mode"] == rf["atpg_mode"] if lf["atpg_mode"] and rf["atpg_mode"] else None),
        changed_chains=count,
        unchanged_chains=len(names) - count,
        changes=changes,
        names_included=args.names,
        signoff_granted=False,
        site_verified=False,
        execution_authorized=False,
    )


def render(r):

    lines = ["DFT  /  逐链对照  /  MASTER"]
    for key, label in (("left", "左"), ("right", "右")):
        job = r[key]
        lines.append(
            f"{label}  fast_capture {job['fast_capture'] or '未明确'}  {job['chains']} 条链  {job['cells']} 个单元"
        )
    lines.append(
        f"变化 {r['changed_chains']} 条  ·  相同 {r['unchanged_chains']} 条  ·  列出 {len(r['changes'])} 条"
    )
    for c in r["changes"]:
        caption = clean(c.get("chain", c["source"] + f" L{c['first_line']}"))
        lines.append(
            f"{caption}  {c['left_length']} → {c['right_length']}  仅左 {c['only_left']}  仅右 {c['only_right']}  "
            f"共有单元相对顺序{'变化' if c['order_changed'] else '相同'}  属性变化 {c['properties_changed']}"
        )
        for s in c["examples"]:
            label = "左" if s["side"] == "left" else "右"
            detail = clean(" ".join(s[k] for k in ("instance", "subcell", "pins"))) if "instance" in s else ""
            lines.append(f"  {label} L{s['line']}   位置 {s['position']}   {detail}".rstrip())
    if not r["names_included"]:
        lines.append("默认省略链名和路径。可信环境可加 --names。")
    lines.append("只核对同名链的 MASTER 单元及报告属性。未验证网表、模式意图、时序或功能等价，未签核。")
    return "\n".join(lines) + "\n"
