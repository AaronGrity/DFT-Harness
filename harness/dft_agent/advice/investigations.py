"""Read-only follow-up checks. A rule identifier alone establishes no symptom."""

from dft_agent.core.errors import require

GUIDANCE = {
    "SIG-05": ("从复位重放第一拍与独立配置路径", "稳态波形证明可启动"),
    "SIG-08": ("核对分叉点及两端脉冲需求", "共源即可独立停钟"),
    "SIG-09": ("按本地域和时间单位逐沿对齐", "同拍数即同序列"),
    "SIG-10": ("按实例复查供电、钳位和同时施加条件", "单核通过即装配通过"),
    "DRC-03": ("确认负载存在，再求同窗门控条件交集", "删除不可达时钟"),
    "DRC-04": ("核对两端引脚编号和有效沿，再做单变量对照", "借用下一条的源"),
    "DRC-05": ("同源一致替换为两值，再核对实际事件", "上游 X 必然传播"),
    "DRC-06": ("取完整异步端事件、时钟与 Q", "两端同值即无毛刺"),
    "DRC-07": ("对齐规定时刻片选、读写条件与控制线", "没发生读即原检查通过"),
    "DRC-08": ("分开核对写、读延迟、观察点和负对照", "自动解除写保护"),
}


def probe(rule: str) -> dict:
    require(type(rule) is str and rule in GUIDANCE, "未知调查规则")
    action, forbidden = GUIDANCE[rule]
    return dict(rule=rule, action=action, forbidden=forbidden, decision="investigate")
