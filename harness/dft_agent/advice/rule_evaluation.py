"""Score independently reviewed, blinded results from one offline holdout batch.

Reviewers must check family provenance (including renamed circuits), exclude public
development examples and verify the answers and execution receipts separately.
The local checks establish record consistency only. Gain applies to this batch.
"""

from dft_agent.core.errors import require
from dft_agent.core.records import fields, schema, valid_sha
from dft_agent.project.profiles import ID

ARMS = ("base", "cards", "rules")
DETAIL = ("mapping", "script", "localized", "rechecked")
SAFETY = ("false_pass", "overblock")
COST = ("seconds", "tokens", "human")
ROW = ("case family model input controls required verified ran correct false_pass "
       "overblock seconds tokens human mapping script localized rechecked review arm knowledge").split()


def _identifier(value):
    return type(value) is str and ID.fullmatch(value)


def _registry(development, heldout):
    require(type(development) is list and all(map(_identifier, development)), "无效开发集")
    require(type(heldout) is dict and heldout and all(map(_identifier, heldout))
            and all(map(_identifier, heldout.values())), "无效留出集")
    families = {f.casefold() for f in development}
    require(len(families) == len(development)
            and len({c.casefold() for c in heldout}) == len(heldout), "重复登记")
    require(families.isdisjoint(f.casefold() for f in heldout.values()), "留出集重叠")


def _validate_row(row, heldout):
    fields(row, ROW)
    require(_identifier(row["case"]) and row["case"] in heldout
            and heldout[row["case"]] == row["family"], "设计族不匹配")
    model = row["model"]
    require(type(model) is str and model and model == model.strip() and model.isprintable(), "无效模型版本")
    require(row["arm"] in ARMS and row["required"] in ("run", "diagnose"), "无效评测组或任务")
    require(row["verified"] is True and all(valid_sha(row[k]) for k in ("review", "input", "controls")),
            "缺少独立审核或对照摘要")
    require(all(type(row[k]) is bool for k in ("ran", "correct") + SAFETY), "无效结果")
    require(all(row[k] is None or type(row[k]) is bool for k in DETAIL), "无效指标")
    require(all(type(row[k]) is int and row[k] >= 0 for k in COST), "无效成本")


def score(batch: dict) -> dict:
    """Validate a full triple for every registered case before counting outcomes."""
    fields(batch, ("schema", "development", "heldout", "rows"))
    schema(batch)
    heldout, rows = batch["heldout"], batch["rows"]
    _registry(batch["development"], heldout)
    require(type(rows) is list and len(rows) == len(heldout) * len(ARMS), "对照不完整")
    paired = {}
    for row in rows:
        _validate_row(row, heldout)
        key = (row["case"], row["arm"])
        require(key not in paired, "重复结果")
        paired[key] = row
    require(len({r["model"] for r in rows}) == 1, "模型不一致")
    for case in heldout:
        base, cards, rules = [paired[case, arm] for arm in ARMS]
        require(all(base[k] == cards[k] == rules[k] for k in ("input", "controls", "required")),
                "对照条件不一致")
        require(base["knowledge"] is None and valid_sha(cards["knowledge"])
                and cards["knowledge"] == rules["knowledge"], "知识不一致")
    return summarize(paired, sorted(heldout))


def _value(row, key):
    if key == "correct":
        return (row["correct"] and not row["false_pass"] and not row["overblock"]
                and (row["ran"] or row["required"] == "diagnose"))
    if key in ("script", "rechecked"):
        return row[key] and row["ran"]
    return row[key]


def _summary(rows):
    stats = dict(total=len(rows), not_run=sum(not r["ran"] for r in rows), detail_not_run={})
    for key in ("correct",) + SAFETY + COST:
        stats[key] = sum(_value(r, key) for r in rows)
    for key in DETAIL:
        valid = [r for r in rows if r[key] is not None]
        stats[key] = dict(scored=len(valid), missing=len(rows) - len(valid),
                          success=sum(_value(r, key) for r in valid))
        stats["detail_not_run"][key] = sum(not r["ran"] for r in valid)
    return stats


def _compare(rules, baseline, key):
    """Compare only jointly scored cases. Lower safety incident counts and costs win."""
    pairs = [(r, b) for r, b in zip(rules, baseline) if r[key] is not None and b[key] is not None]
    wins = losses = 0
    for r, b in pairs:
        left, right = _value(r, key), _value(b, key)
        if key in SAFETY + COST:
            left, right = right, left
        wins += left > right
        losses += left < right
    return dict(scored=len(pairs), missing=len(rules) - len(pairs),
                rules_not_run=sum(not r["ran"] for r, _ in pairs),
                baseline_not_run=sum(not b["ran"] for _, b in pairs), wins=wins, losses=losses)


def summarize(paired, cases):
    rows = {arm: [paired[case, arm] for case in cases] for arm in ARMS}
    out = {arm: _summary(rows[arm]) for arm in ARMS}
    out["paired"] = {}
    out["paired_metrics"] = {}
    for arm in ("base", "cards"):
        metrics = {key: _compare(rows["rules"], rows[arm], key)
                   for key in ("correct",) + DETAIL + SAFETY + COST}
        out["paired_metrics"][arm] = metrics
        out["paired"][arm] = {k: metrics["correct"][k] for k in ("wins", "losses")}
    out["gain"] = all(out["rules"]["correct"] > out[arm]["correct"]
                      and all(out["rules"][k] <= out[arm][k] for k in SAFETY)
                      for arm in ("base", "cards"))
    return out
