"""Shared navigation and evidence scope for the terminal and the native desktop."""

import json
import os
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Optional

from dft_agent.console.views import (
    EXAMPLES,
    LAYERS,
    ORIGINS,
    STATES,
    VIEWS,
    Choice,
    Line,
    Link,
    group,
)
from dft_agent.core.errors import require
from dft_agent.core.records import parse
from dft_agent.core.resources import ASSETS
from dft_agent.core.text import clean
from dft_agent.inspection import navigator
from dft_agent.inspection.scene import guidance_scene, inspection_scene, project_scene


@dataclass(frozen=True)
class Source:
    project: Optional[str] = None
    root: Optional[Path] = None
    run_dir: Optional[Path] = None
    log: Optional[Path] = None
    bundle: Optional[Path] = None
    example: Optional[str] = None
    wave: Optional[Path] = None
    index: Optional[Path] = None

    def read(self, *, local=None):
        if self.index:
            require(self.project and not (self.run_dir or self.log or self.bundle or self.example),
                    "--index 需要 -p 指定草稿，不能与运行、独立日志、交付包或演示混用")
        supplied = any(
            x is not None for x in (self.project, self.root, self.run_dir, self.log, self.bundle, self.wave)
        )
        require(self.project is None or self.project.strip(), "请指定工程名称或描述文件")
        require(not self.example or not supplied, "示例和工程输入不能同时使用")
        if self.example is not None:
            require(self.example in EXAMPLES, "没有这个示例")
            return examples()[self.example], True
        if not any((self.project, self.run_dir, self.log, self.bundle, self.wave)):
            return guidance_scene(), False
        scene = project_scene(self.project, self.root, self.run_dir, self.log, self.bundle, local=local)
        if scene is None:
            require(self.wave, "请指定有效的工程或诊断报告")
            scene = inspection_scene()
        if self.index:
            from dft_agent.inspection.jobs import observe

            observe(scene, Path(self.project), self.index, local=local)
        return scene, False


@lru_cache(maxsize=1)
def examples():
    scenes = parse((ASSETS / "workbench" / "projects.json").read_text(encoding="utf-8"))
    return {s["kind"]: s for s in scenes}


def fact_item(f):
    return Choice(f["id"], f["id"] + "  " + clean(f["title"]), *group(f))


def map_links(scene):
    """Only recorded directions or explicitly declared static membership."""
    result = [Link(e["source"], e["target"], e["label"], e["kind"]) for e in scene["edges"]]
    for switch in scene["switches"]:
        for member in switch["instances"]:
            result.append(Link(switch["mux"], member, "静态成员", "member"))
    return result


class Workspace:
    def __init__(self, source, query="", view=None, select=None, *, directory=None, check_files=False):
        self.source = source
        # Full log objects are process-local and must never enter the exportable scene.
        self.local = {}
        if check_files:
            from dft_agent.console.inputs import input_stamps

            self.local["identity"] = input_stamps(source)
        from dft_agent.core.watch import observe_inputs

        with observe_inputs() as dependencies:
            self.scene, self.is_example = source.read(local=self.local)
        self.local["audit_inputs"] = dependencies
        self.directory = directory or source.root or Path.cwd()
        self.is_directory = self.scene["origin"] == "guidance"
        self._listing = None
        if self.is_directory:
            self.directory = self.directory.resolve(strict=True)
            require(self.directory.is_dir(), "请指定有效的工作目录。")
        self.pick_input = False
        self.waves = {}
        self.cursor = None
        if self.is_example or source.wave:
            from dft_agent.console.wave import load_waves

            self.waves = load_waves(source.wave)
        if check_files:
            require(self.local["identity"] == input_stamps(source), "材料在读取时已变更，请重新选择。")
        self.pinned = None
        self.stale = False
        self.history = []
        self.view = "overview"
        self.positions = {}
        if view == "wave" and select and not self.waves:
            require(False, "请先用 --wave 加载诊断报告。演示波形请显式指定 --example ssn。")
        default = "stages" if self.scene.get("flow_draft") and not query else "overview"
        self.search(query, view or ("wave" if source.wave else default), select)

    @property
    def listing(self):
        if self.is_directory and self._listing is None:
            from dft_agent.console.inputs import discover

            self._listing = discover(self.directory)
        return self._listing

    @property
    def browsing(self):
        return self.pick_input and self.view == "overview"

    @property
    def title(self):
        if self.is_directory:
            return "当前目录  /  " + clean(self.directory.name or "/")
        if self.scene["origin"] == "unbound-log":
            return clean(self.source.log.name)
        return clean(self.scene["title"])

    @property
    def list_title(self):
        from dft_agent.console.present import VIEW_LABELS

        return "可打开的文件" if self.browsing else VIEW_LABELS[self.view]

    def home(self):
        query = "" if self.is_example else self.query
        new = Workspace(Source(root=self.directory), query)
        new.pick_input = True
        new.positions.pop("overview", None)
        new.go("overview")
        return new

    def open_input(self, kind, path):
        if kind == "wave":
            return self.with_wave(path)
        source = Source(log=Path(path)) if kind == "log" else Source(project=str(path))
        return Workspace(source, self.query if self.is_directory else "", directory=self.directory)

    def example(self, name):
        return Workspace(Source(example=name), view=self.view, directory=self.directory)

    @property
    def origin(self):
        origin = ORIGINS.get(self.scene["origin"], clean(self.scene["origin"]))
        return "刷新失败 · 旧视图" if self.stale else ("示例 · " if self.is_example else "本地 · ") + origin

    @property
    def stats(self):
        if self.is_directory:
            return "未载入工程或日志   ·   仅提供方法指引"
        if self.scene["origin"] == "unbound-log":
            return f"独立日志   ·   {len(self.scene['facts'])} 条记录   ·   未核定工程状态"
        count = self.scene["counts"]
        if self.scene.get("indexed_jobs"):
            return self.scene["indexed_jobs"]
        if self.scene.get("flow_draft"):
            blocked = sum(x["state"]=="BLOCKED" for x in self.scene["stages"])
            marker = "原脚本引用" if self.scene.get("flow_origin")=="profile" else "流程草稿"
            return f"{marker}   ·   {len(self.scene['stages'])} 个阶段   ·   {blocked} 项待补齐   ·   未执行"
        progress = f"{count['passed']}/{count['total']} 通过" if count["total"] else "未绑定阶段"
        archived = self.scene.get("archive", {}).get("passed")
        if archived is not None and archived != count["passed"]:
            progress += f" · 历史 {archived}"
        blocks = sum(f["severity"] == "blocker" for f in self.scene["facts"])
        return f"{progress}   {blocks} 项阻塞   {len(self.scene['facts'])} 条证据"

    def cycle_example(self):
        require(self.is_example, "已加载本地数据，不能混入示例")
        keys = list(EXAMPLES)
        return self.example(keys[(keys.index(self.scene["kind"]) + 1) % len(keys)])

    def refresh(self):
        # Keep deliberate navigation separate from a newly re-evaluated symptom.
        self.stale = True
        if self.browsing:
            new = self.home()
            if self.selected in new.listing.items:
                new.select(self.selected)
            return new
        new = Workspace(self.source, self.query, self.view, directory=self.directory)
        require(new.scene["project_id"] == self.scene["project_id"], "工程标识已变，请重新打开工程")
        route = self.base
        if self.history:
            stage, instance = route["stage"], route["instance"]
            if stage:
                require(any(s["id"] == stage for s in new.scene["stages"]), "原阶段已不存在，请重新打开工程")
            if instance:
                require(
                    any(n["id"] == instance for n in new.scene["nodes"]), "原实例已不存在，请重新打开工程"
                )
            new.history.append(("overview", new.positions.copy(), new.base, new.pick_input))
            new.pick_input = False
            new.base = navigator.scoped_recommendation(
                new.scene, route["primary"], route["basis"], stage, instance, route["scope_issue"]
            )
            new.positions.update(overview=new.base["primary"], tools=new.base["primary"])
        if self.selected and (self.view != "overview" or self.history):
            require(any(r.key == self.selected for r in new.choices()), "原条目已不存在，请重新打开工程")
            new.select(self.selected)
        new.pinned = self.pinned
        return new

    def with_wave(self, path):
        # Detached reports never reference an example project.
        source = Source() if self.is_example or self.is_directory else self.source
        return Workspace(replace(source, wave=Path(path)), view="wave", directory=self.directory)

    def search(self, query, view="overview", select=None):
        answer = navigator.recommend(self.scene, query)
        self.query, self.base = clean(query), answer
        self.pick_input = self.is_directory and not self.query.strip()
        self.positions = {"tools": answer["primary"]}
        for page, field in (("stages", "stage"), ("design", "instance")):
            if answer[field]:
                self.positions[page] = answer[field]
        if answer["evidence"]:
            self.positions["evidence"] = answer["evidence"][0]["id"]
        self.focus_wave(answer["primary"])
        self.history.clear()
        self.pinned = None
        self.go(view, select)

    def focus_wave(self, route):
        if self.is_example:
            key = {
                "c27": "drc-overlap",
                "drc": "drc-control",
                "xtrace": "x-single",
                "occ": "clock",
                "timing": "timing",
                "pattern": "unknown",
            }.get(route)
            if key in self.waves:
                self.positions["wave"] = key

    @property
    def selected(self):
        return self.positions.get(self.view)

    def choices(self):
        s = self.scene
        if self.browsing:
            from dft_agent.console.inputs import LABELS

            return [
                Choice(
                    key, Path(key).name, LABELS[item.kind], "accent" if item.kind == "project" else "muted"
                )
                for key, item in self.listing.items.items()
            ]
        if self.view == "overview":
            active = Choice(self.base["primary"], self.base["action"]["name"], "建议", "accent")
            return [active] + [Choice(x["id"], x["name"], "相关") for x in self.base["alternatives"]]
        if self.view == "design":
            return [
                Choice(n["id"], clean(n["id"]), "" if n["label"] == n["id"] else clean(n["label"]))
                for n in s["nodes"]
            ]
        if self.view == "stages":
            if s.get("flow_draft"):
                tags = {"draft":"草稿", "blocked":"待补", "reference":"引用", "review":"复核"}
                choices = []
                for x in s["stages"]:
                    if x.get("local_job"):
                        obs = x["local_job"]
                        tag, tone = obs["label"], obs["tone"]
                    else:
                        tag = tags[x["flow"]["status"]]
                        tone = "warn" if x["state"]=="BLOCKED" else "accent"
                    choices.append(Choice(x["id"], clean(x["id"]), tag, tone))
                return choices
            return [
                Choice(x["id"], clean(x["id"]), *STATES.get(x["state"], (clean(x["state"]), "muted")))
                for x in s["stages"]
            ]
        if self.view == "tools":
            return [
                Choice(
                    k, v["name"], "对照" if self.pinned == k else k, "accent" if k == self.pinned else "muted"
                )
                for k, v in navigator.catalog().items()
            ]
        if self.view == "evidence":
            return [fact_item(f) for f in s["facts"]]
        if self.view == "wave":
            return [Choice(k, v.title, v.category, "accent") for k, v in self.waves.items()]
        return [Choice(k, v[0], v[1]) for k, v in LAYERS.items()]

    def go(self, view, key=None):
        require(view in VIEWS, "请选择有效视图")
        previous = self.view
        self.view = view
        rows = self.choices()
        if key is None:
            key = self.positions.get(view) or (rows[0].key if rows else None)
        if key is not None and not any(x.key == key for x in rows):
            self.view = previous
            raise ValueError("invalid selection")
        self.positions[view] = key
        if view == "wave" and key and (not self.cursor or self.cursor.wave != self.waves[key]):
            from dft_agent.console.wave import Cursor

            self.cursor = Cursor(self.waves[key])

    def select(self, key):
        self.go(self.view, key)

    def move(self, amount):
        choices = self.choices()
        if choices:
            index = next((i for i, x in enumerate(choices) if x.key == self.selected), 0)
            self.select(choices[min(len(choices) - 1, max(0, index + amount))].key)

    def tab(self, step):
        names = list(VIEWS)
        self.go(names[(names.index(self.view) + step) % len(names)])

    def row(self):
        key = {"design": "nodes", "stages": "stages", "evidence": "facts"}.get(self.view)
        return next((r for r in self.scene[key] if r["id"] == self.selected), None) if key else None

    @property
    def current(self):
        if self.browsing:
            return self.base
        row = self.row()
        if row and self.view in ("design", "stages"):
            stage = self.selected if self.view == "stages" else None
            instance = self.selected if self.view == "design" else None
            return navigator.scoped_recommendation(self.scene, row["recommended"], self.view, stage, instance)
        if row and self.view == "evidence" and row["routes"]:
            return navigator.scoped_recommendation(self.scene, row["routes"][0], "evidence", row.get("stage"))
        if self.view in ("tools", "overview") and self.selected and self.selected != self.base["primary"]:
            return navigator.scoped_recommendation(
                self.scene,
                self.selected,
                "manual",
                self.base["stage"],
                self.base["instance"],
                self.base["scope_issue"],
            )
        return self.base

    def activate(self):
        if self.browsing and self.selected:
            item = self.listing.items[self.selected]
            require(not self.stale, "请先刷新工作目录。")
            path = item.checked(self.directory)
            new = self.open_input(item.kind, path)
            item.checked(self.directory)
            return new
        if not self.selected or self.view in ("wave", "architecture"):
            return
        route = self.current
        self.history.append((self.view, self.positions.copy(), self.base, self.pick_input))
        self.history = self.history[-20:]
        self.base = route
        self.pick_input = False
        self.focus_wave(route["primary"])
        self.positions.update(overview=route["primary"], tools=route["primary"])
        if route["evidence"]:
            self.positions["evidence"] = route["evidence"][0]["id"]
        self.go("overview")

    def back(self):
        if self.history:
            view, self.positions, self.base, self.pick_input = self.history.pop()
            self.go(view)
        elif self.view != "overview":
            self.go("overview")
        elif self.is_directory and self.query and not self.browsing:
            self.pick_input = True
            self.positions.pop("overview", None)
            self.go("overview")
        else:
            self.search(self.query)

    def pin(self):
        if self.view == "tools":
            self.pinned = None if self.pinned == self.selected else self.selected

    def links(self):
        if self.view == "architecture":
            return [
                Link("skill", "host", "方法"),
                Link("host", "mcp", "查询"),
                Link("mcp", "core", "只读"),
                Link("local", "core", "本地"),
                Link("wave", "core", "证据"),
                Link("gate", "rust", "授权", "approval"),
                Link("rust", "tools", "作业", "approval"),
            ]
        return map_links(self.scene)

    def detail(self):
        from dft_agent.console.present import details

        return [Line(clean(x.text), x.tone) for x in details(self)]

    def review(self):
        r, s = self.current, self.scene

        def record(f):
            return {k: f[k] for k in ("id", "title", "detail", "ref", "origin", "severity")}

        step = r["action"]
        return dict(
            schema="dft.review.v1",
            project=s["project_id"],
            revision=s["revision"],
            origin=s["origin"],
            from_import=not self.is_example and not self.is_directory,
            object=r["instance"],
            stage=r["stage"],
            scope_issue=r["scope_issue"],
            project_scope_sha256=s["project_scope_sha256"],
            check=step["name"],
            evidence=[record(f) for f in r["evidence"]],
            blockers=[record(f) for f in s["facts"] if f["severity"] == "blocker"],
            inputs=step["inputs"],
            action=r["next_check"],
            expected=step["expected"],
            otherwise=step["otherwise"],
            boundary=step["caution"],
            actual_observation="",
            remaining_risk="",
            execution_authorized=False,
            signoff_granted=False,
        )

    @property
    def exportable(self):
        return (
            self.view not in ("wave", "architecture")
            and not self.is_directory
            and self.scene["origin"] != "unbound-wave"
            and not self.stale
            and self.selected is not None
        )

    def export(self, path):
        require(self.exportable, "请先载入有效工程，在诊断、拓扑、阶段、功能或证据页导出复核单")
        data = json.dumps(self.review(), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data.encode("utf-8"))
