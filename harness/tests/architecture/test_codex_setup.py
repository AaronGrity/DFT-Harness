"""Exercise the real CLI and its generated stdio commands in isolated homes."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dft_agent.cli import codex_config

from tests.advice.test_host_setup import PROFILE, SKILL, grant, messages, read_value

HARNESS = Path(__file__).resolve().parents[2]


def server(path, name="dft"):
    """Read the scalar and array values emitted in the dedicated server table."""
    section = path.read_text(encoding="utf-8").split(f"[mcp_servers.{name}]\n", 1)[1]
    settings = {}
    for line in section.splitlines():
        if line.startswith("["):
            break
        key, _, value = line.partition(" = ")
        if key in {"command", "args", "enabled_tools"}:
            settings[key] = json.loads(value)
    return settings


class CodexSetup(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name) / "private home"
        self.root = Path(area.name) / '工程 "one"'
        self.home.mkdir()
        self.root.mkdir()
        self.config = self.root / ".codex/config.toml"
        self.skill = self.root / SKILL
        self.env = dict(HOME=str(self.home), PATH=os.defpath, LC_ALL="C.UTF-8",
                        DFT_API_KEY="do-not-store-this-secret")
        self.cmd = [sys.executable, "-EsB", HARNESS / "agent.py"]

    def cli(self, *args, cwd=None, rc=0):
        result = subprocess.run([*self.cmd, *args], cwd=cwd or self.root, env=self.env,
                                capture_output=True, timeout=25)
        self.assertEqual(result.returncode, rc, (result.stdout, result.stderr))
        self.assertNotIn(b"do-not-store-this-secret", result.stdout + result.stderr)
        return json.loads(result.stderr if rc else result.stdout)

    def setup(self, *args, **kwargs):
        return self.cli("setup", "codex", *args, **kwargs)

    def test_global_works_across_projects_without_local_files_or_design_inputs(self):
        other = self.home / "other"
        other.mkdir()
        (other / "dft.project.json").write_bytes(b"unreadable as a profile")
        result = self.setup("--global")
        self.assertEqual(result["scope"], "global")
        self.assertFalse(result["project_bound"])
        self.assertFalse(result["runtime_verified"])
        self.assertEqual(list(self.root.iterdir()), [])
        config = self.home / ".codex/config.toml"
        self.assertNotIn(str(self.root), config.read_text())
        self.assertTrue((self.home / SKILL / "SKILL.md").is_file())
        self.assertTrue((self.home / SKILL / "references/owner.md").is_file())
        entry = server(config)
        for folder in (self.root, other):
            names, replies = messages(entry, folder, ("dft_lookup", {"query": "debug.drc.playbook"}))
            self.assertEqual(sorted(names), ["dft_capabilities", "dft_lookup"])
            self.assertEqual(sorted(names), sorted(entry["enabled_tools"]))
            self.assertEqual(read_value(replies[0])["hits"][0]["id"], "debug.drc.playbook")
        self.assertFalse(self.setup("--global", cwd=other)["changed"])
        self.setup("--global", "--remove", cwd=other)
        self.assertFalse(config.exists() or (self.home / SKILL).exists())

    def test_project_round_trip_preserves_user_config_and_later_edits(self):
        original = b'# untouched\r\nmodel = "site"\r\n[mcp_servers.other]\r\ncommand = "other"'
        self.config.parent.mkdir()
        self.config.write_bytes(original)
        guidance = self.root / "AGENTS.md"
        guidance.write_bytes(b"site instructions")
        self.assertTrue(self.setup("--project", "--dry-run")["dry_run"])
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(self.skill.exists())
        report = self.setup("--project")
        self.assertTrue(report["changed"])
        created = self.config.read_bytes()
        self.assertTrue(created.startswith(original))
        self.assertNotIn(b"do-not-store-this-secret", created)
        self.assertNotIn(b"trust_level", created)
        self.assertEqual(self.config.stat().st_mode & 0o077, 0)
        self.assertEqual(guidance.read_bytes(), b"site instructions")
        self.assertFalse((self.root / ".mcp.json").exists())
        self.assertFalse((self.root / ".dft-agent").exists())
        self.assertFalse(list(self.home.iterdir()))
        self.assertFalse(self.setup("--project")["changed"])
        self.assertEqual(self.config.read_bytes(), created)
        tail = b'\n[features]\nfoo = true\n'
        self.config.write_bytes(created + tail)
        self.assertTrue(self.setup("--project", "--remove")["changed"])
        self.assertEqual(self.config.read_bytes(), original + tail)
        self.assertFalse(self.skill.exists())
        self.assertFalse(self.setup("--project", "--remove")["changed"])

    def test_custom_codex_home_keeps_the_user_skill_in_agents(self):
        config_home = self.home / "separate codex"
        self.env["CODEX_HOME"] = str(config_home)
        self.setup("--global", "--dry-run")
        self.assertFalse(list(self.home.iterdir()))
        self.setup("--global")
        self.assertTrue((config_home / "config.toml").is_file())
        self.assertFalse((self.home / ".codex").exists())
        self.assertTrue((self.home / SKILL / "SKILL.md").is_file())
        panel = self.cli("host", "--json")
        self.assertTrue(panel["connected"])
        self.assertEqual(panel["hosts"]["codex"]["scope"], "global")
        self.assertEqual(panel["skill"]["scope"], "global")
        self.assertEqual(panel["mcp"]["tools"], ["dft_capabilities", "dft_lookup"])
        self.assertFalse(panel["runtime_verified"])
        self.assertEqual([item["entry"] for item in panel["capabilities"]], ["dft_lookup"])

    def test_other_multiline_mcp_arrays_remain_intact(self):
        self.config.parent.mkdir()
        original = (b'[mcp_servers.other]\ncommand = "other"\n'
                    b'args = [\n    "arg#1", # comment\n    "arg[2]",\n]\n')
        self.config.write_bytes(original)
        self.setup("--project")
        self.setup("--project", "--remove")
        self.assertEqual(self.config.read_bytes(), original)

    def test_project_knowledge_takes_precedence_over_manual_global_example(self):
        global_config = self.home / ".codex/config.toml"
        global_config.parent.mkdir()
        original = b'[mcp_servers.dft]\ncommand = "python"\nargs = ["-B", "/private/agent.py", "mcp-example"]\n'
        global_config.write_bytes(original)
        self.setup("--global", rc=1)
        before = self.cli("host", "--json")
        self.assertEqual(before["hosts"]["codex"]["mode"], "example")
        self.assertNotIn("/private/agent.py", str(before))
        self.setup("--project")
        after = self.cli("host", "--json")
        self.assertEqual(after["hosts"]["codex"]["scope"], "project")
        self.assertEqual(after["hosts"]["codex"]["mode"], "knowledge")
        self.assertEqual(after["hosts"]["codex"]["other_global_mode"], "example")
        self.assertIn("全局同名", subprocess.check_output([*self.cmd, "host"], cwd=self.root, env=self.env).decode())
        self.assertFalse(after["runtime_verified"])
        self.assertNotIn("dft_recommend", after["mcp"]["tools"])
        self.setup("--project", "--remove")
        self.assertEqual(self.cli("host", "--json")["hosts"], before["hosts"])
        self.assertEqual(global_config.read_bytes(), original)

    def test_project_reuses_identical_personal_skill_and_can_restore_it(self):
        self.setup("--global")
        global_skill = self.home / SKILL
        global_config = (self.home / ".codex/config.toml").read_bytes()
        result = self.setup("--project")
        self.assertEqual(result["skill"], str(global_skill))
        self.assertFalse((self.skill / "SKILL.md").exists())
        self.assertFalse(self.setup("--project")["changed"])
        self.assertEqual(self.cli("host", "--json")["skill"]["scope"], "global")
        self.setup("--project", "--remove")
        self.assertTrue((global_skill / "SKILL.md").is_file())
        self.assertEqual((self.home / ".codex/config.toml").read_bytes(), global_config)
        self.setup("--project")
        self.setup("--global", "--remove")
        self.assertTrue(self.setup("--project")["changed"])
        self.assertTrue((self.skill / "SKILL.md").is_file())
        self.assertEqual(self.cli("host", "--json")["skill"]["scope"], "project")
        self.setup("--global")
        self.assertTrue(self.setup("--project")["changed"])
        self.assertFalse((self.skill / "SKILL.md").exists())

    def test_codex_adding_another_server_keeps_global_install_removable(self):
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        before = b'model = "simple"\n'
        config.write_bytes(before)
        self.setup("--global")
        # Codex rewrites the server tables when another MCP is registered.
        entry = server(config)
        canonical = (
            '[mcp_servers.dft]\ncommand = ' + json.dumps(entry["command"], ensure_ascii=False)
            + '\nargs = ' + json.dumps(entry["args"], ensure_ascii=False)
            + '\nstartup_timeout_sec = 120.0\ntool_timeout_sec = 120.0\n'
            + 'enabled_tools = ["dft_capabilities", "dft_lookup"]\n'
        ).encode()
        other = b'\n[mcp_servers.other]\ncommand = "/bin/true"\n'
        rewritten = before + b"\n" + canonical + other + b"# <<< DFT Harness\n"
        modified = rewritten.replace(b"mcp-knowledge", b"mcp-example")
        config.write_bytes(modified)
        self.setup("--global", "--remove", rc=1)
        self.assertEqual(config.read_bytes(), modified)
        config.write_bytes(rewritten)
        self.setup("--global", "--remove")
        self.assertEqual(config.read_bytes(), before + other)
        self.assertFalse((self.home / SKILL).exists())
        # Newer clients keep the top marker but move the closing marker.
        config.write_bytes(before)
        self.setup("--global")
        with_marker = config.read_bytes().replace(b"# <<< DFT Harness", other + b"# <<< DFT Harness")
        config.write_bytes(with_marker)
        self.setup("--global", "--remove")
        self.assertEqual(config.read_bytes(), before + other)

    def test_unknown_startup_is_visible_without_launching_the_command(self):
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        config.write_text('[mcp_servers.dft]\ncommand = "sensitive-script"\nargs = ["custom"] # "mcp"\n')
        panel = self.cli("host", "--json")
        self.assertEqual(panel["hosts"]["codex"]["mode"], "unknown")
        text = subprocess.check_output([*self.cmd, "host"], cwd=self.root, env=self.env).decode()
        self.assertIn("自定义启动", text)
        self.assertNotIn("sensitive-script", text)
        self.assertNotIn("setup codex --global", text)

    def test_home_cannot_be_used_as_project_configuration(self):
        self.setup("--project", cwd=self.home, rc=1)
        self.env["CODEX_HOME"] = str(self.root / ".codex")
        self.setup("--project", rc=1)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_failed_config_publish_restores_previous_skill(self):
        files = {"SKILL.md": b"original"}
        table = '[mcp_servers.dft]\ncommand = "a"\n'
        def write(files):
            codex_config.update(self.config, self.skill, "project", table, files, False)
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                write(files)
        self.assertFalse(self.skill.exists() or self.config.exists())
        write(files)
        before = self.config.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                write({"SKILL.md": b"replacement"})
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), b"original")
        self.assertEqual(self.config.read_bytes(), before)
        (self.skill / "my-notes").write_bytes(b"preserve")
        self.setup("--project", "--remove", rc=1)
        self.assertEqual((self.skill / "my-notes").read_bytes(), b"preserve")

    def test_project_evidence_is_separate_and_remains_pinned(self):
        profile = self.root / "dft.project.json"
        profile.write_bytes(PROFILE.read_bytes())
        policy = self.home / "approved.json"
        policy.write_text(json.dumps(grant(fields=["dft_plan.stages.id", "dft_plan.root"])))
        self.setup("--project")
        args = ["--project", "-p", profile, "--disclosure", policy]
        result = self.setup(*args)
        self.assertTrue(result["project_bound"])
        self.assertFalse(self.setup(*args)["changed"])
        knowledge = server(self.config)
        bound = server(self.config, "dft_project")
        self.assertNotIn(str(policy), knowledge["args"])
        self.assertIn("--strict-tools", bound["args"])
        self.assertNotIn("expires_at", self.config.read_text())
        panel = self.cli("host", "--json")
        self.assertEqual(panel["hosts"]["codex"]["mode"], "project")
        self.assertEqual(panel["hosts"]["codex"]["servers"], result["servers"])
        text = subprocess.check_output([*self.cmd, "host"], cwd=self.root, env=self.env).decode()
        self.assertIn("dft_project", text)
        self.assertIn("dft_plan", text)
        self.assertNotIn(str(policy), text)
        self.assertEqual(panel["mcp"]["tools"], ["dft_capabilities", "dft_lookup", "dft_plan"])
        self.assertNotIn(str(policy), str(panel))
        names, replies = messages(bound, self.root, ("dft_plan", {}), ("dft_lookup", {"query": "DRC"}),
                                  ("dft_capabilities", {}))
        self.assertEqual(sorted(names), ["dft_capabilities", "dft_plan"])
        self.assertEqual(sorted(bound["enabled_tools"]), sorted(names))
        value = read_value(replies[0])
        self.assertEqual(set(value), {"stages"})
        self.assertTrue(value["stages"])
        self.assertIn("error", replies[1])
        self.assertEqual(sorted(read_value(replies[2])["tools"]), sorted(names))
        self.assertNotIn("dft_debug", str(read_value(replies[2])["capabilities"]))
        policy.write_text(json.dumps(dict(grant(), expires_at=0)))
        messages(bound, self.root, rc=1)
        before = self.config.read_bytes()
        self.setup(*args, rc=1)
        self.assertEqual(before, self.config.read_bytes())
        self.assertFalse(self.setup("--project")["project_bound"])
        self.assertNotIn("dft_project", self.config.read_text())
        self.assertEqual(knowledge, server(self.config))

    def test_disabled_or_other_manual_service_is_not_advertised_as_project_evidence(self):
        self.setup("--project")
        base = self.config.read_text()
        for extra, expected in (('enabled = false\nargs = ["mcp"]', "knowledge"),
                                ('args = ["site-launcher"]', "unknown")):
            self.config.write_text(base + '\n[mcp_servers.dft_project]\ncommand = "fixture"\n' + extra + '\n')
            panel = self.cli("host", "--json")["hosts"]["codex"]
            self.assertEqual(panel["mode"], expected)
            self.assertFalse(panel["other_global_mode"])

    def test_host_does_not_interpret_a_named_mcp_argument_as_a_binding(self):
        self.config.parent.mkdir()
        self.config.write_text('[mcp_servers.dft]\ncommand = "fixture"\nargs = ["site", "--name", "mcp"]\n')
        self.assertEqual(self.cli("host", "--json")["hosts"]["codex"]["mode"], "unknown")

    def test_invalid_scope_and_partial_bindings_do_not_write(self):
        for args in ([], ["--project", "--global"], ["--project", "--example"]):
            self.setup(*args, rc=2)
        for args in (["--global", "-p", PROFILE, "--disclosure", "file"],
                     ["--project", "-p", PROFILE], ["--project", "--log", "a.log"],
                     ["--global", "--root", self.root], ["--project", "--remove", "-p", PROFILE]):
            self.setup(*args, rc=1)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_user_owned_servers_and_skill_are_never_adopted(self):
        self.config.parent.mkdir()
        for original in (
            b'[mcp_servers] # existing table\ndft = {command = "custom"}\n',
            b'[mcp_servers.dft_project]\ncommand="custom"\n',
            b'[unfinished\n',
            b'not a valid setting\n',
            b'model =\n',
            b'model = "unfinished\n',
            b'[mcp_servers.dft]\ncommand="do-not-store-this-secret"\n',
            b'[ "mcp_servers" . \'dft\' ]\ncommand = "custom"\n',
            b'mcp_servers.dft.command="custom"\n',
            b'mcp_servers = { dft = { command = "custom" } }\n',
            b'["mcp_servers"."df\\u0074"]\ncommand = "custom"\n',
            b'\xff\xfe',
        ):
            self.config.write_bytes(original)
            self.setup("--project", rc=1)
            self.assertEqual(self.config.read_bytes(), original)
            self.assertFalse(self.skill.exists())
        self.config.unlink()
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_bytes(b"mine")
        self.setup("--project", rc=1)
        self.assertFalse(self.config.exists())
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), b"mine")

    def test_refuses_links_and_modified_managed_files(self):
        self.config.parent.symlink_to(self.home, target_is_directory=True)
        self.setup("--project", rc=1)
        self.assertFalse(list(self.home.iterdir()))
        self.config.parent.unlink()
        self.config.parent.mkdir()
        self.config.symlink_to(self.home / "not-a-config")
        self.setup("--project", rc=1)
        self.assertTrue(self.config.is_symlink())
        self.config.unlink()
        self.setup("--project")
        original = self.config.read_bytes()
        changed = original.replace(b"enabled_tools =", b"enabled = false\nenabled_tools =")
        self.config.write_bytes(changed)
        self.setup("--project", rc=1)
        self.setup("--project", "--remove", rc=1)
        self.assertEqual(self.config.read_bytes(), changed)
        self.config.write_bytes(original)
        (self.skill / "SKILL.md").write_bytes(b"important edits")
        self.setup("--project", "--remove", rc=1)
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), b"important edits")
        self.assertEqual(self.config.read_bytes(), original)

    def test_installed_zipapp_works_when_invoked_outside_install_directory(self):
        app = self.home / 'DFT "安装".pyz'
        subprocess.run([sys.executable, "-IB", HARNESS / "build.py", "--cli-only", "--out", app],
                       check=True, capture_output=True, timeout=30)
        self.cmd = [sys.executable, "-IB", app]
        self.setup("--project")
        (self.root / "agent.py").write_text("raise AssertionError('cwd leaked')")
        entry = server(self.config)
        self.assertEqual(entry["args"][:3], ["-I", "-B", str(app)])
        _, replies = messages(entry, self.root, ("dft_lookup", {"query": "debug.drc.playbook"}))
        self.assertEqual(read_value(replies[0])["hits"][0]["source"], "debug/drc.md")
