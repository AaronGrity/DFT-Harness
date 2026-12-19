"""Local discovery only. Never start EDA tools or probe a model endpoint."""

import os
import shutil
from urllib.parse import urlsplit

TOOLS = {
    "tessent": ("Tessent", "DRC、Scan、ATPG、MBIST", ("tessent",)),
    "dc": ("Design Compiler", "综合", ("dc_shell",)),
    "lc": ("Library Compiler", "库编译", ("lc_shell",)),
    "questa": ("Questa", "建库、编译与仿真", ("vlib", "vlog", "vsim")),
    "csh": ("C Shell", "csh 脚本", ("csh",)),
    "pdf": ("Poppler", "PDF 文本提取", ("pdftotext",)),
}


def model_hint():
    missing = [name for name in ("DFT_API_URL", "DFT_API_MODEL") if not os.getenv(name, "").strip()]
    if missing:
        return "请设置 " + "、".join(missing)
    raw = os.environ["DFT_API_URL"]
    try:
        url = urlsplit(raw)
        if (not url.hostname or url.port == 0 or not url.path or url.username is not None
                or url.query or url.fragment or any(c.isspace() for c in raw)):
            return "请检查 DFT_API_URL 的完整路径，移除凭据、查询参数及片段"
        if url.scheme != "https" and not (
            url.scheme == "http" and (url.hostname in ("localhost", "127.0.0.1", "::1")
                                      or os.getenv("DFT_API_ALLOW_HTTP") == "1")
        ):
            return "请使用 HTTPS 或本机回环 HTTP 地址"
    except ValueError:
        return "请检查 DFT_API_URL 的主机和端口"
    ca = os.getenv("DFT_API_CA")
    if ca and not (os.path.isfile(ca) and os.access(ca, os.R_OK)):
        return "请检查 DFT_API_CA 文件及读取权限"
    return ""


def discover():
    paths = {cmd: bool(shutil.which(cmd)) for _, _, commands in TOOLS.values() for cmd in commands}
    checks = {}
    for key, (label, purpose, commands) in TOOLS.items():
        missing = [cmd for cmd in commands if not paths[cmd]]
        checks[key] = dict(label=label, purpose=purpose, missing=missing, ok=not missing,
                           hint=("未找到，加载对应环境后运行 command -v " + " ".join(missing)) if missing else "")
    hint = model_hint()
    checks["ai"] = dict(label="AI API", purpose="显式授权的模型请求", ok=not hint, hint=hint)
    return paths, checks


def banner():
    _, checks = discover()
    ai = "配置待验证" if checks["ai"]["ok"] else checks["ai"]["hint"]
    absent = [checks[k]["label"] for k in ("tessent", "dc", "lc", "questa") if not checks[k]["ok"]]
    eda = "PATH 缺少或不完整 · " + "、".join(absent) if absent else "EDA 命令已发现，许可未验证"
    return f"环境 · AI {ai} · {eda} · 可离线规划/日志分析 · doctor --text 查看详情"


def render(report):
    lines = ["本机环境 · 仅检查配置与 PATH，未连接模型或检查 EDA 许可证"]
    for key, check in report["capabilities"].items():
        if check["ok"]:
            if key == "ai":
                status = "已配置，未联网验证"
            elif key == "knowledge":
                pack = report.get("knowledge", {})
                status = "已验证 revision=%s，reviewed=%s" % (
                    pack.get("pack_revision") or "-", pack.get("reviewed_count", 0)
                )
            else:
                status = "已发现"
        else:
            status = check["hint"]
        lines.append(f"{check['label']}（{check['purpose']}）  {status}")
    if not report["api_key_present"]:
        lines.append("未设置 DFT_API_KEY，仅在服务要求鉴权时需要。")
    lines.append("监督器已配对" if report["pair_compatible"] else "监督器未配对")
    lines.extend(report["optional"]["hints"])
    lines.append("执行作业以站点批准的工具路径为准。")
    return "\n".join(lines) + "\n"
