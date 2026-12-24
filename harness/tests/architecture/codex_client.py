"""Optional acceptance test against the installed Codex CLI, with no model turn."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from tests.advice.test_host_setup import PROFILE, grant, read_value


@contextmanager
def client(executable, cwd, env):
    """Use a read-only ephemeral thread to exercise real discovery and tool calls."""
    def timeout(*_):
        raise TimeoutError("Codex app-server did not respond")

    with subprocess.Popen([executable, "app-server", "--stdio"], cwd=cwd, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        counter = 0

        def request(method, params, notify=False):
            nonlocal counter
            counter += 1
            payload = dict(jsonrpc="2.0", method=method, params=params)
            if not notify:
                payload["id"] = counter
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            if notify:
                return
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == counter and "method" not in response:
                    if "error" in response:
                        raise RuntimeError("Codex rejected " + method)
                    return response["result"]
            raise RuntimeError("Codex exited during " + method)

        previous = signal.signal(signal.SIGALRM, timeout)
        signal.alarm(60)
        try:
            request("initialize", dict(clientInfo=dict(name="dft_test", title="DFT test", version="1"),
                                       capabilities=dict(experimentalApi=True)))
            request("initialized", {}, notify=True)
            yield request
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


class CodexClient(unittest.TestCase):
    def setUp(self):
        self.codex = shutil.which("codex")
        self.assertIsNotNone(self.codex, "Install Codex CLI before running make test-codex")
        folder = tempfile.TemporaryDirectory(prefix="codex-dft-")
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.home, self.first, self.second = base / "home", base / "工程 A", base / "B"
        store = self.home / ".codex"
        store.mkdir(parents=True)
        self.env = dict(HOME=str(self.home), CODEX_HOME=str(store), PATH=os.environ["PATH"],
                        TERM="xterm", LC_ALL="C.UTF-8", HTTPS_PROXY="http://127.0.0.1:1",
                        HTTP_PROXY="http://127.0.0.1:1")
        # Only these fresh fixtures are trusted, in an isolated test home.
        # Prevent eager connection to a real model backend during thread/start.
        settings = """check_for_update_on_startup = false
model_provider = "offline"
[model_providers.offline]
name = "Offline fixture"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
supports_websockets = false
[analytics]
enabled = false
"""
        for path in (self.first, self.second):
            path.mkdir()
            settings += '[projects.' + json.dumps(str(path), ensure_ascii=False) + ']\ntrust_level = "trusted"\n'
        (store / "config.toml").write_text(settings, encoding="utf-8")

    def setup_codex(self, *options):
        agent = Path(__file__).resolve().parents[2] / "agent.py"
        command = [sys.executable, "-EsB", agent, "setup", "codex", *options]
        subprocess.run(command, env=self.env, cwd=self.first, stdout=subprocess.PIPE, check=True, timeout=30)

    def check_session(self, root, project=False, flow=False):
        with client(self.codex, root, self.env) as request:
            data = request("skills/list", dict(cwds=[str(root)], forceReload=True))["data"]
            skills = [s for row in data for s in row["skills"] if s["name"] == "tessent-dft-assistant"]
            self.assertEqual([s["enabled"] for s in skills], [True])
            thread = request("thread/start", dict(cwd=str(root), ephemeral=True,
                                                  sandbox="workspace-write" if flow else "read-only"))
            thread_id = thread["thread"]["id"]

            def call(server, tool, **arguments):
                response = request("mcpServer/tool/call", dict(threadId=thread_id, server=server,
                                                               tool=tool, arguments=arguments))
                return read_value({"result": response})

            self.assertEqual(call("dft", "dft_capabilities")["scope"], "knowledge")
            self.assertEqual(call("dft", "dft_lookup", query="C4")["hits"][0]["id"], "debug.drc.playbook")
            if project:
                plan = call("dft_project", "dft_plan")
                self.assertEqual(set(plan), {"stages"})
                self.assertTrue(plan["stages"])
                self.assertTrue(all(set(stage) == {"id"} for stage in plan["stages"]))
            if flow:
                facts = call("dft_flow", "dft_flow_discover")["facts"]
                self.assertEqual((facts["top"], facts["clocks"]), ("chip", {"clk": 10}))
                plan = call("dft_flow", "dft_flow_plan", level="chip", version="rev3", release="2026.1",
                            manufacture="wafer", goal="flat scan", stage="rtl.drc")
                self.assertTrue(plan["can_build"])
                self.assertIn("debug.drc.playbook", plan["guidance"]["stages"]["rtl.drc"])
                draft = call("dft_flow", "dft_flow_build", proposal_sha256=plan["proposal_sha256"])
                self.assertEqual(draft["state"], "DRAFT")
                job = call("dft_flow", "dft_flow_prepare", manifest_sha256=draft["manifest_sha256"])
                self.assertEqual(job["state"], "PREPARED")
                self.assertFalse(job["execution_authorized"])
                self.assertEqual((root / ".job/rtl.drc.do").read_text(), plan["preview"])

    def test_auto_check_is_registered_only_in_this_project_and_requires_review(self):
        self.setup_codex("--project", "--flow", "--auto-check")
        with client(self.codex, self.first, self.env) as request:
            def events(root):
                rows = request("hooks/list", dict(cwds=[str(root)]))["data"]
                self.assertFalse(rows[0]["errors"])
                return [h for h in rows[0]["hooks"] if h["source"] == "project"]

            hook, = events(self.first)
            self.assertEqual(hook["eventName"], "userPromptSubmit")
            self.assertEqual(hook["trustStatus"], "untrusted")
            self.assertFalse(events(self.second))
        self.setup_codex("--project", "--remove")

    def test_optional_calculator_and_required_review_in_real_client(self):
        from tests.flow.test_prepare import design

        design(self.first / "src")
        (self.first / "src/selected.f").write_text("src/chip.sv\n")
        self.setup_codex("--project", "--flow", "--flow-window-checks", "--flow-require-review",
                         "scan_en=SIG-03", "--flow-out", ".review", "--flow-job", ".job")
        with client(self.codex, self.first, self.env) as request:
            thread = request("thread/start", dict(cwd=str(self.first), ephemeral=True, sandbox="workspace-write"))
            def call(tool, **arguments):
                reply = request("mcpServer/tool/call", dict(threadId=thread["thread"]["id"],
                                                             server="dft_flow", tool=tool, arguments=arguments))
                return read_value({"result": reply})

            record = dict(kind="x", unit="ns", complete=True,
                          rows=[[0.212,"AND",0,1], [0.216,"OR","?",1], [0.243,"OR",1,1]])
            result = call("dft_flow_window", record=json.dumps(record))
            self.assertEqual((result["state"], result["at_ps"]), ("unknown", 216))
            plan = call("dft_flow_plan", level="chip", version="rev3", release="2026.1",
                        manufacture="wafer", goal="flat scan", stage="rtl.drc")
            self.assertEqual(plan["decision_fields"]["review_policy"]["missing"], ["scan_en=SIG-03"])
            draft = call("dft_flow_build", proposal_sha256=plan["proposal_sha256"])
            job = call("dft_flow_prepare", manifest_sha256=draft["manifest_sha256"])
            self.assertEqual(job["state"], "BLOCKED")
            self.assertFalse((self.first / ".job").exists())
        self.setup_codex("--project", "--remove")

    def test_project_flow_tools(self):
        from tests.flow.test_prepare import design

        design(self.first / "src")
        (self.first / "src/selected.f").write_text("src/chip.sv\n")
        self.setup_codex("--project", "--flow", "--flow-out", ".review", "--flow-job", ".job")
        self.check_session(self.first, flow=True)
        self.setup_codex("--project", "--remove")

    def test_global_and_explicit_project_session(self):
        self.setup_codex("--global")
        self.check_session(self.first)
        self.check_session(self.second)
        profile, policy = self.first / "dft.project.json", self.home / "approved.json"
        profile.write_bytes(PROFILE.read_bytes())
        policy.write_text(json.dumps(grant(fields=["dft_plan.stages.id"])))
        self.setup_codex("--project", "-p", profile, "--disclosure", policy)
        self.check_session(self.first, project=True)
        self.setup_codex("--project", "--remove")
        # The client can reformat the global server tables while adding a peer.
        subprocess.run([self.codex, "mcp", "add", "other", "--", "/bin/true"], cwd=self.second,
                       env=self.env, capture_output=True, check=True, timeout=20)
        self.setup_codex("--global", "--remove")
        remaining = subprocess.check_output([self.codex, "mcp", "get", "other", "--json"], cwd=self.second,
                                            env=self.env, stderr=subprocess.PIPE, timeout=20)
        self.assertEqual(json.loads(remaining)["transport"]["command"], "/bin/true")
