"""Select a DFT investigation from local evidence, independently of the host model."""

import re
from functools import lru_cache

from dft_agent.core.errors import require
from dft_agent.core.records import parse
from dft_agent.core.resources import ASSETS

# All command lines are fixed templates. Neither a query nor a project string is
# interpolated into a shell command. Variables are set by a trusted operator.
COMMANDS = {
    "architect": 'python3.9 -IB dft.pyz architect --top "$TOP" -q "$BRIEF"',
    "plan": 'python3.9 -IB dft.pyz plan -p "$PROFILE" --root "$ROOT_DIR"',
    "review": 'python3.9 -IB dft.pyz review -p "$PROFILE" --root "$ROOT_DIR"',
    "budget": 'python3.9 -IB dft.pyz owner budget --plan "$BUDGET"',
    "brief": 'python3.9 -IB dft.pyz owner brief --run-dir "$RUN_DIR"',
    "debug": 'python3.9 -IB dft.pyz debug "$LOG"',
    "pattern": 'python3.11 -IB dft.pyz diagnose-pattern "$LOG" --case "$CASE" --netlist "$NETLIST" --wave "$WAVE"',
    "xtrace": 'python3.11 -IB dft.pyz trace-x --case "$CASE" --netlist "$NETLIST" --wave "$WAVE"',
    "eco": 'python3.9 -IB dft.pyz owner impact --before "$BEFORE" --after "$AFTER"',
    "handoff": 'python3.9 -IB dft.pyz owner review --bundle "$BUNDLE" --format text',
}
CONTEXT = {
    "debug": "log",
    "pattern": "log",
    "brief": "run",
    "review": "project",
    "plan": "project",
    "handoff": "bundle",
}


@lru_cache(maxsize=1)
def catalog():
    return parse((ASSETS / "workbench" / "functions.json").read_text(encoding="utf-8"))


def match(text, terms):
    # Short tokens must not match inside another identifier (C2 / C27, STA / static).
    score = 0
    for term in terms:
        token = re.escape(term)
        if term[0].isascii() and term[0].isalnum():
            token = r"(?<![a-z0-9])" + token
        if term[-1].isascii() and term[-1].isalnum():
            token += r"(?![a-z0-9])"
        if re.search(token, text):
            score = max(score, 8 + min(len(term), 12))
    return score


def cues(scene):
    scores = {k: 0 for k in catalog()}
    if scene:
        for key in scene["focus"]:
            scores[key] = max(5, scores[key])
        for fact in scene["facts"]:
            for index, key in enumerate(fact["routes"]):
                scores[key] = max(scores[key], fact["priority"] - index)
    if not max(scores.values()):
        scores["survey"] = 1
    return scores


# Also embedded into the offline page. Match a whole instance path before its
# leaf label. Numbers in e.g. a pattern index or a DRC rule are not step IDs.
SCOPE_SYNTAX = {
    "ordinal": r"(?<![a-z0-9_])(?:stage|step|阶段|步骤)\s*#?\s*([0-9]+)(?![a-z0-9_])"
    r"|第\s*([0-9]+)\s*(?:步|个?阶段|$)",
    "identifier": r"(?<![a-z0-9_])(?:[a-z_][a-z0-9_-]*)(?:[./][a-z0-9_-]+)*",
    "instance": r"(?:实例|(?<![a-z0-9_])instance)\s*[:：#=]?\s*([a-z_][a-z0-9_./-]*)",
    "stage": r"(?:阶段|步骤|(?<![a-z0-9_])(?:stage|step)(?![a-z]))\s*[:：#=]?\s*([a-z_][a-z0-9_./-]*)",
    "numbered": r"_[0-9]+$",
    "messages": {
        "not_found": "当前项目未找到指定的阶段或实例，请核对阶段编号或完整实例路径。",
        "ambiguous": "匹配到多个阶段或实例，请用准确的阶段编号或完整路径指定一个对象。",
    },
}


def _target(scene, query):
    """Keep unresolved explicit references distinct from an unscoped request."""
    if not scene or not query:
        return None, None, None
    rows = scene["stages"]
    stages = set()
    nodes = set()
    numbers = [a or b for a, b in re.findall(SCOPE_SYNTAX["ordinal"], query)]
    if re.fullmatch("[0-9]+", query) and any(r["id"].isdigit() for r in rows):
        numbers.append(query)
    for number in numbers:
        exact = [r["id"] for r in rows if r["id"] == number]
        matches = exact or [
            r["id"] for r in rows if r["id"].isdigit() and r["id"].lstrip("0") == number.lstrip("0")
        ]
        if not matches:
            return None, None, "not_found"
        stages.update(matches)

    explicit_nodes = set(re.findall(SCOPE_SYNTAX["instance"], query))
    explicit_stages = set(re.findall(SCOPE_SYNTAX["stage"], query))
    prefixes = {r["id"].lower().split(".")[0] for r in rows if "." in r["id"]}
    roots = {n["id"].lower().split("/")[0] for n in scene["nodes"]}
    tokens = set(re.findall(SCOPE_SYNTAX["identifier"], query))
    if any(r["id"].lower() == query for r in rows + scene["nodes"]):
        tokens = {query}
    for token in tokens:
        if token != query and len(token) < 3 and token not in explicit_nodes | explicit_stages:
            continue
        found = [
            r["id"]
            for r in rows
            if r["id"].lower() == token
            and (token == query or token in explicit_stages or "." in token or "_" in token)
        ]
        if found and token not in explicit_nodes:
            stages.update(found)
            continue
        names = [n["id"] for n in scene["nodes"] if token in (n["id"].lower(), n["label"].lower())]
        if names and token not in explicit_stages:
            nodes.update(names)
        elif (
            token in explicit_nodes | explicit_stages
            or ("." in token and token.split(".")[0] in prefixes)
            or ("/" in token and token.split("/")[0] in roots)
            or re.search(SCOPE_SYNTAX["numbered"], token)
        ):
            return None, None, "not_found"
    if len(stages) + len(nodes) > 1:
        return None, None, "ambiguous"
    stage = next((s for s in rows if s["id"] in stages), None)
    node = next((n for n in scene["nodes"] if n["id"] in nodes), None)
    return stage, node, None


def _score(query, key, rule):
    text = query
    for phrase in rule.get("neutral", []):
        text = text.replace(phrase, " ")
    hit = 30 if query == key else match(text, rule["terms"] + [rule["name"].lower()])
    if hit:
        return hit + rule["priority"]
    return int(bool(match(text, rule.get("fallback", []))))


def _route(scene, question):
    require(isinstance(question, str) and len(question) <= 600, "provide a short task or symptom")
    query = " ".join(question.lower().split())
    stage, node, issue = _target(scene, query)
    scores = cues(scene)
    # Object IDs can contain check names, e.g. retarget.core2. Only score the question.
    subject = stage or node
    symptom = query
    if subject:
        tokens = {subject["id"].lower(), subject.get("label", "").lower()}
        symptom = re.sub(
            SCOPE_SYNTAX["identifier"],
            lambda m: " " if m[0] in tokens else m[0],
            query,
        ).strip()
    matches = {k: _score(symptom, k, r) for k, r in catalog().items()}
    k = max(scores, key=lambda k: (matches[k], scores[k]))
    if issue:
        return k if max(matches.values()) else "survey", "unresolved", None, None, issue
    if stage and (query == stage["id"].lower() or not max(matches.values())):
        return stage["recommended"], "stage", stage["id"], None, None
    if node and not max(matches.values()):
        return node["recommended"], "instance", None, node["id"], None
    if query and not max(matches.values()):
        return "survey", "clarify", None, None, None
    basis = (
        "query"
        if query
        else "evidence"
        if scene and max(scores.values()) > 5
        else "scope"
        if scene
        else "clarify"
    )
    return k, basis, stage["id"] if stage else None, node["id"] if node else None, None


def choose(scene, question):
    return _route(scene, question)[:2]


def action(key):
    entry = catalog()[key]
    return {
        **{
            k: entry[k]
            for k in ("name", "target", "first", "expected", "otherwise", "inputs", "caution", "support")
        },
        "command": COMMANDS[entry["recipe"]],
    }


def recommend(scene: dict, question: str) -> dict:
    result = scoped_recommendation(scene, *_route(scene, question))
    if result["primary"] == "drc" and isinstance(question, str):
        terms = [r for r in ("c2", "c3", "c4", "a6", "a14", "a16") if match(question.lower(), [r])]
        if terms:
            result["evidence"].sort(
                key=lambda f: not match((f["title"]+" "+f["detail"]).lower(), terms)
            )
    return result


def scoped_recommendation(scene, key, basis, stage=None, instance=None, issue=None):
    """Apply the same scope rules to typed questions and explicit UI selections."""
    step = action(key)
    if (
        scene
        and scene["origin"] == "unbound-log"
        and key in ("receipt", "coverage", "atpg", "scan", "edt", "simulation")
    ):
        step["command"] = COMMANDS["debug"]
    facts = scene["facts"] if scene else []
    observations = sorted(
        (
            f
            for f in facts
            if not issue
            and key in f["routes"]
            and (not stage or f.get("stage") == stage)
            and (not instance or instance in f.get("instances", ()))
        ),
        key=lambda r: -r["priority"],
    )
    attention = [f for f in facts if f["severity"] == "blocker" and f not in observations]
    source = CONTEXT.get(catalog()[key]["recipe"])
    missing = [SCOPE_SYNTAX["messages"][issue]] if issue else []
    if basis == "clarify":
        missing.append("请给出目标、现象或一个阶段编号，例如 C27、图样首错、预算、交接。")
    if not scene or not source or source not in scene["sources"]:
        missing.extend(step["inputs"])
    elif scene:
        missing.extend(f["detail"] for f in observations if f["severity"] == "unknown")
        if key in ("c27", "pattern"):
            missing.append("同次波形与网表需通过独立诊断核验。")
        if (stage or instance) and not observations:
            missing.append("当前对象或阶段缺少相应证据，请核对同一范围的报告。")
    hint = next(
        (
            f["hint"]
            for f in observations
            if f.get("hint") and (key == f["routes"][0] or key == "retarget" and f["routes"][0] == "access")
        ),
        "",
    )
    next_check = missing[0] if issue else hint + step["first"]
    return dict(
        schema=1,
        stage=stage,
        instance=instance,
        primary=key,
        basis=basis,
        scope_issue=issue,
        action=step,
        next_check=next_check,
        evidence=observations,
        attention=attention,
        missing=missing,
        alternatives=[
            dict(id=x, name=catalog()[x]["name"], target=catalog()[x]["target"])
            for x in catalog()[key]["other"]
        ],
        origin=scene["origin"] if scene else "guidance",
        execution_authorized=False,
        signoff_granted=False,
    )


def public_recommendation(bound, query):
    from dft_agent.inspection.scene import from_profile

    scene = from_profile(
        bound["base"],
        bound["data"],
        bound.get("profile"),
        bound.get("run_dir"),
        bound.get("log"),
        bound.get("delivery"),
    )
    result = recommend(scene, query)
    # The tool can expose selected guidance and compact evidence only.
    # Never expose raw commands, grant contents, prompt text or personal records.
    result["action"].pop("command")
    for f in result["evidence"] + result["attention"]:
        for k in ("ref", "stage", "instances", "hint"):
            f.pop(k, None)
    for k in ("stage", "instance"):
        result.pop(k, None)
    return result


def explain(result):
    step = result["action"]
    lines = [step["name"] + "　" + step["target"]]
    for f in result["attention"]:
        lines.append(f"项目另有阻断　[{f['id']}] {f['title']}　{f['detail']}")
    for f in result["evidence"]:
        lines.append(f"[{f['id']}] {f['title']}　{f['detail']}")
    lines.append("要准备　" + "、".join(step["inputs"]))
    lines += ["待确认　" + m for m in result["missing"] if m not in step["inputs"]]
    lines += [
        "先验证　" + result["next_check"],
        "若符合　" + step["expected"],
        "若不符　" + step["otherwise"],
        "边界　" + step["caution"],
        "命令模板　" + step["command"],
    ]
    return "\n".join(lines) + "\n"
