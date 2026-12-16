"""Navigation labels and typed view records shared by renderers."""

from typing import NamedTuple

APP_NAME = "DFT Harness"

VIEWS = dict(
    overview="诊断",
    design="拓扑",
    stages="阶段",
    tools="功能",
    evidence="证据",
    wave="波形",
    architecture="架构",
)
EXAMPLES = dict(
    ssn="SSN · 双滤波核",
    flat="单片 · 逻辑核",
    tam="TAM · 双实例访问",
    chiplet="2.5D · 裸片互连",
    stack="3D IC · 三裸片链路",
    hybrid="混合装配 · 返回路径",
)
ORIGINS = dict(
    archive="历史归档",
    native="原生运行",
    synthetic="合成示例",
    profile="工程描述",
    guidance="方法指引",
    **{"unbound-log": "独立日志", "unbound-wave": "独立波形"},
)
STATES = dict(
    PASS=("通过", "ok"),
    FAIL=("失败", "danger"),
    INCOMPLETE=("未完成", "warn"),
    BLOCKED=("阻塞", "danger"),
    PLANNED=("计划", "muted"),
    UNVERIFIED=("未核", "warn"),
)
SEVERITY = dict(
    blocker=("阻塞", "danger"),
    warning=("告警", "warn"),
    unknown=("待核", "warn"),
    observation=("观察", "accent"),
)

# Component, purpose, limitation. This is the software architecture, not a probe of site services.
LAYERS = {
    "local": (
        "本地入口",
        "CLI · TUI · Tk",
        "按症状、阶段或实例选功能，核对来源，导出复核单。",
        "交互工作台只读。不会提交作业、访问模型或变更签核状态。",
    ),
    "skill": (
        "DFT Skill",
        "任务方法",
        "提醒宿主先确认范围和工具版本，再查证据，列出复验条件。",
        "方法指引不授予读写权限。",
    ),
    "host": (
        "Agent 宿主",
        "Codex · Pi",
        "在获准宿主中使用 Skill 和本地工具。模型由宿主选择，可对接内网 Qwen。",
        "宿主的终端、联网和文件权限仍需独立管理。",
    ),
    "mcp": (
        "只读工具",
        "MCP · stdio",
        "按项目和披露策略提供 dft_recommend、计划、日志和交付查询。",
        "绑定和授权过期须重新核准。MCP 不提供执行或批准方法。",
    ),
    "core": (
        "分析核心",
        "Python · DFT",
        "关联拓扑、依赖、回执和日志，分开记录核定义、实例和阶段。",
        "缺少同次证据就保留未知。单步成功不能推出全流程通过。",
    ),
    "wave": (
        "证据读取",
        "日志 · VCD / FST",
        "用本地诊断命令对齐波形、复位窗口和扫描链。可选后端需要独立运行环境。",
        "波形窗口展示诊断结果 JSON。单条路径无法证明全局现象。",
    ),
    "gate": (
        "现场审批",
        "工程师 · 策略",
        "核对作业范围、输入摘要、版本、资源、有效期和受控副本。",
        "使用受信终端办理批准。工作台、截图、模型意见和复核单都不能签核。",
    ),
    "rust": (
        "作业监督",
        "Rust supervisor",
        "按已批准的计划调度任务，保留原生退出状态和可核验记录。",
        "批准、工具或输入不匹配时停止。",
    ),
    "tools": (
        "现场工具",
        "Tessent · 仿真",
        "在有许可的环境执行 DRC、ATPG、重定向或仿真，生成原生证据。",
        "部署包不包含商业工具和许可证。",
    ),
}


class Choice(NamedTuple):
    key: str
    label: str
    tag: str = ""
    tone: str = "muted"


class Link(NamedTuple):
    source: str
    target: str
    label: str
    kind: str = "access"


class Line(NamedTuple):
    text: str
    tone: str = "body"


def group(f):
    return SEVERITY.get(f["severity"], ("记录", "muted"))
