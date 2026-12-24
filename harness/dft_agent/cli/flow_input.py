"""Normalize authorized CLI and MCP choices before calling the shared Flow compiler."""

import hashlib
import re
from pathlib import Path

from dft_agent.core.errors import require


def _params(args):
    from dft_agent.flow.spec import FILES

    fields = (
        "top",
        "version",
        "release",
        "input",
        "level",
        "manufacture",
        "topology",
        "tsdb",
        "design_id",
        "scan_mode",
        "repair_mode",
        *FILES,
    )
    given = {k: getattr(args, k) for k in fields if getattr(args, k) is not None}
    if args.project_name is not None:
        given["project"] = args.project_name
    for name, dest in (("mode", "modes"), ("site", "site"), ("signal", "signals")):
        for value in getattr(args, name) or []:
            k, sep, v = value.partition("=")
            table = given.setdefault(dest, {})
            require(sep and k and v and k not in table, "请使用唯一的 --" + name + " 名称=值")
            table[k] = v
    for k in ("features", "faults"):
        value = getattr(args, k)
        if value:
            require(len(value) == 1, f"{k} 请一次列完并用逗号分隔")
            given[k] = [x.strip().lower() for x in value[0].split(",")]
    for pair in args.clock or []:
        name, sep, n = pair.partition("=")
        table = given.setdefault("clocks", {})
        require(
            sep and name not in table and re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", n),
            "请使用唯一的 --clock 引脚=周期，单位 ns",
        )
        table[name] = float(n) if "." in n else int(n)
    return given


def _merge(base, facts):
    merged = dict(base)
    for k, v in facts.items():
        if k in ("modes", "signals", "clocks", "site", "counts") and isinstance(base.get(k), dict):
            require(
                all(name not in base[k] or base[k][name] == val for name, val in v.items()),
                "与 --spec 中的 " + k + " 冲突，请更新需求副本",
            )
            merged[k] = {**base[k], **v}
        else:
            require(base.get(k) in (None, [], {}, v), "命令行与 --spec 冲突，请更新需求副本")
            merged[k] = v
    return merged


def inventory_exclusions(args):
    """Keep the operator's review out of both discovery and host file selectors."""
    paths = tuple(getattr(args, "exclude_output", ()))
    review = getattr(args, "expert_review", None)
    return paths if review is None else (*paths, Path(review).absolute())


def _check_review_paths(root, path, report):
    # A fixed input, recipe or nested filelist can bypass candidate selection.
    used = {item["path"] for key in ("sources", "issues", "evidence")
            for item in report[key] if "path" in item}
    for key in ("rtl", "libraries", "memory_libraries"):
        used.update(report["facts"].get(key, ()))
    require(all(root / name != path for name in used), "站点审阅材料不能兼作设计输入")


def collect(args):
    from dft_agent.core.files import read_json
    from dft_agent.flow.draft import compile_design, import_design
    from dft_agent.project.profiles import profile

    facts = _params(args)
    assisted = args.discover or getattr(args, "operation", None) == "discover"
    active = getattr(args, "expert_review", None) is not None
    require(active == (getattr(args, "expert_sha256", None) is not None), "站点文件和摘要必须配对")
    require(
        assisted
        or not any(
            (
                args.filelist,
                args.filelist_base,
                args.recipe,
                args.sdc_unit,
                args.no_auto_sdc,
                args.unit,
                args.method_card,
                active,
                getattr(args, "require_review", None),
                getattr(args, "proposal_sha256", None),
            )
        ),
        "工程盘点选项须配合 --discover 使用",
    )
    require(not (args.project is not None and assisted), "已有工程请用 -p 复核，重新盘点 RTL 请另用 --spec")
    root = (args.root or Path.cwd()).resolve(strict=True)
    require(root.is_dir(), "工程根目录不可用")
    source = None
    if args.project is not None:
        if args.project not in ("ssn", "stack"):
            read_json(Path(args.project), 8 * 2**20)
        root, original = profile(args.project, args.root)
        if original.get("schema") == 2 and not original.get("intent", {}).get("goals"):
            require(
                not original.get("synthetic")
                and len(original.get("instances", [])) == 1
                and not any(
                    original.get(k)
                    for k in ("assembly", "sources", "scripts", "paths", "stages", "observations")
                )
                and len(original["definitions"]) == 1
                and original.get("name")
                and original["instances"][0] == {"path": original["top"], "definition": original["top"]}
                and original["definitions"][0]["id"] == original["top"],
                "请先完善现有工程目标，或通过 --spec 提供独立需求",
            )
            defaults = {k: original.get(k) for k in ("top", "input", "manufacture")}
            defaults.update(
                project=original["name"],
                version=original["definitions"][0].get("version"),
                features=original.get("capabilities"),
            )
            for k, v in defaults.items():
                if v:
                    require(k not in facts or facts[k] == v, "与现有工程字段冲突")
                    facts[k] = v
        else:
            require(not facts and not args.brief, "导入既有流程时不改写架构或阶段，请另建需求文件")
            source = original
            return (*import_design(root, source, args.stage, args.project), source)
    if assisted and args.brief:
        from dft_agent.flow.spec import add_goal

        # A goal is another source of project choices. Apply it before checking
        # against the bound spec and before assigning features to a design.
        add_goal(facts, args.brief)
    if args.spec is not None or getattr(args, "pinned_spec", None) is not None:
        base = read_json(args.spec) if args.spec is not None else args.pinned_spec.copy()
        require(isinstance(base, dict), "--spec 需要 JSON 对象")
        if args.unit and args.unit != base.get("top"):
            from dft_agent.flow.spec import UNIT_FIELDS

            require(args.level in (None, "physical_block"), "子设计按 physical_block 处理")
            require(facts.pop("top", args.unit) == args.unit, "子设计的 --top 应与 --unit 相同")
            require(not ({"exclude", "counts"} & facts.keys()), "全局排除项和规模计数请在装配需求中明确指定")
            blocks = base.get("blocks", [])
            require(
                isinstance(blocks, list) and all(isinstance(b, dict) for b in blocks),
                "blocks 需要设计定义列表",
            )
            facts.pop("level", None)
            scoped = {k: facts.pop(k) for k in tuple(facts) if k in UNIT_FIELDS}
            base["blocks"] = [_merge(b, scoped) if b.get("name") == args.unit else b for b in blocks]
        facts = _merge(base, facts)
    if assisted:
        from dft_agent.advice.decision_view import investigations
        from dft_agent.advice.flow_guidance import guidance, methods
        from dft_agent.checks.mapping import project_review
        from dft_agent.checks.review_input import load_review
        from dft_agent.flow.binding import proposal_digest, review_scope
        from dft_agent.flow.discovery import discover
        from dft_agent.flow.report import editable_design
        from dft_agent.flow.review_policy import evaluate, requirements
        from dft_agent.flow.spec import propose

        required = requirements(getattr(args, "require_review", ()))
        review = load_review(args.expert_review, args.expert_sha256) if active else None
        given, _ = propose(facts)
        if getattr(args, "operation", None) == "discover" and given.get("active") is False and not args.unit:
            units = [b["name"] for b in given.get("blocks", []) if b.get("role") != "passive"]
            return (
                dict(
                    schema=1,
                    active_units=units,
                    execution_authorized=False,
                    signoff_granted=False,
                    next="请选择单个有源设计定义 --unit，封装边界不推断为 RTL 顶层。",
                ),
                None,
                None,
                None,
            )
        selected = methods(args.method_card, getattr(args, "method_sha256", []))
        facts, report = discover(
            root,
            given,
            filelist=args.filelist,
            filelist_base=args.filelist_base,
            recipe=args.recipe,
            unit=args.unit,
            sdc_unit=args.sdc_unit,
            no_auto_sdc=args.no_auto_sdc,
            site_cards=selected,
            exclude=inventory_exclusions(args),
        )
        if active:
            review_path = Path(args.expert_review).absolute()
            _check_review_paths(root, review_path, report)
        if getattr(args, "operation", None) == "discover":
            return report, None, None, None
        doc, spec, scripts = compile_design(root, facts, target=args.stage, discovery=report)
        doc["review_mode"] = "expert" if active else "unbound"
        doc["guidance"] = guidance(doc, spec, selected, expert=active)
        if active:
            require(all(root / row["path"] != review_path for row in doc["inputs"]),
                    "站点审阅材料不能兼作设计输入")
            scope = review_scope(doc, spec, review["subject"]["instance"])
            doc["expert"] = project_review(doc, scope, review, args.expert_sha256)
            steps = investigations(doc["expert"]["pending"])
            if steps:
                doc["guidance"]["investigations"] = steps
        if required:
            doc["review_policy"] = evaluate(required, review, doc.get("expert"), doc)
        script_pins = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in scripts.items()}
        doc["proposal_sha256"] = proposal_digest(doc, editable_design(spec, doc["architecture"]), script_pins)
        return doc, spec, scripts, None
    require(facts or args.brief.strip(), "请用 --top、-q、--spec 或 -p 指定搭建需求")
    return (*compile_design(root, facts, args.brief, args.stage), source)
