"""Install only Codex settings and the DFT Skill. Never change workspace trust."""

from pathlib import Path

from dft_agent.cli import codex_config, connect
from dft_agent.core import resources
from dft_agent.core.errors import require
from dft_agent.mcp.tools import KNOWLEDGE_TOOLS


def _destinations(scope):
    home = Path.home()
    config = codex_config.user_config()
    if scope == "global":
        require(config.is_absolute() and home.is_absolute() and ".." not in config.parts,
                "HOME 和 CODEX_HOME 需使用绝对路径")
        root = home
    else:
        root = Path.cwd()
        local = root / ".codex/config.toml"
        require(root != home.resolve() and local.resolve() != config.resolve(),
                "当前目录与全局配置重叠，请在工程根目录使用 --project")
        config = local
    return config, root / ".agents" / connect.SKILL


def setup(args):
    config, skill = _destinations(args.scope)
    binding = connect.has_inputs(args)
    runner = args.runner_plan is not None or args.runner_sha256 is not None
    require(not runner or (args.scope == "project" and not args.remove
                           and args.runner_plan and args.runner_sha256),
            "单计划服务仅允许 --project 同时指定 --runner-plan 和 --runner-sha256")
    require(args.flow or not (args.flow_root or args.flow_out or args.flow_job or args.flow_spec or args.flow_card
                              or args.flow_bindings or args.flow_review is not None
                              or args.flow_review_sha256 is not None or args.flow_require_review or args.flow_window_checks),
            "请显式使用 --project --flow 启用工程盘点")
    require(not args.flow or args.scope == "project" and not args.remove,
            "工程盘点只允许在当前工程显式开启")
    require(not binding or (args.scope == "project" and not args.remove),
            "工程参数仅可用于 --project 安装，不能写入全局配置或用于移除")
    require(not args.auto_check or args.flow, "--auto-check 仅可与 --project --flow 配合")
    require(args.auto_check or args.auto_stage is None and args.auto_unit is None,
            "--auto-stage 和 --auto-unit 需要 --auto-check")
    flow_root = Path.cwd()
    if args.flow_root is not None:
        require(not args.auto_check, "提示钩子要求工程根目录与盘点目录一致，子目录盘点请直接使用 dft_flow")
        child = args.flow_root
        require(child.parts and not child.is_absolute() and ".." not in child.parts, "请指定工程内的相对子目录")
        flow_root = flow_root / child
        require(flow_root.resolve(strict=True) == flow_root and flow_root.is_dir(), "盘点目录不能经过符号链接")
    entries = {}
    if not args.remove:
        entries["dft"] = (["mcp-knowledge"], list(KNOWLEDGE_TOOLS))
        if binding:
            require(args.project and args.disclosure, "请同时指定 -p 工程描述和 --disclosure 授权文件")
            entries["dft_project"] = connect.server(args)
        if args.flow:
            from dft_agent.cli.flow_service import registration

            entries["dft_flow"] = registration(
                flow_root, args.flow_spec, args.flow_out, args.flow_job, args.flow_card, args.flow_bindings,
                require_review=args.flow_require_review, window_checks=args.flow_window_checks,
                expert_review=args.flow_review, expert_sha256=args.flow_review_sha256,
            )
        if runner:
            from dft_agent.cli.flow_runner import runner_registration

            entries["dft_runner"] = runner_registration(args.runner_plan, args.runner_sha256)
    tables = "\n".join(
        connect.codex_table(name, *resources.invocation(argv), names)
        for name, (argv, names) in entries.items()
    )
    if args.auto_check:
        from dft_agent.cli.prompt import codex_hook

        tables += codex_hook(entries["dft_flow"][0], args.auto_stage, args.auto_unit)
    files = {name: body.encode("utf-8") for name, body in connect.skill_files().items()}
    personal = Path.home() / ".agents" / connect.SKILL
    reuse = args.scope == "project" and not args.remove and codex_config.same_skill(personal, files)
    changed = codex_config.update(config, skill, args.scope, tables, files, args.dry_run, reuse)
    return dict(
        schema=1, client="codex", scope=args.scope, dry_run=args.dry_run, changed=changed,
        operation="remove" if args.remove else "install", config=str(config),
        skill=str(personal if reuse else skill), reused_personal_skill=reuse,
        servers={name: names for name, (_, names) in entries.items()}, project_bound=binding or args.flow or runner,
        flow_enabled=args.flow, auto_check=args.auto_check, runner_enabled=runner,
        flow_root=str(flow_root) if args.flow else None,
        runtime_verified=False, execution_authorized=False, signoff_granted=False,
        next=("预览完成，未写入文件。" if args.dry_run else
              "重新打开 Codex，用 /mcp 核对剩余服务。" if args.remove else
              "新会话中用 /hooks 审阅自动检查，用 /mcp 核对工程服务。" if args.auto_check else
              "在工程根目录打开新的 Codex 会话，用 /mcp 检查服务，再问 DFT 问题。"),
    )
