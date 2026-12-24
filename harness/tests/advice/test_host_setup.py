"""Real child stdio processes, local temporary homes and no model calls."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from dft_agent.core import resources

SKILL = ".agents/skills/tessent-dft-assistant"
PROFILE = resources.HOME / "examples/tam.json"


def call(command, cwd, *args, rc=0):
    result = subprocess.run(
        [*command, *args],
        capture_output=True,
        timeout=35,
        cwd=cwd,
        env={"HOME": str(cwd), "PATH": os.defpath, "DFT_API_KEY": "NEVER-COPY-API-KEY", "LC_ALL": "C.UTF-8"},
    )
    if result.returncode != rc:
        raise AssertionError((result.returncode, result.stderr[:350], result.stdout[:350]))
    return json.loads(result.stdout if not rc else result.stderr)


def config(out):
    return json.loads((out / ".pi/mcp.json").read_bytes())["mcpServers"]["dft"]


def messages(server, base, *calls, rc=0):
    init = [
        {"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"method": "notifications/initialized"},
        {"id": 1, "method": "tools/list"},
    ]
    for i, (name, arguments) in enumerate(calls, 2):
        init.append({"id": i, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    msg = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in init)
    result = subprocess.run(
        [server["command"], *server["args"]],
        input=msg.encode(),
        capture_output=True,
        cwd=base,
        timeout=35,
        env={"PATH": os.defpath, "HOME": str(base), "LC_ALL": "C.UTF-8"},
    )
    if result.returncode != rc:
        raise AssertionError((result.returncode, result.stderr[:350], result.stdout[:350]))
    if not rc:
        out = list(map(json.loads, result.stdout.splitlines()))
        return [t["name"] for t in out[1]["result"]["tools"]], out[2:]
    return result


def read_value(response):
    assert not response["result"]["isError"], response
    return json.loads(response["result"]["content"][0]["text"])


def grant(name="tam", fields=None):
    allowed = (
        fields
        if fields is not None
        else [
            "dft_recommend.primary",
            "dft_recommend.action.first",
            "dft_recommend.action.command",
            "dft_recommend.evidence.ref",
            "dft_recommend.evidence.id",
            "dft_plan.stages.id",
            "dft_plan.root",
            "dft_plan.stages.script",
            "dft_lookup.hits.path",
            "dft_delivery.origin",
            "dft_debug.log_status",
            "run.anything",
        ]
    )
    channel = {"mcp": {"recipient": "stdio", "purpose": "query", "model": "", "fields": allowed}}
    return {
        "schema": 1,
        "version": 1,
        "project_id": name,
        "expires_at": int(time.time()) + 3600,
        "site": channel,
        "project": json.loads(json.dumps(channel)),
    }


class HostSetup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="hosts-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.out = self.base / 'DFT "工作区"'
        self.cmd = [sys.executable, "-B", resources.HOME / "agent.py"]
        self.rules = self.base / '授权 "mcp".json'
        self.rules.write_text(json.dumps(grant()))

    def setup_client(self, *args, rc=0):
        return call(self.cmd, self.base, "connect", "--out", self.out, *args, rc=rc)

    def test_flow_draft_exposes_only_approved_gap_codes_and_status(self):
        folder=self.base/"isolated"
        profile=folder/"dft.project.json"
        call(self.cmd,self.base,"flow","build","--top","tile","--input","rtl","--features","edt",
             "--rtl","PRIVATE_DESIGN.v","--faults","stuck","--out",folder,"--format","json")
        fields=["dft_plan.draft_only","dft_plan.stages.id","dft_plan.stages.flow.status",
                "dft_stage.order","dft_stage.stage.flow.script","dft_stage.stage.flow.directory",
                "dft_stage.stage.flow.tsdb_output","dft_stage.stage.flow.missing",
                "dft_stage.stage.flow.features","dft_stage.stage.flow.status",
                "dft_recommend.primary","dft_recommend.execution_authorized"]
        self.rules.write_text(json.dumps(grant("tile",fields)))
        self.setup_client("-p",profile,"--disclosure",self.rules)
        names,replies=messages(config(self.out),self.base,
            ("dft_plan",{}),("dft_stage",{"stage":"rtl.logic"}),
            ("dft_recommend",{"query":"搭建 DFT Flow"}))
        self.assertEqual(set(names),{"dft_capabilities","dft_plan","dft_stage","dft_recommend"})
        plan=read_value(replies[0])
        self.assertIs(plan["draft_only"],True)
        self.assertEqual(plan["stages"][0]["flow"],{"status":"blocked"})
        local=read_value(replies[1])
        self.assertEqual(local["order"],["rtl.drc","rtl.logic"])
        self.assertIn("edt.chains",local["stage"]["flow"]["missing"])
        self.assertEqual(local["stage"]["flow"]["features"],["edt"])
        self.assertEqual(set(local["stage"]["flow"]),{"status","missing","features"})
        self.assertEqual(read_value(replies[2]),{"primary":"builder","execution_authorized":False})
        for token in ("PRIVATE_DESIGN","tsdb/","scripts/","tessent.do",str(self.base)):
            self.assertNotIn(token,str(replies))

    def test_new_site_profile_can_investigate_a_log_without_opening_demo_evidence(self):
        profile = self.base / "dft.project.json"
        draft = call(self.cmd, self.base, "init", "--top", "chip", "--input", "rtl")
        self.assertIn("goals", draft["missing"])
        log = self.base / "private-run.log"
        log.write_text("// PRIVATE_LOG_MARKER\ntest_coverage 81.24% 85.99%\n")
        fields = [
            "dft_recommend.primary",
            "dft_recommend.evidence.id",
            "dft_recommend.evidence.detail",
            "dft_recommend.evidence.origin",
            "dft_recommend.evidence.ref",
            "dft_debug.log_status",
            "dft_plan.stages.id",
            "dft_recommend.execution_authorized",
            "dft_recommend.signoff_granted",
        ]
        self.rules.write_text(json.dumps(grant(name="chip", fields=fields)))
        result = self.setup_client("-p", profile, "--log", log, "--disclosure", self.rules)
        self.assertFalse(result["execution_authorized"] or result["signoff_granted"])
        names, responses = messages(
            config(self.out),
            self.base,
            ("dft_recommend", {"query": "ATPG 覆盖率"}),
            ("dft_debug", {}),
            ("dft_recommend", {"query": "实例 GHOST_1 覆盖率"}),
        )
        self.assertEqual(sorted(names), sorted(result["tools"]))
        value = read_value(responses[0])
        self.assertFalse(value["execution_authorized"] or value["signoff_granted"])
        self.assertEqual(value["primary"], "coverage")
        self.assertIn("81.24%", str(value["evidence"]))
        self.assertEqual(value["evidence"][0]["origin"], "unbound-log")
        self.assertNotIn("ref", value["evidence"][0])
        self.assertEqual(read_value(responses[1])["log_status"], "INCOMPLETE")
        self.assertFalse(read_value(responses[2]).get("evidence"))
        for item in ("PRIVATE_LOG_MARKER", "private-run.log", "filter_unit", str(self.base)):
            self.assertNotIn(item, str(responses))

    def test_declared_target_allows_details_for_listed_stages_only(self):
        project = self.base / "tam.json"
        data = json.loads(PROFILE.read_bytes())
        data["intent"]["target"] = "retarget.FIR_1"
        project.write_text(json.dumps(data))
        self.rules.write_text(
            json.dumps(grant(fields=["dft_plan.stages.id", "dft_stage.order", "dft_stage.stage.id"]))
        )
        self.setup_client("-p", project, "--root", self.base, "--disclosure", self.rules)
        _, replies = messages(
            config(self.out),
            self.base,
            ("dft_plan", {}),
            ("dft_stage", {"stage": "core.patterns"}),
            ("dft_stage", {"stage": "retarget.FIR_1"}),
            ("dft_stage", {"stage": "retarget.FIR_2"}),
        )
        stages = [s["id"] for s in read_value(replies[0])["stages"]]
        self.assertIn("core.patterns", stages)
        self.assertNotIn("retarget.FIR_2", stages)
        self.assertEqual(read_value(replies[1])["stage"]["id"], "core.patterns")
        self.assertEqual(read_value(replies[2])["order"], stages)
        self.assertTrue(replies[3]["result"]["isError"])

    def test_example_contains_only_the_fixed_fixture(self):
        resp = self.setup_client("--example")
        self.assertEqual(resp["source"], "example")
        self.assertFalse(resp["execution_authorized"] or resp["signoff_granted"])
        self.assertFalse((self.base / ".codex").exists() or (self.base / ".pi").exists())
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o700)
        self.assertIn("dft_recommend", (self.out / SKILL / "SKILL.md").read_text())
        self.assertTrue((self.out / SKILL / "references/stack.md").is_file())
        for name in ("DFT-HARNESS.md", "AGENTS.md", "CLAUDE.md"):
            self.assertTrue((self.out / name).is_file())
        panel = (self.out / "DFT-HARNESS.md").read_text()
        self.assertIn("dft_capabilities", panel)
        self.assertIn("MCP is read-only", panel)
        self.assertEqual(
            (self.out / SKILL / "LICENSE").read_bytes(), (resources.HOME.parent / "LICENSE").read_bytes()
        )
        self.assertIn("Pi", (self.out / "HOSTS.md").read_text())
        self.assertIn("Claude Code", (self.out / "HOSTS.md").read_text())
        self.assertNotIn(
            "NEVER-COPY-API-KEY", "".join(f.read_text() for f in self.out.rglob("*") if f.is_file())
        )
        pi = config(self.out)
        claude = json.loads((self.out / ".mcp.json").read_text())
        self.assertEqual(claude["mcpServers"]["dft"]["type"], "stdio")
        self.assertEqual(claude["mcpServers"]["dft"]["command"], pi["command"])
        self.assertEqual(claude["mcpServers"]["dft"]["args"], pi["args"])
        self.assertNotIn("exposure", claude["mcpServers"]["dft"])
        self.assertFalse(json.loads((self.out / ".pi/mcp.json").read_text())["autoEnableCodemode"])
        self.assertEqual(pi["exposure"], "direct")
        self.assertNotIn("--disclosure", pi["args"])
        models = json.loads((self.out / "models.example.json").read_text())
        self.assertEqual(models["providers"]["intranet"]["apiKey"], "$DFT_INTRANET_KEY")
        self.assertFalse((self.out / ".pi/models.json").exists())
        codex = (self.out / ".codex/config.toml").read_text()
        self.assertIn("[mcp_servers.dft]", codex)
        self.assertIn("args = " + json.dumps(pi["args"], ensure_ascii=False), codex)
        names, res = messages(
            pi,
            self.base,
            ("dft_recommend", {"query": "TAM 选错实例"}),
            ("dft_plan", {}),
            ("approve", {}),
            ("dft_plan", {"path": "override"}),
        )
        self.assertEqual(sorted(names), sorted(resp["tools"]))
        self.assertEqual(sorted(names), ["dft_capabilities", "dft_plan", "dft_recommend", "dft_stage"])
        advice = read_value(res[0])
        self.assertEqual(advice["primary"], "access")
        self.assertEqual(advice["origin"], "synthetic")
        self.assertIn("期望 2", advice["next_check"])
        self.assertEqual(advice["evidence"][0]["id"], "E1")
        self.assertTrue(read_value(res[1])["stages"])
        self.assertNotIn(str(self.base), str(res))
        self.assertTrue(all("error" in r for r in res[2:]))
        names, res = messages(pi, self.base, ("dft_capabilities", {}))
        self.assertIn("dft_capabilities", names)
        catalog = read_value(res[0])
        self.assertEqual(catalog["product"], "DFT Harness")
        self.assertTrue(catalog["safety"]["read_only"])
        self.assertFalse(catalog["safety"]["execution_authorized"])
        self.setup_client("--example", rc=1)
        self.assertEqual(pi, config(self.out))

    def test_host_panel_reports_generated_connection(self):
        self.setup_client("--example")
        panel = call(self.cmd, self.base, "host", "--path", self.out, "--json")
        self.assertTrue(panel["connected"])
        self.assertTrue(panel["hosts"]["codex"]["configured"])
        self.assertTrue(panel["hosts"]["claude_code"]["configured"])
        self.assertTrue(panel["hosts"]["pi"]["configured"])
        self.assertTrue(panel["skill"]["installed"])
        self.assertTrue(panel["mcp"]["configured"])
        self.assertTrue(panel["knowledge"]["ok"])
        self.assertGreaterEqual(panel["knowledge"]["reviewed_count"], 21)
        self.assertNotIn("body", panel["knowledge"])
        self.assertTrue(panel["safety"]["read_only"])
        self.assertFalse(panel["runtime_verified"])

    def test_generated_guidance_stays_within_the_current_tool_list(self):
        self.rules.write_text(json.dumps(grant(fields=["dft_plan.stages.id"])))
        self.setup_client("-p", PROFILE, "--disclosure", self.rules)
        for name in ("AGENTS.md", "CLAUDE.md", "DFT-HARNESS.md"):
            guidance = (self.out / name).read_text()
            self.assertIn("dft_capabilities", guidance)
            self.assertIn("dft_plan", guidance)
            self.assertNotIn("dft_recommend", guidance)
            self.assertNotIn("dft_debug", guidance)
            self.assertNotIn("dft_stage", guidance)
            self.assertNotIn("say that DFT Harness is connected", guidance)
        skill = (self.out / SKILL / "SKILL.md").read_text()
        self.assertIn("dft_project", skill)
        self.assertIn("dft_lookup", skill)
        self.assertIn("scope=knowledge", skill)

    def test_host_panel_handles_invalid_and_disabled_host_configs(self):
        self.setup_client("--example")
        claude = self.out / ".mcp.json"
        claude.write_text("[]", encoding="utf-8")
        panel = call(self.cmd, self.base, "host", "--path", self.out, "--json")
        self.assertFalse(panel["hosts"]["claude_code"]["configured"])
        self.assertTrue(panel["connected"])

        claude.write_text(
            json.dumps({"mcpServers": {"dft": {"command": "dft", "args": [], "enabled": False}}}),
            encoding="utf-8",
        )
        panel = call(self.cmd, self.base, "host", "--path", self.out, "--json")
        self.assertTrue(panel["hosts"]["claude_code"]["configured"])
        self.assertFalse(panel["hosts"]["claude_code"]["enabled"])

        codex = self.out / ".codex/config.toml"
        codex.write_text("# [mcp_servers.dft]\ncommand = 'elsewhere'\n", encoding="utf-8")
        panel = call(self.cmd, self.base, "host", "--path", self.out, "--json")
        self.assertFalse(panel["hosts"]["codex"]["configured"])

        codex.write_bytes(b"\xff\xfe")
        panel = call(self.cmd, self.base, "host", "--path", self.out, "--json")
        self.assertFalse(panel["hosts"]["codex"]["configured"])

    def test_site_context_intersection_and_revocation(self):
        args = ["-p", PROFILE, "--disclosure", self.rules]
        r = self.setup_client(*args)
        self.assertEqual(r["source"], "project")
        self.assertEqual(sorted(r["tools"]), ["dft_capabilities", "dft_plan", "dft_recommend"])
        server = config(self.out)
        self.assertTrue(Path(server["command"]).is_absolute())
        self.assertIn("--strict-tools", server["args"])
        self.assertNotIn("dft_lookup", (self.out / ".codex/config.toml").read_text())
        names, res = messages(
            server, self.base, ("dft_recommend", {"query": "TAM 错误"}), ("dft_plan", {}), ("dft_debug", {})
        )
        self.assertEqual(sorted(names), sorted(r["tools"]))
        obj = read_value(res[0])
        self.assertEqual(set(obj), {"primary", "evidence", "action"})
        self.assertEqual(set(obj["action"]), {"first"})
        self.assertEqual(set(obj["evidence"][0]), {"id"})
        self.assertEqual(set(read_value(res[1])), {"stages"})
        self.assertIn("error", res[2])
        self.assertFalse(
            any(f.read_bytes() == self.rules.read_bytes() for f in self.out.rglob("*") if f.is_file())
        )
        self.rules.write_text(json.dumps(dict(grant(), expires_at=0)))
        self.assertNotIn(str(self.rules).encode(), messages(server, self.base, rc=1).stderr)

    def test_same_project_name_cannot_switch_profile_or_delivery(self):
        profile = self.base / "project.json"
        profile.write_bytes(PROFILE.read_bytes())
        intake = self.base / "intake"
        call(self.cmd, self.base, "owner", "init", "--out", intake, "-p", profile)
        bundle = intake / "bundle.json"
        self.setup_client("-p", profile, "--disclosure", self.rules, "--delivery", bundle)
        server = config(self.out)
        _, results = messages(server, self.base, ("dft_delivery", {}))
        self.assertEqual(read_value(results[0])["origin"], "exercise")
        # Even an equivalent replacement needs a fresh, explicitly bound connection.
        for source in (bundle, profile):
            with self.subTest(source=source.name):
                original = source.read_bytes()
                source.write_bytes(original + b" ")
                try:
                    failure = messages(server, self.base, ("dft_delivery", {}), rc=1)
                    self.assertNotIn(str(source).encode(), failure.stderr)
                finally:
                    source.write_bytes(original)

    def test_manual_delivery_requires_project_scope_across_query_and_mcp(self):
        from dft_agent.inspection.scene import project_scene

        from tests.owner.test_delivery import digest, record, sample

        self.rules.write_text(
            json.dumps(grant(fields=["dft_delivery.core.state", "dft_delivery.items.state"]))
        )
        scope = project_scene(str(PROFILE))["project_scope_sha256"]
        bundle = self.base / "review.json"
        bound = ["-p", PROFILE, "--delivery", bundle, "--disclosure", self.rules]
        server = dict(command=self.cmd[0], args=[*self.cmd[1:], "mcp", *bound])
        for pin in (None, digest("wrong"), scope):
            with self.subTest(scope=pin):
                b = sample()
                b["baseline"]["project_id"] = "tam"
                if pin:
                    b["baseline"]["project_scope_sha256"] = pin
                b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
                record(b)
                bundle.write_text(json.dumps(b))
                _, responses = messages(server, self.base, ("dft_delivery", {}))
                failed = pin is not None and pin != scope
                result = call(self.cmd, self.base, "query", "dft_delivery", *bound, rc=int(failed))
                if failed:
                    self.assertTrue(responses[0].get("error") or responses[0]["result"]["isError"])
                else:
                    self.assertEqual(result, read_value(responses[0]))
                    self.assertEqual(result["core"]["state"], "REVIEW" if pin else "UNCONFIRMED")
                    if not pin:
                        self.assertNotIn("PASS", str(result))

    def test_manual_delivery_with_foreign_run_never_presents_success(self):
        from dft_agent.inspection.scene import project_scene

        from tests.owner.test_delivery import digest, record, sample

        self.rules.write_text(json.dumps(grant(fields=["dft_delivery.core.state"])))
        bundle = self.base / "review.json"
        b = sample()
        b["baseline"].update(
            project_id="tam", project_scope_sha256=project_scene(str(PROFILE))["project_scope_sha256"]
        )
        b["confirmation"]["baseline_sha256"] = digest(b["baseline"])
        record(b)
        bundle.write_text(json.dumps(b))
        call(
            self.cmd,
            self.base,
            "query",
            "dft_delivery",
            "-p",
            PROFILE,
            "--delivery",
            bundle,
            "--disclosure",
            self.rules,
            "--run-dir",
            self.base / "unrelated",
            rc=1,
        )

    def test_refuse_foreign_and_expired_policy_before_output(self):
        args = ["-p", PROFILE, "--disclosure", self.rules]
        altered = grant()
        altered["project"]["mcp"]["fields"] = ["dft_debug.errors"]
        for rule in [
            grant("other"),
            dict(grant(), expires_at=1),
            grant(fields=["run.any"]),
            altered,
            grant(fields=["dft_delivery.origin"]),
            grant(fields=["dft_plan.root"]),
        ]:
            self.rules.write_text(json.dumps(rule))
            self.setup_client(*args, rc=1)
            self.assertFalse(self.out.exists())
        self.rules.write_text(json.dumps(grant()))
        for bad in [
            [],
            ["-p", PROFILE],
            ["--example", "--log", self.rules],
            ["--example", *args],
            [*args, "--run-dir", self.base],
            [*args, "--log", self.base / "unreadable"],
        ]:
            self.setup_client(*bad, rc=1)
            self.assertFalse(self.out.exists())

    def test_archive_entry_and_only_approved_tools(self):
        pyz = self.base / 'local "agent".pyz'
        subprocess.run(
            [sys.executable, "-B", resources.HOME / "build.py", "--out", pyz], capture_output=True, check=True
        )
        self.cmd = [sys.executable, "-I", "-B", pyz]
        obj = grant(fields=["dft_recommend.primary", "dft_recommend.action.first"])
        obj["site"]["mcp"]["fields"] = ["dft_recommend.primary"]
        self.rules.write_text(json.dumps(obj))
        self.setup_client("-p", PROFILE, "--disclosure", self.rules)
        server = config(self.out)
        self.assertEqual(server["args"][:3], ["-I", "-B", str(pyz)])
        names, rs = messages(server, self.out, ("dft_recommend", {"query": "C27"}))
        self.assertEqual(names, ["dft_capabilities", "dft_recommend"])
        self.assertEqual(read_value(rs[0]), {"primary": "c27"})

    def test_bound_debug_excludes_lines_and_raw_diagnostics(self):
        log = self.base / "site.log"
        log.write_text("Error: secret-signals-not-for-model\n")
        self.rules.write_text(
            json.dumps(
                grant(
                    fields=["dft_debug.log_status", "dft_debug.errors", "dft_debug.path", "dft_debug.fatal"]
                )
            )
        )
        r = self.setup_client("-p", PROFILE, "--disclosure", self.rules, "--log", log)
        self.assertEqual(r["tools"], ["dft_capabilities", "dft_debug"])
        _, rs = messages(config(self.out), self.out, ("dft_debug", {}))
        value = read_value(rs[0])
        self.assertEqual(set(value), {"log_status"})
        self.assertNotIn("secret-signals", str(value))

    def test_policy_replacement_revokes_an_existing_client(self):
        import io

        from dft_agent.advice import disclosure as policy
        from dft_agent.mcp.hosts import scoped_rules
        from dft_agent.mcp.stdio import serve
        from dft_agent.project.profiles import profile

        base, data = profile(str(PROFILE))
        before = policy.grant(policy.bind(self.rules, "tam"), "mcp")[0]["policy_sha256"]
        rules = scoped_rules(self.rules, "tam", before)

        def requests():
            yield '{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
            yield '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            yield '{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
            yield '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"dft_plan","arguments":{}}}\n'
            self.rules.write_text(json.dumps(dict(grant(), version=2)))
            yield '{"jsonrpc":"2.0","id":4,"method":"tools/list"}\n'
            yield '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"dft_plan","arguments":{}}}\n'

        out = io.StringIO()
        serve(base, data, rules=rules, strict=True, stdin=requests(), stdout=out)
        rows = [json.loads(line)["result"] for line in out.getvalue().splitlines()]
        self.assertEqual(len(rows[1]["tools"]), 3)
        self.assertFalse(rows[2]["isError"])
        self.assertEqual(rows[3]["tools"], [])
        self.assertTrue(rows[4]["isError"])

    def test_guarded_engineering_receipt(self):
        wd = self.base / "intake"
        call(self.cmd, self.base, "owner", "init", "--out", wd, "-p", PROFILE)
        rule = json.loads((wd / "disclosure.json").read_text())
        self.assertEqual(rule["expires_at"], 0)
        rule["expires_at"] = int(time.time()) + 3600
        self.rules.write_text(json.dumps(rule))
        self.setup_client("-p", PROFILE, "--disclosure", self.rules, "--delivery", wd / "bundle.json")
        names, rs = messages(
            config(self.out), self.base, ("dft_delivery", {}), ("dft_recommend", {"query": "交接"})
        )
        self.assertIn("dft_delivery", names)
        result = read_value(rs[0])
        self.assertEqual(result["origin"], "exercise")
        self.assertFalse(result["site_verified"])
        self.assertEqual(result["core"]["state"], "UNCONFIRMED")
        self.assertEqual(read_value(rs[1])["primary"], "handoff")
        self.assertNotIn("owner", str(result))
