"""Offline conversion of a cited suggestion into a data-only trial request.

The site-pinned baseline.trial names one stage-private JSON file. Its original
schema 1 object contains target, input_path, mode_mapping and chain_count.
input_paths and modes are approved alternatives for that target only.
chain_range is an inclusive pair of positive integers or an empty list.
The approved wrapper must report a clean, sealed failure with just these
three log lines and exit code 0 to qualify for a retry.

    Error: DFT_TEMPLATE <field>
    // command: set_current_design <target>
    // command: exit

Run propose --plan FILE --advice FILE, save stdout, then use
trial RUN --candidate FILE. After acceptance, export RUN prints the exact
before/after objects for engineer review. Serialize them with core.records.compact.
"""
import json

from dft_agent.advice import advisor


def propose(advice: dict, plan: dict, debug_case_path=None, advice_path=None) -> dict:
    if debug_case_path:
        from dft_agent.diagnostics import debug_case

        case, _ = debug_case.load(debug_case_path)
        debug_case.verify_links(case)
        debug_case.require_link(case, "advice", advice_path)
        # Keep the case requirement here so library users receive the same
        # guard as the CLI, without widening the candidate schema.
    draft = dict(schema=1, status="DRAFT", reason="requires separate review")
    if type(plan.get("schema")) is not int or plan["schema"] != 1:
        raise ValueError("invalid plan")
    raw = advice.get("suggestion", advice)
    requested = raw.get("candidate") if isinstance(raw, dict) else None
    if isinstance(requested, dict) and requested.get("field") not in (
            "input_path", "mode_mapping", "chain_count"):
        return draft
    # A bare answer cannot establish its own set of visible citations.
    if "suggestion" not in advice or not isinstance(advice.get("evidence"), dict):
        return draft
    suggestion = advisor.suggest(advice, json.dumps(advice["suggestion"]))
    candidate = suggestion["candidate"]
    trial = plan["baseline"].get("trial")
    if not candidate or not trial or candidate["template"] != trial["template"]:
        return draft
    field, value = candidate["field"], candidate["value"]
    stage = next(s for s in plan["stages"] if s["id"] == trial["stage"])
    original = trial["original"]
    bounds = trial["chain_range"]
    if (stage["checks"].get("design") != original["target"]
            or field not in plan["policy"]["allowed_changes"]
            or not stage["limits"]["candidate_retries"] or value == original[field]
            or field == "input_path" and (value not in trial["input_paths"]
                                          or value not in stage["reads"]
                                          or value not in plan["input_manifest"])
            or field == "mode_mapping" and value not in trial["modes"]
            or field == "chain_count" and not (len(bounds) == 2 and bounds[0] <= value <= bounds[1])):
        return draft
    return dict(schema=1, run_id=plan["run_id"], stage_id=stage["id"], **candidate)
