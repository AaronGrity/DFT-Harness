"""Field ceilings, context pins and the isolated example for read-only hosts."""

import tempfile
import time
from pathlib import Path

from dft_agent.advice import disclosure as policy
from dft_agent.core import resources
from dft_agent.core.errors import require
from dft_agent.core.records import parse

# Unlike a manually configured local query, a generated host connection can
# never opt in to arbitrary fields. Reapply this ceiling on every ticket.
STAGE = "id task tool needs scan_mode atpg_mode fault_model flow.status flow.features flow.fault flow.missing"
FINDING = "finding_id rule disposition line origin status log_status release"
ALLOWED = {
    "dft_recommend": """primary basis origin action.name action.target action.first action.expected action.otherwise
   action.inputs action.caution action.support next_check evidence.id evidence.title evidence.severity
   evidence.origin evidence.detail attention.id attention.title attention.origin attention.severity
   attention.detail alternatives.id alternatives.name alternatives.target missing execution_authorized signoff_granted""",
    "dft_plan": "synthetic draft_only full_flow " + " ".join("stages." + k for k in STAGE.split()),
    "dft_stage": "order " + " ".join("stage." + k for k in STAGE.split()),
    "dft_review": """findings.code findings.level run.request.complete run.full_flow.complete run.full_flow.passed
   run.full_flow.total run.stages.id run.stages.status run.stages.exit synthetic stages.id stages.needs""",
    "dft_delivery": """project_id origin site_verified core.state items.id items.state items.domain
   items.coverage_decision items.blocked_by top.complete top.pending""",
    "dft_debug": """log_status drc_truncated drc_findings.id drc_findings.rule drc_findings.line drc_findings.disposition
   pattern_debug.first_bound pattern_debug.first.pattern pattern_debug.first.cycle pattern_debug.first.actual
   pattern_debug.first.expected miscompares simulated_scan_patterns""",
    "dft_explain_rule": FINDING + " next_check check_line detail_complete",
    "dft_trace_path": FINDING
    + " matched_loads reported_loads unresolved_loads scope primitive_kinds inversions",
    "dft_inspect_window": FINDING
    + """ observation readers_agree window_ps pulses_ps.source pulses_ps.control
   observed_delay_ps.assertion observed_delay_ps.release q_transition_ps same_tick_as_control""",
    "dft_trace_x": """observation origin disposition window_ps x_onset_ps first_observed_x_ps x_end_ps
   x_at_rising_edges_ps clock_has_unknown readers_agree candidate_count masked_count opened_at_ps
   candidates.evidence_id candidates.kind candidates.level candidates.observed_since_ps candidates.onset_ps""",
    "dft_wave_review": """kind origin disposition finding at_ps edge_ps edge_count gap candidate_count
   readers_agree recheck_status repair_hint next_check root_cause_confirmed execution_authorized signoff_granted""",
    "dft_diagnose_mismatch": """observation disposition origin window_ps readers_agree first_divergence_ps
   scan_cell_mapped reference_used first.pattern first.cycle first.shift_cycle first.time_ps first.actual
   first.expected hypotheses.id hypotheses.kind hypotheses.actual hypotheses.reference hypotheses.onset_ps
   hypotheses.at_ps hypotheses.evidence hypotheses.check hypotheses.falsify captures.evidence_id captures.role
   captures.level captures.edge_ps captures.q_ps captures.reset_assertion_ps captures.scan_enable masked_count
   violation_count recheck_status opened_at_ps""",
}
FIELD_LIMIT = frozenset(f"{tool}.{key}" for tool, keys in ALLOWED.items() for key in keys.split())
EXAMPLE_TOOLS = ("dft_capabilities", "dft_plan", "dft_stage", "dft_recommend")
FILES = (
    "run_dir",
    "delivery",
    "log",
    "case",
    "x_case",
    "wave_case",
    "pattern_case",
    "netlist",
    "wave",
    "sdf",
    "reference",
    "recheck",
    "recheck_log",
)


def context_files(args):
    """Pin the small project and evidence descriptors. Payloads have separate readers."""
    files = {}
    if args.project not in ("ssn", "stack"):
        files["project"] = Path(args.project).resolve(strict=True)
    for flag in ("delivery", "case", "x_case", "wave_case", "pattern_case"):
        path = getattr(args, flag)
        if path:
            files[flag] = path.absolute()
    if args.run_dir:
        for name in (
            "plan.json",
            "published.json",
            "state.json",
            "project-state.json",
            "stage-verification.json",
        ):
            files[name] = args.run_dir.absolute() / name
    return files


def scoped_rules(path, project_id, digest, args=None):
    rules = policy.bind(path, project_id)
    rules.update(field_limit=FIELD_LIMIT, pinned_policy=digest)
    if args is not None:
        rules.update(context_files=context_files(args), pinned_context=args.context_sha256)
    require(policy.permitted_tools(rules), "MCP policy is expired, changed, or has no eligible fields")
    return rules


def serve_example():
    """Use no host-selected files or persistent grant, including when invoked directly."""
    from dft_agent.mcp.stdio import serve

    data = parse((resources.ASSETS / "examples" / "tam.json").read_text(encoding="utf-8"))
    require(data["synthetic"] is True and data["name"] == "tam", "invalid demonstration profile")
    fields = sorted(f for f in FIELD_LIMIT if f.split(".", 1)[0] in EXAMPLE_TOOLS)
    scope = {"mcp": {"recipient": "stdio", "purpose": "query", "model": "", "fields": fields}}
    rules = {
        "schema": 1,
        "project_id": "tam",
        "site": scope,
        "project": scope,
        "version": 1,
        "expires_at": int(time.time()) + 86400,
    }
    with tempfile.TemporaryDirectory(prefix="dft-example-") as folder:
        return serve(Path(folder), data, rules=rules, strict=True)
