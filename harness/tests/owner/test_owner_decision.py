"""Public facts, private first judgments and isolated model requests."""

import http.server
import io
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from dft_agent.advice import disclosure as policy
from dft_agent.mcp.stdio import serve

from tests.owner.test_delivery import cli, digest, evaluate, record
from tests.owner.test_owner_changes import baseline_for_review, reviewed


def packet(b=None):
    if not b:
        b = baseline_for_review()
        record(b)
    return dict(
        schema=1,
        case_id="B1-review",
        project_id=b["baseline"]["project_id"],
        purpose="signoff",
        domain="atpg",
        question="证据是否足以提交本核？",
        baseline_sha256=digest(b["baseline"]),
        subject_sha256=evaluate(b)["delivery_sha256"],
        evidence=[
            dict(id="E1", text="test coverage total 91%, goal 90%", critical=True, model=True),
            dict(id="E2", text="personal-control-token", critical=False, model=False),
        ],
    )


def answer(**changes):
    return dict(
        dict(
            recommendation="PROCEED",
            views={"E1": "support"},
            reason="scope verified",
            counterexample="denominator changed",
            next_check="check the fault population",
            change_if="stop if the fault set differs",
        ),
        **changes,
    )


def resolution():
    return dict(
        by="lead",
        reviewed=["E1", "E2"],
        decision="PROCEED",
        reason="count verified",
        experiment="read same-run ATPG report",
        observation="200 faults confirmed",
        residual_risk="no serial extrapolation",
    )


class Decisions(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.session = self.root / "record"
        self.question = packet()
        self.sent = []

    def save(self, name, content):
        p = self.root / name
        p.write_text(json.dumps(content))
        return p

    def act(self, name, *args, rc=0):
        p = cli("decision", name, "--session", self.session, *args)
        self.assertEqual(p.returncode, rc, (p.stdout, p.stderr))
        if rc:
            self.assertNotIn(b"personal-control-token", p.stderr)
            return None
        return json.loads(p.stdout)

    def start(self):
        return self.act("start", "--case", self.save("question", self.question))

    def first(self, rc=0):
        return self.act(
            "first", "--answer", self.save("opinion", answer(reason="first-private-token")), rc=rc
        )

    def grant(self, channel, grant):
        scope = {channel: grant}
        return self.save(
            "grant",
            dict(
                schema=1,
                version=1,
                project_id="demo",
                site=scope,
                project=scope,
                expires_at=int(time.time()) + 1000,
            ),
        )

    @contextmanager
    def endpoint(self, response=None):
        sent = self.sent

        class Receiver(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                sent.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                self.send_response(200)
                self.end_headers()
                data = dict(
                    model="mock-qwen", choices=[dict(message=dict(content=json.dumps(response or answer())))]
                )
                self.wfile.write(json.dumps(data).encode())

        with http.server.HTTPServer(("127.0.0.1", 0), Receiver) as server:
            url = "http://127.0.0.1:%s/api" % server.server_port
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                rule = dict(
                    recipient=url,
                    model="mock-qwen",
                    purpose="independent_review",
                    fields=["question", "evidence.id", "evidence.text"],
                )
                with patch.dict(os.environ, DFT_API_URL=url, DFT_API_MODEL="mock-qwen"):
                    yield self.grant("model", rule)
            finally:
                server.shutdown()
                thread.join()

    def test_first_answer(self):
        self.start()
        self.assertEqual(self.session.stat().st_mode & 0o777, 0o600)
        offline = self.save("recorded", answer(recommendation="HOLD", views={"E1": "oppose"}))
        self.act("agent", "--answer", offline, rc=1)
        self.first()
        self.first(rc=1)
        before = self.session.read_bytes()
        self.act("compare", rc=1)
        self.assertEqual(before, self.session.read_bytes())
        a = self.act("agent", "--answer", offline)
        self.assertNotIn("first-private-token", str(a))
        self.act("agent", "--answer", offline, rc=1)
        result = self.act("compare")
        self.assertEqual(result["conflicts"], ["E1"])
        self.assertTrue(result["recommendations_differ"])
        self.assertTrue(result["independent_first"])
        self.assertFalse(result["dual_complete"])
        self.assertEqual(result["model_origin"], "replay")
        self.assertEqual(result["not_visible"], ["E2"])
        self.session.write_bytes(self.session.read_bytes().replace(b"first-private-token", b"replaced"))
        self.act("compare", rc=1)

    def test_prepare_does_not_reveal_human_or_previous_decision(self):
        b = baseline_for_review()
        record(b)
        subject = evaluate(b)["delivery_sha256"]
        b["signoff"] = reviewed(b, "signoff", subject)
        b["signoff"]["reason"] = "prior-vote-DO-NOT-SHARE"
        path = self.save("bundle", b)
        r = cli("decision", "prepare", "--bundle", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        question = json.loads(r.stdout)
        self.assertEqual(question["subject_sha256"], subject)
        self.assertEqual(question["purpose"], "signoff")
        self.assertIn("91", str(question["evidence"]))
        for text in ("prior-vote-DO-NOT-SHARE", "RECOMMEND_SUBMIT", "reviewed", "lead"):
            self.assertNotIn(text, str(question))
        self.question = question
        self.start()

    def test_selected_waiver_packet_is_bound_to_attempt(self):
        from tests.owner.test_owner_changes import exception_case

        b = exception_case()
        req = self.save("b", b)
        r = cli("decision", "prepare", "--bundle", req, "--waiver", "sa")
        self.assertEqual(r.returncode, 0, r.stderr)
        case = json.loads(r.stdout)
        self.assertEqual(case["subject_sha256"], b["waivers"][0]["subject_sha256"])
        self.assertEqual(case["purpose"], "waiver")

    def test_chinese_hidden_reference_is_rejected(self):
        self.start()
        self.first()
        self.act("agent", "--answer", self.save("bad", answer(reason="根据E2说明")), rc=1)

    def test_access_is_private_even_after_external_permission_change(self):
        self.start()
        self.session.chmod(0o644)
        self.first(rc=1)

    def test_emergency(self):
        self.start()
        info = self.act("urgent")
        self.assertTrue(info["actions"])
        self.assertTrue(info["assisted"])
        self.first()
        self.act("agent", "--answer", self.save("second", answer()))
        result = self.act("compare")
        self.assertFalse(result["independent_first"])
        self.assertFalse(result["dual_complete"])
        self.assertIn("manual", result["next_step"])
        self.act("start", "--case", self.save("copy", self.question), rc=1)

    def test_model_refuses_hidden_or_fabricated_ids(self):
        self.start()
        self.first()
        for x in ["E2", "E3"]:
            self.act("agent", "--answer", self.save("bad", answer(views={x: "support"})), rc=1)
        self.act("compare", rc=1)

    def test_loopback(self):
        self.start()
        self.first()
        with self.endpoint() as grant:
            args = ("--disclosure", grant)
            preview = self.act("agent", *args)
            self.assertFalse(self.sent)
            self.act("agent", *args, "--send", "--preview-sha256", "f" * 64, rc=1)
            self.assertFalse(self.sent)
            self.act("agent", *args, "--send", "--preview-sha256", preview["preview_sha256"])
        self.assertEqual(self.sent, preview["requests"])
        for sentinel in ["first-private-token", "personal-control-token", "B1-review"]:
            self.assertNotIn(sentinel, self.sent[0])
        result = self.act("compare")
        self.assertTrue(result["dual_complete"])
        self.assertIn("counterexample", result["first"])
        self.assertIsNone(result["review"])
        bad = dict(resolution(), reviewed=["E1"])
        self.act("resolve", "--answer", self.save("bad", bad), rc=1)
        resolved = self.act("resolve", "--answer", self.save("res", resolution()))
        b = baseline_for_review()
        record(b)
        approval = reviewed(b, "signoff", self.question["subject_sha256"])
        approval["review"] = resolved["review"]
        b["signoff"] = approval
        self.assertNotIn("first-private-token", str(approval))
        self.assertEqual(evaluate(b)["core"]["state"], "RECOMMEND_SUBMIT")
        approval["review"]["subject_sha256"] = "0" * 64
        self.assertEqual(evaluate(b)["core"]["state"], "REVIEW")

    def test_missing_critical_fact(self):
        self.question["evidence"][1]["critical"] = True
        self.start()
        self.first()
        with self.endpoint() as grant:
            preview = self.act("agent", "--disclosure", grant)
            self.act("agent", "--disclosure", grant, "--send", "--preview-sha256", preview["preview_sha256"])
        self.assertFalse(self.act("compare")["dual_complete"])
        self.act("resolve", "--answer", self.save("res", resolution()), rc=1)

    def test_no_malformed_model_record(self):
        self.start()
        self.first()
        with self.endpoint(dict(answer(), execute="now")) as grant:
            preview = self.act("agent", "--disclosure", grant)
            self.act(
                "agent", "--disclosure", grant, "--send", "--preview-sha256", preview["preview_sha256"], rc=1
            )
        self.act("compare", rc=1)

    def test_disclosure(self):
        b = baseline_for_review()
        record(b)
        b["baseline"]["requirements"][0]["owner"] = "personal-control-token"
        source = self.save("bundle", b)
        p = self.save("project", dict(name="demo", schema=2, root="."))
        access = dict(
            recipient="stdio",
            model="",
            purpose="query",
            fields=[
                "dft_delivery.core.state",
                "dft_delivery.items.id",
                "dft_delivery.items.owner",
                "dft_delivery.competency",
                "dft_delivery.items.attempts.evidence_ids",
            ],
        )
        grant = self.grant("mcp", access)
        import subprocess
        import sys

        from dft_agent.core import resources

        def query():
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    resources.HOME / "agent.py",
                    "query",
                    "dft_delivery",
                    "-p",
                    p,
                    "--delivery",
                    source,
                    "--disclosure",
                    grant,
                ],
                capture_output=True,
            )

        expected = dict(core=dict(state="UNCONFIRMED"), items=[dict(id="sa")])
        raw = query()
        self.assertEqual(raw.returncode, 0, raw.stderr)
        self.assertEqual(json.loads(raw.stdout), expected)

        def mcp():
            reqs = [
                dict(jsonrpc="2.0", method="initialize", id=1),
                dict(jsonrpc="2.0", method="notifications/initialized"),
                dict(jsonrpc="2.0", method="tools/list", id=2),
                dict(jsonrpc="2.0", method="tools/call", params=dict(name="dft_delivery"), id=3),
            ]
            data = io.StringIO("".join(json.dumps(r) + "\n" for r in reqs))
            out = io.StringIO()
            serve(
                self.root,
                dict(name="demo"),
                stdin=data,
                stdout=out,
                rules=policy.bind(grant, "demo"),
                delivery=source,
            )
            return [json.loads(s)["result"] for s in out.getvalue().splitlines()]

        results = mcp()
        self.assertEqual(json.loads(results[-1]["content"][0]["text"]), expected)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in results[1]["tools"]))
        self.assertNotIn("personal-control-token", str(results))
        b["baseline"]["project_id"] = "wrong"
        self.save("bundle", b)
        self.assertNotEqual(query().returncode, 0)
        self.assertTrue(mcp()[-1]["isError"])
