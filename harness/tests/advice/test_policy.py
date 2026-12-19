import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from dft_agent.advice import disclosure as policy
from dft_agent.cli import main as agent
from dft_agent.mcp import stdio as mcp_stdio
from dft_agent.project import profiles as projects

from tests import samples

SECRET = "SECRET_TEST_42"


def rules_for(channel, fields, project_id="local", purpose=None):
    model = channel == "model"
    grant = dict(recipient=os.environ["DFT_API_URL"] if model else "stdio",
                 purpose=purpose or ("ask" if model else "query"),
                 model=os.environ["DFT_API_MODEL"] if model else "", fields=fields)
    return dict(schema=1, project_id=project_id, version=1, expires_at=int(time.time())+300,
                site={channel: grant}, project={channel: dict(grant)})


class Channels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "rules"
        self.sent = []
        sent, file = self.sent, self.file

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                sent.append(self.rfile.read(int(self.headers["Content-Length"])))
                file.write_text("{}")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"bad"}}]}')

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, DFT_API_URL=f"http://127.0.0.1:{server.server_port}/chat",
                         DFT_API_MODEL="fixture", DFT_API_KEY=SECRET)
        env.start()
        self.addCleanup(env.stop)

    def test_channels(self):
        for channel in ("model", "mcp", "experience"):
            rules = rules_for(channel, ["facts.line", "question"])
            rules["site"][channel]["fields"] = ["facts.line"]
            ticket = policy.preview(dict(question=SECRET, facts=[dict(line=7, text=SECRET)],
                                         **{"facts.line": SECRET}), channel, rules)
            self.assertEqual(json.loads(policy.release(ticket, rules)), {"facts": [{"line": 7}]})
            for key in ticket:
                with self.assertRaises(PermissionError):
                    policy.release(dict(ticket, **{key: None}), rules)
            self.file.write_text(json.dumps(rules))
            disk = policy.bind(self.file, "local")
            ticket = policy.preview(dict(facts=[dict(line=7)]), channel, disk)
            rules["project"][channel]["fields"] = []
            self.file.write_text(json.dumps(rules))
            with self.assertRaises(PermissionError):
                policy.release(ticket, disk)

    def test_wire(self):
        for action in ("ask", "benchmark"):
            args = [action] + (["SSN "+SECRET] if action == "ask" else [])
            fields = ["evidence.line", "choices.A", "choices.B", "choices.C", "notes", "question"]
            if action == "ask":
                fields.remove("question")
            rules = rules_for("model", fields, "local" if action == "ask" else action, action)
            with self.assertRaises(PermissionError):
                agent.run(agent.parser().parse_args(args+["--send"]))
            self.file.write_text(json.dumps(rules))
            args += ["--disclosure", str(self.file)]
            view = agent.run(agent.parser().parse_args(args))
            self.assertNotIn(SECRET, json.dumps(view))
            args += ["--send", "--preview-sha256", view["preview_sha256"]]
            for key in ("DFT_API_MODEL", "DFT_API_URL", "DFT_API_MAX_TOKENS"):
                with patch.dict(os.environ, {key: "33"}), self.assertRaises(PermissionError):
                    agent.run(agent.parser().parse_args(args))
            self.assertFalse(self.sent)
            with self.assertRaises(PermissionError):
                agent.run(agent.parser().parse_args(args))
            self.assertEqual(self.sent, [view["requests"][0].encode()])
            self.assertNotIn(SECRET.encode(), self.sent.pop())

    def test_stdio(self):
        for profile in ("ssn", str(Path(__file__).resolve().parents[2] / "examples/flat.json")):
            root = samples.design(self, profile) if profile == "ssn" else None
            base, data = projects.profile(profile, root)
            rules = rules_for("mcp", ["dft_plan.stages.id"], data["name"])
            self.file.write_text(json.dumps(rules))
            args = ["-p", profile, "--disclosure", str(self.file)]
            if root is not None:
                args.extend(["--root", str(root)])
            cli = agent.run(agent.parser().parse_args(["query", *args, "dft_plan"]))
            self.assertTrue(cli["stages"])
            msgs = [dict(method="initialize", id=1), dict(method="notifications/initialized"),
                    dict(method="tools/list", id=2)]
            for name, kwargs in (("dft_plan", {}), ("approve", {}), ("dft_debug", {"path": SECRET}),
                                 ("dft_stage", {"stage": SECRET})):
                msgs.append(dict(method="tools/call", id=3, params=dict(name=name, arguments=kwargs)))
            stream = "\n".join(json.dumps(dict(m, jsonrpc="2.0")) for m in msgs)
            result = subprocess.run([sys.executable, "-B", Path(__file__).resolve().parents[2] / "agent.py", "mcp", *args],
                                    text=True, input=stream, capture_output=True, check=True)
            self.assertNotIn(SECRET, result.stdout+result.stderr)
            rows = list(map(json.loads, result.stdout.splitlines()))
            self.assertEqual({t["name"] for t in rows[1]["result"]["tools"]},
                             {"dft_capabilities", "dft_plan", "dft_review", "dft_stage", "dft_lookup"})
            descriptions = {t["name"]: t["description"] for t in rows[1]["result"]["tools"]}
            self.assertIn("version-sensitive", descriptions["dft_lookup"])
            self.assertIn("DRC", descriptions["dft_lookup"])
            self.assertEqual(json.loads(rows[2]["result"]["content"][0]["text"]), cli)
            self.assertTrue(rows[3]["error"] and rows[4]["error"] and rows[5]["result"]["isError"])
            with patch("dft_agent.mcp.tools.query", side_effect=RuntimeError(SECRET)):
                out = io.StringIO()
                mcp_stdio.serve(base, data, stdin=io.StringIO(stream), stdout=out, rules=rules)
                self.assertNotIn(SECRET, out.getvalue())

    def test_project_expiry_target_and_retry(self):
        rules = rules_for("model", ["evidence.line"])
        self.file.write_text(json.dumps(rules))
        with self.assertRaises(PermissionError):
            policy.preview({}, "model", policy.bind(self.file, "other"))
        with self.assertRaises(PermissionError):
            policy.preview({}, "model", dict(rules, expires_at=0))
        with self.assertRaises(PermissionError):
            policy.preview({}, "mcp", rules)
        args = ["ask", "SSN", "--disclosure", str(self.file)]
        view = agent.run(agent.parser().parse_args(args))
        args += ["--send", "--preview-sha256", view["preview_sha256"]]
        for change in (dict(version=2), dict(expires_at=0)):
            self.file.write_text(json.dumps(dict(rules, **change)))
            with self.assertRaises(PermissionError):
                agent.run(agent.parser().parse_args(args))
        self.file.write_text(json.dumps(rules))
        with patch("dft_agent.advice.advisor.http.client.HTTPConnection") as http:
            def revoke(*a, **kw):
                self.file.write_text("{}")
                return http.return_value
            http.side_effect = revoke
            with self.assertRaises(PermissionError):
                agent.run(agent.parser().parse_args(args))
            http.return_value.request.assert_not_called()
        self.assertFalse(self.sent)

    def test_denied_docs_and_issues(self):
        docs = self.file.with_suffix(".txt")
        docs.write_text("SSN " + SECRET)
        log = self.file.with_suffix(".log")
        log.write_text("Error: " + SECRET)
        args = ["ask", "SSN " + SECRET, "--docs", str(docs), "--include-docs", "--log", str(log),
                "--disclosure", str(self.file)]
        self.file.write_text(json.dumps(rules_for("model", ["evidence.line", "evidence.log_status"])))
        view = agent.run(agent.parser().parse_args(args))
        self.assertIn("FAIL", str(view))
        self.assertNotIn(SECRET, str(view))
        bad = subprocess.run([sys.executable, "-B", Path(__file__).resolve().parents[2] / "agent.py", "mcp", "-p", SECRET],
                             text=True, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn(SECRET, bad.stdout + bad.stderr)

    def test_bound_snapshot(self):
        from tests.runs import test_history
        case = test_history.History()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.project()
        rules = rules_for("mcp", ["dft_review.run.complete", "dft_review.run.stages.status"], "fixture")
        self.file.write_text(json.dumps(rules))
        args = ["-p", str(case.run_dir / "profile.json"), "--disclosure", str(self.file),
                "--run-dir", str(case.run_dir), "--root", str(case.case)]
        cli = agent.run(agent.parser().parse_args(["query", *args, "dft_review"]))
        self.assertEqual(cli, dict(run=dict(complete=True, stages=[dict(status="PASS")])))
        msgs = [dict(method="initialize", id=1), dict(method="notifications/initialized"),
                dict(method="tools/call", id=2, params=dict(name="dft_review", arguments={})),
                dict(method="tools/call", id=3, params=dict(name="dft_review", arguments=dict(path=SECRET)))]
        stream = "\n".join(json.dumps(dict(m, jsonrpc="2.0")) for m in msgs)
        result = subprocess.run([sys.executable, "-B", Path(__file__).resolve().parents[2] / "agent.py", "mcp", *args],
                                text=True, input=stream, capture_output=True, check=True)
        rows = list(map(json.loads, result.stdout.splitlines()))
        self.assertEqual(json.loads(rows[1]["result"]["content"][0]["text"]), cli)
        self.assertTrue(rows[2]["error"])
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        rules["project_id"] = "filter_fabric"
        self.file.write_text(json.dumps(rules))
        args[1] = "ssn"
        args = args[:-2] + ["--root", str(samples.design(self, "ssn"))]
        with self.assertRaises((PermissionError, ValueError)):
            agent.run(agent.parser().parse_args(["query", *args, "dft_review"]))

    def test_transport_requires_confirmation(self):
        from dft_agent.advice import advisor
        rules = rules_for("model", ["evidence.line"])
        ticket = advisor.prepare(advisor.pack("SSN"), "ask", rules)
        view = policy.requests([ticket], rules, False, None)
        self.assertNotIn("proofs", view)
        proof = policy.requests([ticket], rules, True, view["preview_sha256"])["proofs"][0]
        other = advisor.prepare(advisor.pack("SSN"), "ask", rules, retry=True)
        with self.assertRaises(PermissionError):
            advisor.post(other, rules, proof)
        with patch.dict(os.environ, DFT_API_KEY="rotated"), self.assertRaises(PermissionError):
            advisor.post(ticket, rules, proof)
        with self.assertRaises(PermissionError):
            advisor.post(ticket, rules)
        self.assertFalse(self.sent)

    def test_escaped_credentials(self):
        from dft_agent.advice import advisor
        rules = rules_for("model", ["question", "evidence.text"])
        for key in ('test"key', 'test\\key'):
            for field in ("question", "text"):
                with self.subTest(key=key, field=field), patch.dict(os.environ, DFT_API_KEY=key):
                    data = dict(task="查询", question=key if field == "question" else "query",
                                evidence=dict(E1=dict(text="prefix "+key if field == "text" else "note")))
                    with self.assertRaises(PermissionError):
                        advisor.prepare(data, "ask", rules)

    def test_guided_requires_notes(self):
        from dft_agent.advice import benchmark
        rules = rules_for("model", ["question", "choices.A", "choices.B", "choices.C"],
                          "benchmark", "benchmark")
        with self.assertRaises(PermissionError):
            benchmark.benchmark(rules=rules)
