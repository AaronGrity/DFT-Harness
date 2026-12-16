"""Recreate the six synthetic views. Never import site profiles or run archives."""

import argparse
import json
import tempfile
from pathlib import Path

from dft_agent.core.resources import HOME
from dft_agent.inspection.facts import add_fact
from dft_agent.inspection.scene import project_scene
from tools.synthetic import synthetic


def _progress(scene, passed):
    scene["counts"].update(passed=passed, recorded=passed, full_flow=False)
    for stage in scene["stages"][:passed]:
        stage["state"] = "PASS"


def _coverage(scene, sid, detected, total, relevant):
    data = dict(total=round(100 * detected / total, 2), relevant=round(100 * detected / relevant, 2),
                faults=dict(total=total, relevant=relevant))
    scene["measurements"]["coverage"][sid] = data
    stage = next(s for s in scene["stages"] if s["id"] == sid)
    stage["recommended"] = "coverage"
    add_fact(scene, "合成覆盖率",
             f"{sid} 检出 {detected} 个故障。总体 {data['total']}%（分母 {total}），"
             f"相关故障 {data['relevant']}%（分母 {relevant}）。",
             ["coverage"], sid, 25, stage=sid)


def _fabric(scene):
    _progress(scene, 7)
    add_fact(scene, "C27 复位路径",
             "fir.scan 的复位网络连接 3 个负载。核对复位极性和时钟之间的变化，仍缺实测波形。",
             ["c27", "drc"], "demo/reset", 90, "risk", stage="fir.scan")
    _coverage(scene, "fir.stuck", 948, 1000, 960)
    add_fact(scene, "图样模拟范围", "串行仿真仅抽取 4 个图样，不能推断全部图样都通过。",
             ["simulation"], "demo/sample", 12, stage="fir.sim")
    _coverage(scene, "fir.transition", 1387, 1520, 1460)


def _tower(scene):
    _progress(scene, 11)
    _coverage(scene, "08", 180, 200, 192)
    final = scene["stages"][-1]
    final.update(state="INCOMPLETE", recommended="receipt")
    scene["counts"]["recorded"] = 12
    add_fact(scene, "仿真回执缺失", "第 12 步的示例计数为 12，缺少同次原生退出码，结果为 INCOMPLETE。",
             ["receipt"], "demo/exit", 90, "blocker", stage=final["id"])


def examples():
    scenes = []
    with tempfile.TemporaryDirectory() as area:
        for name, label in (
            ("ssn", "SSN · 双滤波核"),
            ("flat", "单片 · 逻辑核"),
            ("tam", "TAM · 双实例访问"),
            ("chiplet", "2.5D · 裸片互连"),
            ("stack", "3D IC · 三裸片链路"),
            ("hybrid", "混合装配 · 返回路径"),
        ):
            if name in ("ssn", "stack"):
                scene = project_scene(name, root=synthetic(Path(area), name))
            else:
                scene = project_scene(str(HOME / "examples" / (name + ".json")))
            if scene["origin"] != "synthetic" or "archive" in scene:
                raise ValueError("example must be synthetic")
            scene.update(title=label, project_scope_sha256=None)
            if name == "ssn":
                _fabric(scene)
            if name == "stack":
                _tower(scene)
            for fact in scene["facts"]:
                if fact["origin"] not in ("profile", "synthetic"):
                    raise ValueError("unexpected evidence in a synthetic example")
                fact["origin"] = "synthetic"
            scenes.append(scene)
    return scenes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    with parser.parse_args().out.open("x", encoding="utf-8") as out:
        json.dump(examples(), out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")
