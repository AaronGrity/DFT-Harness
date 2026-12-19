"""The immutable Debug Case keeps evidence and handoff files traceable."""

import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.core.records import compact
from dft_agent.core.resources import digest
from dft_agent.diagnostics import debug_case


def session(log_sha):
    return {
        "schema": 1,
        "command": "debug",
        "log": "/tmp/run.log",
        "evidence": {
            "log_sha256": log_sha,
            "status": "NO_ERROR_DETECTED",
            "error_count": 0,
            "warning_count": 1,
            "categories": ["C27"],
            "first_errors": [],
            "drc_findings": [],
            "miscompares": [],
            "coverage_pct": {},
        },
        "investigation": None,
        "decision": "REVIEW",
        "next_actions": ["核对波形"],
        "limitations": ["没有自动签核"],
    }


class DebugCase(unittest.TestCase):
    def test_case_is_deterministic_and_hash_linked(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("log\n", encoding="utf-8")
            s = session(digest(log))
            case = debug_case.create(s, "chip-a", log)
            first = root / "case.json"
            stamp = debug_case.write(case, first)
            loaded, actual = debug_case.load(first)
            self.assertEqual(stamp, actual)
            self.assertEqual(case, loaded)
            self.assertEqual(debug_case.summary(loaded, actual)["links"], [])

    def test_link_requires_existing_chain_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("log\n", encoding="utf-8")
            case_path = root / "case.json"
            debug_case.write(debug_case.create(session(digest(log)), "local", log), case_path)
            advice = root / "advice.json"
            advice.write_bytes(compact({"schema": 1}) + b"\n")
            linked = root / "linked.json"
            debug_case.link(case_path, "advice", advice, linked)
            advice.write_text("changed\n", encoding="utf-8")
            case, _ = debug_case.load(linked)
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                debug_case.verify_links(case)

    def test_source_log_is_pinned(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("log\n", encoding="utf-8")
            case = debug_case.create(session(digest(log)), "local", log)
            log.write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source log digest"):
                debug_case.verify_links(case)

    def test_plan_must_pin_parent_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("log\n", encoding="utf-8")
            case_path = root / "case.json"
            parent = debug_case.create(session(digest(log)), "local", log)
            parent_stamp = debug_case.write(parent, case_path)
            plan = root / "plan.json"
            plan.write_bytes(compact({"schema": 1, "debug_case_sha256": "0" * 64}) + b"\n")
            with self.assertRaisesRegex(ValueError, "not bound"):
                debug_case.link(case_path, "plan", plan, root / "next.json")
            plan.write_bytes(compact({"schema": 1, "debug_case_sha256": parent_stamp}) + b"\n")
            debug_case.link(case_path, "plan", plan, root / "next.json")

    def test_case_rejects_forged_session_digest(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("log\n", encoding="utf-8")
            case = debug_case.create(session(digest(log)), "local", log)
            case["session"]["decision"] = "BLOCKED"
            with self.assertRaisesRegex(ValueError, "session digest"):
                debug_case.validate(case)

    def test_full_lifecycle_reports_complete_after_all_hash_links(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            log = root / "run.log"
            log.write_text("synthetic DFT run\n", encoding="utf-8")
            case_path = root / "case.json"
            stamp = debug_case.write(debug_case.create(session(digest(log)), "pilot", log), case_path)
            current = case_path
            for kind in debug_case.KINDS:
                linked = root / (kind + ".json")
                payload = {"schema": 1, "origin": "synthetic-pilot", "kind": kind}
                if kind == "plan":
                    payload["debug_case_sha256"] = stamp
                linked.write_bytes(compact(payload) + b"\n")
                successor = root / (kind + "-case.json")
                result = debug_case.link(current, kind, linked, successor)
                current = successor
                stamp = result["sha256"]
            final, manifest = debug_case.load(current)
            debug_case.verify_links(final)
            summary = debug_case.summary(final, manifest)
            self.assertTrue(summary["complete"])
            self.assertEqual(summary["missing"], [])
            self.assertEqual(summary["links"], list(debug_case.KINDS))
