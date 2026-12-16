import json
import sys
from pathlib import Path

import pywellen

pkg = Path(sys.argv[1])
cases = {
    "unknown": ("单路 X", "输入 data 在 70 ps 变为 X。另一条持续未知的 noise 被与门屏蔽。"),
    "multi": ("多路 X", "data 变为 X 的同时 unmask 打开放行通路。保留两个输入候选。"),
    "wrong": ("已知值出错", "目标始终为 0。与正常对照比较，才能识别本应移出的 1。"),
    "enable": ("SE 选错", "100 ps 时 SE 已拉高。第一级取到 SI 的 0，正常对照取 D 的 1。"),
    "se_x": ("SE 未知", "100 ps 时 D 与 SI 不同，SE 为 X。选择器输出为 X。"),
    "reset": ("复位脉冲", "第一级成功捕获，135 至 150 ps 的异步复位使该位在移位前丢失。"),
    "clock": ("漏局部时钟", "第二级少了 200 ps 的局部时钟边沿。检查中间级门控和时钟来源。"),
    "mainclock": ("漏主时钟", "末级少了 300 ps 的采样边沿。中间级仍然收到了该脉冲。"),
    "timing": ("建立时间不足", "数据在 94 ps 变为 X，97 ps 到达 D，距有效沿只有 3 ps。SDF 要求 6 ps。"),
    "min": ("最小延时", "本档声明的 CK 到 Q 延时为 3 ps，输出 307 ps 变为 X。单条失败波形。"),
    "max": ("最大延时", "本档声明的 CK 到 Q 延时为 7 ps，输出 311 ps 变为 X。单条失败波形。"),
    "recheck": (
        "独立复验",
        "图中保留原失败波形。独立复验在 80 ps 恢复输入， 340 ps 读到 1，误比较为 0。整项调查仍为待查。",
    ),
}
signals = [
    ("主时钟", "clk"),
    ("局部时钟", "mid_clk"),
    ("复位", "rst"),
    ("扫描使能", "se"),
    ("数据", "data"),
    ("干扰", "noise"),
    ("放行", "unmask"),
    ("第一级 D", "d0"),
    ("第一级 Q", "q0"),
    ("第二级 Q", "q1"),
    ("第三级 Q", "q2"),
    ("输出", "so"),
]


def read(name):
    w = pywellen.Waveform(str(pkg / "pattern" / (name + ".vcd")))
    rows = []
    for lab, path in signals:
        vals = []
        for t, v in w["tb.dut." + path].tv:
            level = str(v).lower()
            if t <= 15:
                vals = [[15, level]]
            elif t > 350:
                break
            elif vals[-1][1] != level:
                vals.append([t, level])
        rows.append([lab, path, vals])
    return rows


obj = {"good": read("good"), "cases": {}}
for key, (name, detail) in cases.items():
    d = json.loads((pkg / "results" / ("pattern-" + key + ".json")).read_text())
    lines = read("unknown" if key == "recheck" else key)
    assert d["readers_agree"] and d["origin"] == "synthetic" and d["target_levels_ps"] == lines[-1][-1]
    view = {
        k: d[k]
        for k in ("first", "first_divergence_ps", "captures", "hypotheses", "recheck", "scan_cell", "timing")
    }
    obj["cases"][key] = dict(title=name, summary=detail, rows=lines, ref=bool(d["reference_sha256"]), **view)


def keep(record, keys):
    return {k: record[k] for k in keys.split() if k in record}


def extras():
    # Export only the compact engineering observations used by the workbench.
    drc, xs = {}, {}
    for name in ("control", "overlap"):
        case = json.loads((pkg / "results" / (name + "-result.json")).read_text())["investigation"]
        window = case["window"]
        assert case["origin"] == "synthetic" and window["readers_agree"]
        data = keep(
            window, "id observation window_ps active_levels levels_ps pulses_ps q_transition_ps marker"
        )
        title, detail = {
            "control": (
                "C27 · 无脉冲对照",
                "窗口内两路输入没有形成有效复位脉冲。时钟采样为已知值，结论限于本次激励和窗口。",
            ),
            "overlap": (
                "C27 · 异步复位脉冲",
                "源端在 1030 ps 拉低。复位脚在 1045 ps 拉高，Q 在 1053 ps 拉低。仅比较相邻上升沿会漏掉中间的复位脉冲。",
            ),
        }[name]
        drc["drc-" + name] = dict(
            title=title, summary=detail, raw={"investigation": {"window": data, "origin": "synthetic"}}
        )

    scenarios = {
        "single": (
            "X · 单路放行",
            "scan_b 先出现未知，直到 enb 放行后才传播到 scan_out。区分 X 的来源和通路打开时刻。",
        ),
        "multi": (
            "X · 两路放行",
            "scan_a 和 scan_b 同时影响压缩响应。两条路径都需保留，不能仅凭出现先后确定根因。",
        ),
        "masked": ("X · 双路屏蔽", "两路扫描数据都出现 X，但使能为 0。目标在观察窗口内保持已知。"),
        "highz": ("X · 上游高阻", "scan_b 出现 Z，在使能放行后经过逻辑门表现为 X。核对高阻来源与三态控制。"),
        "select": (
            "X · 选择寄存器输出",
            "选择器在 200 ps 接通未知的寄存器值。回溯到声明的时序边界后，需要另查上个有效沿与复位。",
        ),
        "cross": (
            "X · 跨寄存器",
            "目标在 309 ps 首次出现 X。追到输入 data 的 70 ps 跳变，逐级核对时钟、扫描使能和延时。",
        ),
    }
    for name, (title, summary) in scenarios.items():
        data = json.loads((pkg / "results" / ("x-" + name + ".json")).read_text())
        assert data["readers_agree"] and data["origin"] == "synthetic"
        cells = "clk scan_a scan_b ena enb u_compact.left u_compact.right scan_out".split()
        if name == "select":
            cells = "clk bypass sel from_cell chosen scan_out".split()
        if name == "cross":
            rows = read("unknown")
        else:
            wave = pywellen.Waveform(str(pkg / "xtrace" / (name + ".vcd")))
            rows = []
            lo, hi = data["window_ps"]
            for path in cells:
                vals = []
                for t, v in wave[data["dut"] + "." + path].tv:
                    level = str(v).lower()
                    if t <= lo:
                        vals = [[lo, level]]
                    elif t > hi:
                        break
                    elif vals[-1][-1] != level:
                        vals.append([t, level])
                assert vals and vals[0][0] == lo
                rows.append([path, path.split(".")[-1], vals])
        assert rows[-1][-1] == data["target_levels_ps"]
        raw = keep(
            data,
            "observation window_ps origin target target_levels_ps x_onset_ps x_end_ps first_observed_x_ps",
        )
        raw["candidates"] = [keep(c, "path kind onset_ps evidence_id level") for c in data["candidates"]]
        for group in ("opened_by", "masked"):
            raw[group] = [keep(c, "at_ps") for c in data[group]]
        xs["x-" + name] = dict(title=title, summary=summary, rows=rows, raw=raw)
    return dict(drc=drc, xtrace=xs)


html = (
    Path(__file__)
    .with_name("pattern-template.html")
    .read_text()
    .replace("@@DATA@@", json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c"))
)
if len(sys.argv) == 4 and sys.argv[2] == "--json":
    obj.update(extras())
    with Path(sys.argv[3]).open("x", encoding="utf-8") as out:
        json.dump(obj, out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        out.write("\n")
else:
    (pkg / "pattern.html").write_text(html)
