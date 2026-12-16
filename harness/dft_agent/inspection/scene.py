"""Make a small read-only project view for the navigator and local workbench.

Only bounded, purpose-specific facts cross this boundary. No rendering logic,
raw logs, directory names or model prompts are part of the exported data.
"""

from dft_agent.core.errors import require
from dft_agent.core.records import load
from dft_agent.inspection.design import add_project
from dft_agent.inspection.evidence import add_delivery, add_run
from dft_agent.inspection.facts import add_fact
from dft_agent.inspection.logs import add_log

SCHEMA = "dft.workbench.v1"


def _start(project="local"):
    return dict(
        schema=SCHEMA,
        project_id=project,
        title=project,
        kind="project",
        origin="guidance",
        switches=[],
        measurements=dict(coverage={}, compares=[]),
        requested_stages=[],
        revision=None,
        project_scope_sha256=None,
        focus=["survey"],
        nodes=[],
        edges=[],
        stages=[],
        facts=[],
        sources=[],
        capabilities=[],
        counts=dict(passed=0, recorded=0, total=0, request=None, full_flow=None),
    )


def from_profile(base, data, profile, run_dir=None, log=None, bundle=None, *, local=None):
    from dft_agent.flow.planning import project_details

    scene = _start(data["name"])
    p, scene["requested_stages"], observations = project_details(base, data)
    add_project(scene, p, data, profile, observations)
    if profile == "ssn":
        from dft_agent.project.engineering import review

        static = review(base, data)
        scene["switches"] = static["ssn_access"]["muxes"]
        for switch in scene["switches"]:
            add_fact(
                scene,
                "SSN 选择器",
                switch["mux"] + " 的静态成员为 " + "、".join(switch["instances"]) + "。连续性仍需实测。",
                ["ssn", "access", "retarget"],
                switch["stage"],
                15,
                origin="profile",
                stage=switch["stage"],
                instances=switch["instances"],
            )
    if p.get("draft_only"):
        require(not (run_dir or bundle), "流程草稿不接收运行或交付证据，请使用原始的受审工程。")
    if run_dir:
        require(
            scene["origin"] != "synthetic", "synthetic planning examples cannot receive native evidence"
        )
        add_run(scene, profile, run_dir, p)
    if bundle:
        add_delivery(scene, bundle)
    if log:
        add_log(scene, log, local=local)
    stage_instances = {s["id"]: s["instance"] for s in scene["stages"] if s.get("instance")}
    for fact in scene["facts"]:
        instance = stage_instances.get(fact.get("stage"))
        if instance:
            fact.setdefault("instances", [instance])
    issues = {
        f["stage"]: f["routes"][0] for f in scene["facts"] if f.get("stage") and f["severity"] == "blocker"
    }
    for stage in scene["stages"]:
        sid = stage["id"]
        stage["recommended"] = issues.get(
            sid, "coverage" if sid in scene["measurements"]["coverage"] else stage["route"]
        )
    for node in scene["nodes"]:
        if any(node["id"] in x["instances"] for x in scene["switches"]):
            node["recommended"] = "retarget"
        else:
            node["recommended"] = {
                "tam": "access",
                "stack": "access",
                "chiplet": "interconnect",
                "hybrid": "retarget",
            }.get(scene["kind"], node["routes"][0])
    return scene


def guidance_scene():
    """Method-only guidance with no imported data, stage history or authority."""
    return _start()


def inspection_scene():
    """A detached wave report must not inherit any project's evidence."""
    scene = _start("wave")
    scene.update(title="独立波形报告", origin="unbound-wave")
    return scene


def project_scene(project, root=None, run_dir=None, log=None, bundle=None, *, local=None):
    from dft_agent.project.profiles import profile

    if project:
        base, data = profile(project, root)
        return from_profile(base, data, project, run_dir, log, bundle, local=local)
    require(not root and not run_dir, "a project is required to bind a root or run")
    if not bundle and not log:
        return None
    scene = _start()
    if bundle:
        b = load(bundle)
        scene.update(
            project_id=b["baseline"]["project_id"], title=b["baseline"]["block"], origin=b["origin"]
        )
        add_delivery(scene, bundle)
    if log:
        add_log(scene, log, local=local)
        if not bundle:
            scene["origin"] = "unbound-log"
    return scene
