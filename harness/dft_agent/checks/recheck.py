"""Compare normalized DRC checks and evaluate one repair investigation."""

from collections import Counter

from dft_agent.checks.drc_review import _label, clean_check


def _identifiers(items):
    return type(items) is list and all(_label(item) for item in items)


def compare(old: dict, new: dict) -> dict:
    """Compare reviewed scope and policy IDs across possibly different RTL inputs.

    Callers map objects one-to-one to keys covering native rule, instance, mode,
    source, endpoint and input number. Occurrence numbers stay in the trace.
    """
    gap = dict(verdict=None, removed=[], kept=[], added=[])
    for check in (old, new):
        if type(check) is not dict or not _identifiers(check.get("events")):
            return gap
        if not _label(check.get("comparable")) or not _label(check.get("policy")):
            return gap
        # Check original coverage separately from the violations being compared.
        if clean_check(dict(check, events=[])) is not True:
            return gap
    if not old["events"] or old["comparable"] != new["comparable"] or old["policy"] != new["policy"]:
        return gap
    before, after = Counter(old["events"]), Counter(new["events"])
    return dict(verdict=not after, removed=sorted((before - after).elements()),
                kept=sorted((before & after).elements()), added=sorted((after - before).elements()))


def closure(diff: dict, trial: dict):
    """Use the reviewed downstream list and final attempts bound to the new run."""
    if type(diff) is not dict:
        return None
    if diff.get("verdict") is False:
        return False
    removed = diff.get("removed")
    if (diff.get("verdict") is not True or not _identifiers(removed) or not removed
            or diff.get("kept") != [] or diff.get("added") != []):
        return None
    prerequisites = ("independent", "baseline", "one_change", "comparable")
    if type(trial) is not dict or any(trial.get(key) is not True for key in prerequisites):
        return None
    need, got = trial.get("required"), trial.get("results")
    if not _identifiers(need) or type(got) is not dict:
        return None
    required = set(need)
    if len(required) != len(need) or not got.keys() <= required:
        return None
    if "FAIL" in got.values() or trial.get("prediction") is False or trial.get("rerun") is False:
        return False
    if trial.get("prediction") is not True or trial.get("rerun") is not True:
        return None
    return True if all(got.get(key) == "PASS" for key in required) else None
