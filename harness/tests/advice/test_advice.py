import json
import os
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from dft_agent.advice.advisor import suggest
from dft_agent.advice.reference import scoped


class Advice(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.docs = root / "catalog.json"
        self.profile = root / "profile.json"
        self.profile.write_text(json.dumps(dict(name="P", schema=2)))
        self.scope = dict(schema=1, project_id="P", release="2025.4", object="u1", assembly="A")
        row = dict(self.scope, origin="snapshot", source="report:12", text="C27 FAIL",
                   visibility="project")
        rows = [row] + [dict(row, text="C27 SECRET", **change) for change in [
            dict(project_id="Q"), dict(release="2026.1"), dict(object="u2"),
            dict(assembly="B"), dict(visibility="private"), dict(origin="experience", reviewed=False)]]
        self.docs.write_text(json.dumps(dict(schema=1, entries=rows)))
        self.ctx = dict(schema=1, evidence={"E1": row})
        self.valid = dict(evidence=["E1"], hypothesis="Check chain count", recheck_targets=["E1"],
                          candidate=dict(template="scan", field="chain_count", value=42))
        self.rules = root / "rules.json"

    def test_evidence_only(self):
        self.assertEqual(suggest(self.ctx, json.dumps(self.valid)), self.valid)
        for update in [dict(evidence=["E9"]), dict(shell="run"), dict(status="PASS"), dict(grant={}),
                       dict(recheck_targets=["E9"]), dict(hypothesis=""), dict(candidate={}),
                       *[dict(candidate=dict(self.valid["candidate"], **change)) for change in
                         [dict(value=True), dict(field="clock"), dict(shell="run"),
                          dict(field="input_path", value="../escape"), dict(field="mode_mapping", value=";exec")]]]:
            with self.assertRaises(ValueError):
                suggest(self.ctx, json.dumps(dict(self.valid, **update)))
        for raw in ("broken", '{"candidate":null,'+json.dumps(self.valid)[1:]):
            with self.assertRaises(ValueError):
                suggest(self.ctx, raw)

    def test_partial_match_in_long_manual(self):
        row = dict(self.scope, origin="manual", source="guide:17", visibility="project",
                   text="background " * 100 + "C27 affected pins")
        self.docs.write_text(json.dumps(dict(schema=1, entries=[row])))
        hit, = scoped("C27 diagnosis", self.scope, self.docs)
        self.assertIn("C27 affected pins", hit["text"])
        self.assertLessEqual(len(hit["text"]), 460)

    def test_scope(self):
        rows = scoped("C27", self.scope, self.docs)
        self.assertEqual([r["project_id"] for r in rows], ["P"])
        self.assertEqual(rows[0]["text"], "C27 FAIL")
        self.assertEqual(rows[0]["release_conflicts"], [{"release":"2026.1","source":"report:12"}])

    def cli(self, *extra, task="debug"):
        return subprocess.run([sys.executable, "-B", str((Path(__file__).resolve().parents[2] / "agent.py")),
                               "suggest", "C27", "-p", str(self.profile), "--docs", str(self.docs),
                               "--task", task, "--release", "2025.4", "--object", "u1", "--assembly", "A",
                               *extra], capture_output=True, text=True, env=self.env)

    def test_cli(self):
        calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(handler):
                calls.append(handler.rfile.read(int(handler.headers["Content-Length"])))
                handler.send_response(self.status)
                handler.end_headers()
                handler.wfile.write(json.dumps(dict(choices=[dict(message=dict(content=self.answer))])).encode())

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:%d/chat" % server.server_port
        self.env = dict(os.environ, DFT_API_MODEL="fixture", DFT_API_URL=url, DFT_API_KEY="")
        grant = dict(model=dict(recipient=url, purpose="suggest", model="fixture", fields=["evidence.text"]))
        self.rules.write_text(json.dumps(dict(schema=1, version=1, project_id="P", expires_at=2099999999,
                                              site=grant, project=grant)))
        before = self.docs.read_bytes()
        self.assertNotIn("SECRET", self.cli("--SECRET").stderr)
        offline = json.loads(self.cli().stdout)
        self.assertEqual(offline["facts"], scoped("C27", self.scope, self.docs))
        args = ["--disclosure", str(self.rules)]
        skills = set()
        for task in ("architecture", "atpg", "interconnect", "debug"):
            view = json.loads(self.cli(*args, task=task).stdout)
            messages = json.loads(view["requests"][0])["messages"]
            skills.add(messages[0]["content"])
            self.assertEqual(json.loads(messages[1]["content"]), {"evidence":{"E1":{"text":"C27 FAIL"}}})
        self.assertEqual(len(skills), 4)
        self.assertFalse(calls)
        self.status = 200
        args.extend(["--send", "--preview-sha256", view["preview_sha256"]])
        for self.status, self.answer in [(200, json.dumps(self.valid)), (200, "broken"), (504, "")]:
            result = json.loads(self.cli(*args).stdout)
            self.assertEqual(result["execution_count"], 0)
            self.assertEqual(result["facts"], [{"text":"C27 FAIL"}])
            self.assertEqual(result.get("suggestion"), self.valid if self.answer.startswith("{") else None)
        self.assertEqual(calls, [view["requests"][0].encode()] * 3)
        rules = json.loads(self.rules.read_text())
        for change in [dict(project_id="Q"), dict(project={"model":dict(grant["model"], fields=["question"])})]:
            self.rules.write_text(json.dumps(dict(rules, **change)))
            self.assertNotEqual(self.cli(*args).returncode, 0)
        self.rules.write_text(json.dumps(rules))
        self.assertNotEqual(self.cli(*args, "--object", "u2").returncode, 0)
        self.assertNotEqual(self.cli(*args, "--object", "missing").returncode, 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.docs.read_bytes(), before)
