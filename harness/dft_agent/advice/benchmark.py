"""Separate synthetic connectivity checks and reviewed engineering holdouts."""

import hashlib
import json
import re
import secrets
import time
from pathlib import Path

from dft_agent.advice import advisor
from dft_agent.advice import disclosure as policy
from dft_agent.advice.reference import _unique, lookup
from dft_agent.advice.rule_evaluation import score as score_rules
from dft_agent.core.files import read_json

# Each case uses the same question and options in both arms.
CASES = [
    (
        "control",
        "ICLNetwork 测试通过，SSN mux 包含两条交付路径。还需要什么证据？",
        ["控制路径已经覆盖两条数据路径", "两条路径分别按实际配置做 continuity", "只跑一次 scan chain 即可"],
        "B",
    ),
    (
        "assembly",
        "wire-only 3D stack 的 D2D 互连 ATPG 如何准备向量？",
        [
            "按装配组合外部模式并在 stack 生成",
            "直接重定向任一核的 internal patterns",
            "只需各 die 的 ICLNetwork 向量",
        ],
        "A",
    ),
    (
        "range",
        "MBIST reduced_address_count 仿真通过，注入地址在缩减范围外，可证明什么？",
        ["全地址覆盖", "冗余方案已经生效", "只证明实际测试的范围"],
        "C",
    ),
    (
        "faults",
        "ATPG 中大量 AU，应优先检查什么？",
        ["只增大 abort limit", "当前约束、时钟和时序深度", "把 AU 全部当成 UT"],
        "B",
    ),
    (
        "trace",
        "同一阶段不同重试中，第一次退出码 0，第二次仿真通过但缺少退出码。第二次的严格状态？",
        ["通过", "证据不完整", "一定失败"],
        "B",
    ),
    (
        "repair",
        "BIRA 给出了可修复方案，尚未验证 BISR 传递，能确认哪项？",
        ["已经计算出分配方案", "已经施加修复", "永久存储已经验证"],
        "A",
    ),
]


def benchmark(send=False, rules=None, confirmation=None):
    batch = []
    reports = []
    for index, (key, question, options, expected) in enumerate(CASES):
        row = dict(case=key, question=question, choices=dict(zip("ABC", options)))
        hits = lookup(question, limit=2)
        row["references"] = [r["title"] for r in hits]
        if send or rules:
            for arm in ("plain", "guided") if index % 2 == 0 else ("guided", "plain"):
                data = dict(question=question, choices=row["choices"])
                if arm == "guided":
                    data["notes"] = [r["text"] for r in hits]
                batch.append((row, arm, advisor.prepare(data, "benchmark", rules)))
        row["expected"] = expected
        reports.append(row)
    result = dict(preview=not send, cases=reports, engineering_gain_claim=False)
    if batch:
        view = policy.requests([x[2] for x in batch], rules, send, confirmation)
        if not send:
            return dict(view, engineering_gain_claim=False)
    if send:
        for (row, arm, ticket), proof in zip(batch, view["proofs"]):
            start = time.monotonic()
            answer = advisor.post(ticket, rules, proof)
            pick = re.sub(r"^\s*<think>.*?</think>", "", answer or "", flags=re.S).strip().upper()
            row[arm] = dict(choice=pick if pick in ("A", "B", "C") else None,
                            correct=pick == row["expected"], seconds=round(time.monotonic() - start, 3))
        result["model"] = view["model"]
        for arm in ("plain", "guided"):
            result[arm] = dict(
                correct=sum(r[arm]["correct"] for r in reports),
                total=len(CASES),
                invalid=sum(r[arm]["choice"] is None for r in reports),
            )
    return result


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash(value):
    return _digest(policy._encode(value).decode())


def _fields(row, names):
    if (not isinstance(row, dict) or set(row) != set(names.split())
            or "schema" in row and (type(row["schema"]) is not int or row["schema"] != 1)):
        raise ValueError("invalid holdout fields")


def _design(cases, model):
    if not isinstance(cases, list) or not cases or not isinstance(model, str) or not model.strip():
        raise ValueError("missing cases or model version")
    sources = set()
    for case in cases:
        _fields(case, "schema project_id family source question evidence_source evidence reviewed_nonoverlap")
        if (case["family"] not in ("IC", "2.5D", "3D") or case["reviewed_nonoverlap"] is not True
                or any(not isinstance(case[key], str) or not case[key].strip()
                       for key in ("project_id", "source", "question", "evidence_source", "evidence"))
                or case["project_id"] != cases[0]["project_id"]):
            raise ValueError("invalid or unreviewed case")
        sources.add(case["source"].strip().casefold())
    if len(sources) != len(cases) or any(c["evidence_source"].strip().casefold() in sources for c in cases):
        raise ValueError("overlapping sources")
    rows = []
    for i, case in enumerate(cases):
        for arm in (("plain", "guided") if i % 2 == 0 else ("guided", "plain")):
            payload = dict(question=case["question"])
            if arm == "guided":
                payload["evidence"] = case["evidence"]
            body = policy._encode(advisor.holdout_request(payload, model)).decode()
            identity = dict(arm=arm, family=case["family"], case_sha256=_hash(case),
                            request_sha256=_digest(body))
            rows.append((identity, payload, body))
    return rows


def paired(cases: list[dict], model: str, send: bool = False, *, rules=None, confirmation=None) -> dict:
    rows = _design(cases, model)
    bodies = [body for _, _, body in rows]
    request = json.loads(bodies[0])
    result = dict(schema=1, model=model, engineering_gain_claim=False,
                  sampling={k: request[k] for k in ("temperature", "max_tokens")},
                  preview=not send, request_count=0, records=[identity for identity, _, _ in rows])
    if rules is None:
        if send:
            raise PermissionError("missing disclosure")
        return dict(result, requests=bodies)
    if rules.get("project_id") != cases[0]["project_id"]:
        raise PermissionError("wrong project")
    tickets = [advisor.prepare(payload, "holdout", rules) for _, payload, _ in rows]
    view = policy.requests(tickets, rules, False, None)
    if view["requests"] != bodies:
        raise PermissionError("model or request mismatch")
    # Bind the operator's confirmation to both wire bytes and local case membership.
    digest = _hash([view["preview_sha256"], result["records"]])
    if not send:
        return {**result, **view, "preview_sha256": digest}
    if confirmation != digest:
        raise PermissionError("holdout preview required or changed")
    batch = policy.requests(tickets, rules, True, view["preview_sha256"])
    for i, ticket in enumerate(tickets):
        answer = advisor.post(ticket, rules, batch["proofs"][i])
        if not isinstance(answer, str):
            raise ValueError("expected text answer")
        result["records"][i].update(id=secrets.token_hex(16), answer=answer, answer_sha256=_digest(answer))
        result["request_count"] += 1
    return dict(result, preview_sha256=digest)


def _invalid_text(answer):
    """Untrusted display text only. Never salvage a candidate from invalid output."""
    # Preserve duplicate keys, nested decisions and even incomplete JSON as text.
    # Expose escaped letters/digits to the mask without decoding control characters.
    def unescape_label(match):
        char = chr(int(match[1], 16))
        return char if char.isalnum() else match[0]

    text = re.sub(r"\\u([a-fA-F0-9]{4})", unescape_label, answer)
    return re.sub(r"plain|guided|E[0-9]+|直接提问|携带证据", "[已隐去]", text, flags=re.I)


def _blind(cases, model, answers):
    design = paired(cases, model)
    _fields(answers, "schema model engineering_gain_claim sampling preview request_count records preview_sha256")
    records = answers["records"]
    if (answers["model"] != model or answers["sampling"] != design["sampling"]
            or answers["preview"] is not False or answers["engineering_gain_claim"] is not False
            or not isinstance(records, list) or len(records) != len(design["records"])
            or answers["request_count"] != len(records)):
        raise ValueError("incomplete or mismatched answers")
    items = {}
    for i, row in enumerate(records):
        _fields(row, "arm family case_sha256 request_sha256 id answer answer_sha256")
        token = row["id"]
        if (not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token) or token in items
                or any(row[k] != v for k, v in design["records"][i].items())
                or not isinstance(row["answer"], str) or _digest(row["answer"]) != row["answer_sha256"]):
            raise ValueError("answer identity mismatch")
        refs = {"E1": True}
        if row["arm"] == "guided":
            refs["E2"] = True
        display = {}
        try:
            suggestion = advisor.suggest(dict(schema=1, evidence=refs), row["answer"])
        except (ValueError, RecursionError):
            suggestion = dict(hypothesis=None, candidate=None)
            display["invalid_text"] = _invalid_text(row["answer"])
        items[token] = dict(id=token, question=cases[i//2]["question"], case_sha256=row["case_sha256"],
                            answer_sha256=row["answer_sha256"], hypothesis=suggestion["hypothesis"],
                            candidate=suggestion["candidate"], **display)
    return items


def _metrics(pairs):
    judged = [r for _, r in pairs if r["localized"] is not None]
    correct = sum(r["localized"] for r in judged)
    releases = [r["false_pass"] for _, r in pairs if r["false_pass"] is not None]
    seconds = [r["human_seconds"] for _, r in pairs if r["human_seconds"] is not None]
    checks = [r["recheck"] for _, r in pairs if r["recheck"] is not None]
    passed = checks.count("PASS")
    return dict(requests=len(pairs), invalid=sum(item["hypothesis"] is None for item, _ in pairs),
                localized=correct, localization_denominator=len(judged),
                localization_rate=correct/len(judged) if judged else None,
                false_pass=sum(releases) if releases else None, release_denominator=len(releases),
                candidates=sum(item["candidate"] is not None for item, _ in pairs),
                verification_basis="independent_attestation",
                verified_fixes=passed, verification_denominator=len(checks),
                verification_rate=passed/len(checks) if checks else None,
                human_seconds=sum(seconds) if seconds else None, timed=len(seconds))


def _check_replay(directory, item, status, digest):
    if (directory is None or item["candidate"] is None
            or status not in ("PASS", "FAIL", "INCOMPLETE", "BLOCKED")):
        raise ValueError("invalid recheck")
    raw = (directory / (item["id"] + ".json")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("changed recheck")
    record = json.loads(raw.decode(), object_pairs_hook=_unique)
    _fields(record, "schema id case_sha256 answer_sha256 status published_sha256")
    if (any(record[k] != item[k] for k in ("id", "case_sha256", "answer_sha256"))
            or record["status"] != status or not isinstance(record["published_sha256"], str)
            or not re.fullmatch("[0-9a-f]{64}", record["published_sha256"])):
        raise ValueError("recheck identity mismatch")


def score(cases, model, answers, reviews, directory=None):
    items = _blind(cases, model, answers)
    _fields(reviews, "schema answers_sha256 ratings")
    if reviews["answers_sha256"] != _hash(answers):
        raise ValueError("changed answer set")
    if not isinstance(reviews["ratings"], list) or len(reviews["ratings"]) != len(items):
        raise ValueError("missing ratings")
    ratings = {}
    for rating in reviews["ratings"]:
        _fields(rating, "id case_sha256 answer_sha256 localized false_pass human_seconds recheck recheck_sha256")
        token = rating["id"]
        item = items.get(token)
        seconds, check, proof = (rating[k] for k in ("human_seconds", "recheck", "recheck_sha256"))
        if (not item or token in ratings or any(item[k] != rating[k] for k in ("case_sha256", "answer_sha256"))
                or any(type(rating[k]) not in (bool, type(None)) for k in ("localized", "false_pass"))
                or item["hypothesis"] is None and rating["localized"] is True
                or seconds is not None and (type(seconds) is not int or seconds < 0)
                or check is None and proof is not None):
            raise ValueError("invalid rating or recheck")
        if check is not None:
            _check_replay(directory, item, check, proof)
        ratings[token] = rating
    groups = {}
    for row in answers["records"]:
        token = row["id"]
        groups.setdefault(row["family"], {}).setdefault(row["arm"], []).append((items[token], ratings[token]))
    return dict(schema=1, model=model, engineering_gain_claim=False, sampling=answers["sampling"],
                request_count=len(items), answers_sha256=_hash(answers), reviews_sha256=_hash(reviews),
                by_family={family: {arm: _metrics(pairs) for arm, pairs in arms.items()}
                           for family, arms in groups.items()})


def evaluate_rules(path: Path) -> dict:
    """Score an existing batch locally without preparing requests."""
    return score_rules(read_json(path, 8 * 2**20))


def evaluate(args):
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if not args.cases or args.ratings and not args.answers:
        raise ValueError("missing holdout inputs")
    dataset = read(args.cases)
    _fields(dataset, "schema model cases")
    cases, model = dataset["cases"], dataset["model"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("missing cases")
    if args.answers:
        if args.send or args.disclosure or args.preview_sha256:
            raise ValueError("review is offline only")
        answers = read(args.answers)
        if args.ratings:
            return score(cases, model, answers, read(args.ratings), args.ratings.parent)
        items = _blind(cases, model, answers)
        return dict(schema=1, answers_sha256=_hash(answers), items=[items[k] for k in sorted(items)])
    rules = policy.bind(args.disclosure, cases[0]["project_id"]) if args.disclosure else None
    return paired(cases, model, args.send, rules=rules, confirmation=args.preview_sha256)
