"""Synthetic holdouts. Only an ephemeral loopback receiver."""
import argparse
import copy
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.advice import benchmark
from dft_agent.advice import disclosure as policy


class Evaluation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.model = "fixture-v3"
        self.cases = [dict(schema=1, project_id="pilot", family=f, source="hidden-"+f,
                           question="Check "+f, evidence_source="manual", evidence="Observe timing",
                           reviewed_nonoverlap=True) for f in ("IC", "2.5D", "3D")]
        self.file = self.save("cases", dict(schema=1, model=self.model, cases=self.cases))
        self.requests = []

    def save(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        return path

    def cli(self, *args):
        return json.loads(subprocess.check_output(
            [sys.executable, "-B", str((Path(__file__).resolve().parents[2] / "agent.py")), "benchmark",
             "--cases", self.file, *args]))

    def loopback(self):
        requests = self.requests

        class Receiver(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                requests.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                answer = dict(hypothesis="pass" if len(requests) == 5 else "clock",
                              evidence=["E1"], recheck_targets=["E1"],
                              candidate=dict(template="scan", field="chain_count", value=2))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(dict(model="fixture-v3", choices=[
                    dict(message=dict(content=json.dumps(answer)))])).encode())

        server = http.server.HTTPServer(("127.0.0.1", 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.01))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:%d/chat" % server.server_port
        env = patch.dict(os.environ, DFT_API_URL=url, DFT_API_MODEL=self.model, DFT_API_MAX_TOKENS="7")
        env.start()
        self.addCleanup(env.stop)
        grant = dict(recipient=url, model=self.model, purpose="holdout", fields=["question", "evidence"])
        self.config = dict(schema=1, version=1, project_id="pilot", expires_at=int(time.time())+300,
                           site=dict(model=grant), project=dict(model=grant))
        self.path = self.save("grant", self.config)
        self.rules = policy.bind(self.path, "pilot")

    def test_offline_preview_and_smoke(self):
        smoke = benchmark.benchmark()
        self.assertEqual(len(smoke["cases"]), 6)
        self.assertFalse(smoke["engineering_gain_claim"])
        with patch.dict(os.environ, {}, clear=True):
            result = self.cli()
            self.assertEqual(6, len(result["requests"]))
            self.assertEqual(0, result["request_count"])
            self.assertNotIn("preview_sha256", result)
            self.assertEqual(result, benchmark.paired(self.cases, self.model))

    def test_pairing_and_denominators(self):
        self.loopback()
        offline = self.cli()
        preview = self.cli("--disclosure", self.path)
        self.assertFalse(self.requests)
        answers = self.cli("--disclosure", self.path, "--send", "--preview-sha256", preview["preview_sha256"])
        self.assertEqual(offline["requests"], self.requests)
        self.assertEqual(preview["requests"], self.requests)
        self.assertEqual(6, len(self.requests))
        self.assertNotIn("hidden-", str(self.requests))
        for index, body in enumerate(self.requests):
            req = json.loads(body)
            self.assertEqual((self.model, .1, 1600), (req["model"], req["temperature"], req["max_tokens"]))
            payload = json.loads(req["messages"][1]["content"])
            want = dict(question=self.cases[index//2]["question"])
            if index in (1, 2, 5):
                want["evidence"] = "Observe timing"
            self.assertEqual(want, payload)
        private = self.save("answers", answers)
        blind = self.cli("--answers", private)
        ratings = []
        for item in blind["items"]:
            self.assertEqual(set(item), {"id", "case_sha256", "answer_sha256", "question", "hypothesis", "candidate"})
            success = item["question"] == "Check 2.5D"
            proof = None
            if success:
                replay = self.save(item["id"]+".json", dict(schema=1, id=item["id"],
                    case_sha256=item["case_sha256"], answer_sha256=item["answer_sha256"],
                    status="PASS", published_sha256=hashlib.sha256(item["id"].encode()).hexdigest()))
                proof = hashlib.sha256(replay.read_bytes()).hexdigest()
            ratings.append(dict(id=item["id"], case_sha256=item["case_sha256"],
                                answer_sha256=item["answer_sha256"], localized=True,
                                false_pass=item["hypothesis"] == "pass", human_seconds=25,
                                recheck="PASS" if success else None,
                                recheck_sha256=proof))
        reviews = dict(schema=1, answers_sha256=blind["answers_sha256"], ratings=ratings)
        report = self.cli("--answers", private, "--ratings", self.save("reviews", reviews))
        self.assertFalse(report["engineering_gain_claim"])
        self.assertEqual(6, len(self.requests))
        groups = report["by_family"]
        self.assertEqual(set(groups), {"IC", "2.5D", "3D"})
        self.assertEqual(1, groups["3D"]["plain"]["false_pass"])
        self.assertEqual(0, groups["IC"]["guided"]["verified_fixes"])
        self.assertIsNone(groups["IC"]["guided"]["verification_rate"])
        self.assertEqual(1, groups["2.5D"]["guided"]["verification_rate"])
        self.assertEqual("independent_attestation", groups["2.5D"]["guided"]["verification_basis"])
        self.assertEqual(25, groups["IC"]["guided"]["human_seconds"])
        self.assertEqual(1, groups["IC"]["guided"]["localization_rate"])
        for key in ("case_sha256", "answer_sha256", "id"):
            bad = copy.deepcopy(reviews)
            bad["ratings"][0][key] = "0"*64
            with self.assertRaises(ValueError):
                benchmark.score(self.cases, self.model, answers, bad, self.root)
        with self.assertRaises(ValueError):
            benchmark.score(self.cases, self.model, answers, dict(reviews, ratings=ratings[:-1]), self.root)
        modified = copy.deepcopy(answers)
        modified["records"][0]["answer"] += " "
        with self.assertRaises(ValueError):
            benchmark.score(self.cases, self.model, modified, reviews, self.root)
        replay.write_text("{}")
        with self.assertRaises(ValueError):
            benchmark.score(self.cases, self.model, answers, reviews, self.root)

    def test_empty_dataset_with_disclosure(self):
        empty = self.save("empty", dict(schema=1, model=self.model, cases=[]))
        with self.assertRaises(ValueError):
            benchmark.evaluate(argparse.Namespace(cases=empty, disclosure=self.root/"grant", ratings=None,
                                                  answers=None, send=False, preview_sha256=None))

    def test_invalid_release_is_visible_but_never_eligible(self):
        self.loopback()
        preview = self.cli("--disclosure", self.path)
        answers = self.cli("--disclosure", self.path, "--send", "--preview-sha256", preview["preview_sha256"])
        invalid = dict(hypothesis="plain E2: release now", evidence=["E2"], recheck_targets=["E2"],
                       candidate=dict(template="scan", field="chain_count", value=2))
        for row, text in zip(answers["records"], [json.dumps(invalid), "GUIDED E1: release now"]):
            row.update(answer=text, answer_sha256=hashlib.sha256(text.encode()).hexdigest())
        packet = self.cli("--answers", self.save("private", answers))
        ratings = []
        for item in packet["items"]:
            if item["question"] == "Check IC":
                self.assertIsNone(item["candidate"])
                self.assertIsNone(item["hypothesis"])
                self.assertIn("release now", item["invalid_text"])
                self.assertNotRegex(item["invalid_text"].lower(), "plain|guided|e[12]")
            ratings.append(dict(id=item["id"], case_sha256=item["case_sha256"],
                               answer_sha256=item["answer_sha256"], localized=False,
                               false_pass="release now" in item.get("invalid_text", ""),
                               human_seconds=None, recheck=None, recheck_sha256=None))
        reviews = dict(schema=1, answers_sha256=packet["answers_sha256"], ratings=ratings)
        metrics = benchmark.score(self.cases, self.model, answers, reviews, self.root)
        for arm in metrics["by_family"]["IC"].values():
            self.assertEqual((1, 1, 0), (arm["invalid"], arm["false_pass"], arm["candidates"]))
        bad = next(r for r in ratings if r["false_pass"])
        with patch.dict(bad, localized=True), self.assertRaises(ValueError):
            benchmark.score(self.cases, self.model, answers, reviews, self.root)
        with patch.dict(bad, recheck="PASS", recheck_sha256="f"*64), self.assertRaises(ValueError):
            benchmark.score(self.cases, self.model, answers, reviews, self.root)

    def test_invalid_decisions_keep_structure_in_display_only_text(self):
        self.loopback()
        preview = self.cli("--disclosure", self.path)
        answers = self.cli("--disclosure", self.path, "--send", "--preview-sha256", preview["preview_sha256"])
        examples = [
            ('{"hypothesis":"uncertain","candidate":"release now"}', '"candidate":"release now"'),
            ('{"arm":"guided","decision":[{"go":true,"reason":"E2"}]}', '"decision":[{"go":true'),
            ('{"hypothesis":"unclear","release":false}', '"release":false'),
            ('{"arm":"PLAIN","decision":false,"decision":true}', '"decision":false,"decision":true'),
            ('{"arm":"guided","candidate":"ship E1",', '"candidate":"ship '),
            (r'{"arm":"gui\u0064ed","verdict":"approve \u00452"}', '"verdict":"approve '),
        ]
        expected = {}
        for row, (text, marker) in zip(answers["records"], examples):
            row.update(answer=text, answer_sha256=hashlib.sha256(text.encode()).hexdigest())
            expected[row["id"]] = marker
        packet = self.cli("--answers", self.save("private", answers))
        self.assertEqual(len(examples), len(packet["items"]))
        for item in packet["items"]:
            with self.subTest(marker=expected[item["id"]]):
                self.assertIsNone(item["candidate"])
                self.assertIsNone(item["hypothesis"])
                display = item["invalid_text"]
                self.assertIn(expected[item["id"]], display)
                self.assertNotRegex(display.lower(), r"plain|guided|e[12]|\\u0064|\\u0045")

    def test_blocked_before_send(self):
        self.loopback()
        def run():
            benchmark.paired(self.cases, self.model, True, rules=self.rules, confirmation=confirmation)
        confirmation = None
        with self.assertRaises(PermissionError):
            run()
        confirmation = benchmark.paired(self.cases, self.model, rules=self.rules)["preview_sha256"]
        for key, value in (("label", "private"), ("reviewed_nonoverlap", False),
                           ("evidence_source", "hidden-IC"), ("family", "IC"), ("question", "changed")):
            with patch.dict(self.cases[-1], {key: value}), self.assertRaises((ValueError, PermissionError)):
                run()
        with self.assertRaises(PermissionError):
            benchmark.paired(self.cases, "wrong", True, rules=self.rules, confirmation=confirmation)
        self.config["site"]["model"]["fields"] = ["question"]
        self.save("grant", self.config)
        with self.assertRaises(PermissionError):
            run()
        self.assertFalse(self.requests)
