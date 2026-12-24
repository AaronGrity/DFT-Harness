"""Production obligations come from the operator, independently of the review."""
import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.core.records import sha
from tests.console.test_console import cli
from tests.flow.review_samples import review, save
from tests.flow.test_prepare import design

POLICY = ("--require-review", "scan_en=SIG-03")


class ProductionReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "source"
        self.opts = [*design(self.root), "--signal", "scan_en=d", "--format", "json"]
        plan = json.loads(cli("flow", "plan", *self.opts).stdout)
        self.record = review(dict(design="chip", instance="chip", version="rev3", topology="flat",
                                  release="2026.1", sources=sha(plan["discovery"]["sources"])), "required")

    def run_case(self, name, evidence=True, gap=True):
        draft, job = self.home / ("draft-"+name), self.home / ("job-"+name)
        path = self.home / "record.json"
        auth = ("--expert-review", path, "--expert-sha256", save(path, self.record)) if evidence else ()
        args = (*self.opts, *auth, *POLICY)
        plan = json.loads(cli("flow", "plan", *args).stdout)
        self.assertEqual(plan["review_policy"]["missing"], ["scan_en=SIG-03"] if gap else [])
        legacy = json.loads(cli("flow", "plan", *self.opts, *auth).stdout)
        self.assertNotEqual(plan["proposal_sha256"], legacy["proposal_sha256"])
        doc = json.loads(cli("flow", "build", *args, "--proposal-sha256", plan["proposal_sha256"],
                             "--out", draft).stdout)
        # Binding expects a reviewed script already installed in the source tree.
        if not gap:
            (self.root / "rtl.drc.do").write_bytes((draft / doc["stages"][0]["script"]).read_bytes())
        for command in ("bind", "prepare"):
            flags = (command, draft, "--root", self.root, "--stage", "rtl.drc", *auth,
                     "--manifest-sha256", doc["manifest_sha256"], "--format", "json")
            target = job if command == "prepare" else job.with_suffix(".json")
            for policy in [(), ("--require-review", "scan_en=SIG-02")]:
                cli("flow", *flags, *policy, "--out", target, status=1)
                self.assertFalse(target.exists())
            cli("flow", *flags, *POLICY, "--out", target, status=int(gap))
            self.assertEqual(target.exists(), not gap)

    def test_required_supported_port_authorizes_only_review_copy(self):
        self.run_case("ok", gap=False)

    def test_missing_advisory_incomplete_and_unmatched_reviews_cannot_prepare(self):
        self.run_case("missing", evidence=False)
        group = self.record["groups"][0]
        group.update(level="verified", action="advise")
        self.run_case("advisory")
        group.update(level="required", action="prepare", complete=False)
        self.run_case("incomplete")
        group.update(complete=True, applies=False)
        self.run_case("not-applicable")
        group.update(applies=True, role="reset")
        self.run_case("wrong-role")

    def test_strict_option_is_repeatable_and_only_accepts_known_signal_rules(self):
        for val in ("missing", "typo=SIG-03", "scan_en=SIG-10", "scan_en=DRC-01", "scan_en=SIG-03"):
            cli("flow", "plan", *self.opts, *POLICY, "--require-review", val, status=1)
        plan = json.loads(cli("flow", "plan", *self.opts, *POLICY, "--require-review", "reset=SIG-06").stdout)
        self.assertEqual(plan["review_policy"]["missing"], ["reset=SIG-06", "scan_en=SIG-03"])
