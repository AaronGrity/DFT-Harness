"""User journeys through the local CLI, TUI and native GUI state."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dft_agent.core import resources
from dft_agent.inspection import navigator

HERE = resources.HOME
LAUNCH = HERE.parent / "dft"


def cli(*args, status=0, cmd=None, **env):
    p = subprocess.run(
        [*(cmd or [LAUNCH]), *args],
        check=False,
        timeout=25,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "DFT_PYTHON": sys.executable, "DISPLAY": "", **env},
    )
    if p.returncode != status:
        raise AssertionError((p.returncode, p.stderr[:450], p.stdout[:450]))
    return p


class ConsoleCli(unittest.TestCase):
    def test_redirected_default_does_not_launch_a_browser_or_make_files(self):
        with tempfile.TemporaryDirectory() as folder:
            p = subprocess.run(
                [LAUNCH],
                cwd=folder,
                check=False,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                encoding="utf-8",
                timeout=20,
                env={**os.environ, "BROWSER": "false", "DISPLAY": "", "DFT_PYTHON": sys.executable},
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            for part in ("DFT", "当前目录", "未载入", "--log", "只读"):
                self.assertIn(part, p.stdout)
            self.assertNotIn("\x1b", p.stdout)
            self.assertNotIn("7/15", p.stdout)
            self.assertNotIn("FIR", p.stdout)
            self.assertIn("窄", cli("--plain", "-q", "窄脉冲").stdout)
            self.assertEqual(os.listdir(folder), [])

    def test_all_entry_points_retain_cli(self):
        for action in ("tui", "ui", "workbench"):
            self.assertIn("11/12", cli(action, "--example", "stack", "--plain").stdout)
        self.assertIn("C27", cli("--example", "ssn", "-q", "C27").stdout)
        self.assertEqual(json.loads(cli("recommend", "C27").stdout)["primary"], "c27")
        p = cli("gui", status=1)
        self.assertIn("./dft", p.stderr)
        self.assertIn("DISPLAY", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_fails_closed_on_unclear_source_and_invalid_targets(self):
        for flags in [
            ("--example", "ssn", "-p", "stack"),
            ("--example", "flat", "--log", "/secret/no-file"),
            ("--root", "/secret/no-file"),
            ("--view", "tools", "--select", "0"),
            ("--wave", "/secret/no-file"),
        ]:
            p = cli(*flags, status=1)
            self.assertFalse(p.stdout)
            self.assertNotIn("/secret/", p.stderr)
            self.assertNotIn("Traceback", p.stderr)

    def test_review_export_is_an_explicit_scoped_noclobber_action(self):
        with tempfile.TemporaryDirectory() as td:
            goal = Path(td) / "review.json"
            q = ("--example", "tam", "--view", "design", "--select", "top/FIR_2", "--export", str(goal))
            output = cli(*q).stdout
            self.assertIn("top/FIR_2", output)
            self.assertIn("selection", output)
            self.assertEqual(stat.S_IMODE(goal.stat().st_mode), 0o600)
            raw = goal.read_bytes()
            review = json.loads(raw)
            self.assertEqual(review["schema"], "dft.review.v1")
            self.assertEqual(review["object"], "top/FIR_2")
            self.assertFalse(review["execution_authorized"] or review["signoff_granted"])
            self.assertTrue(review["evidence"])
            cli(*q, status=1)
            self.assertEqual(raw, goal.read_bytes())

    def test_real_profile_and_architecture(self):
        live = cli("-p", HERE / "examples/tam.json", "--view", "design", "--select", "top/FIR_2").stdout
        self.assertIn("top/FIR_2", live)
        self.assertNotIn("filter_unit", live)
        self.assertNotIn("7/15", live)
        for token in ("Codex", "MCP", "Rust", "Tessent", "审批"):
            self.assertIn(token, cli("--view", "architecture").stdout)


class SharedConsole(unittest.TestCase):
    def setUp(self):
        from dft_agent.console.workspace import Source, Workspace

        self.open = lambda **kw: Workspace(Source(**kw))
        self.board = self.open(example="ssn")

    def test_scope_does_not_expand_during_navigation(self):
        w = self.board
        w.search("实例 FIR_9 C27")
        self.assertEqual(w.current["scope_issue"], "not_found")
        w.go("tools", "atpg")
        w.activate()
        self.assertEqual(w.view, "overview")
        self.assertEqual(w.review()["scope_issue"], "not_found")
        self.assertFalse(w.review()["evidence"])
        w.go("stages", "fir.scan")
        w.activate()
        self.assertEqual(w.current["stage"], "fir.scan")
        self.assertIsNone(w.current["scope_issue"])
        w.go("tools", "c27")
        w.activate()
        self.assertTrue(w.current["evidence"])
        self.assertTrue(all(f.get("stage") == "fir.scan" for f in w.current["evidence"]))
        w.back()
        self.assertEqual((w.view, w.selected), ("tools", "c27"))
        w.search("")
        self.assertIsNone(w.current["stage"])

    def test_current_and_historical_counts_remain_distinct(self):
        w = self.board
        w.scene = dict(w.scene, counts=dict(w.scene["counts"], passed=0), archive={"passed": 7})
        self.assertIn("0/15", w.stats)
        self.assertIn("历史 7", w.stats)

    def test_navigation_for_each_scene_matches_headless_advisor(self):
        from dft_agent.console.views import EXAMPLES, VIEWS

        self.assertEqual(len(VIEWS), 7)
        for name in EXAMPLES:
            w = self.open(example=name)
            self.assertEqual(w.current, navigator.recommend(w.scene, ""))
            for key in VIEWS:
                w.go(key)
                self.assertTrue(w.detail(), (name, key))
                for item in w.choices():
                    w.select(item.key)
                    self.assertTrue(w.detail(), (name, key, item))
            w.go("tools")
            self.assertEqual(len(w.choices()), len(navigator.catalog()))
            w.select("c27")
            w.pin()
            w.select("occ")
            text = "\n".join(x.text for x in w.detail())
            self.assertIn(navigator.action("occ")["first"], text)
            self.assertIn(navigator.action("c27")["first"], text)

    def test_live_profiles_never_inherit_demo_waves_or_observations(self):
        w = self.open(project=str(HERE / "examples/chiplet.json"))
        self.assertFalse(w.is_example)
        self.assertFalse(w.waves)
        w.go("wave")
        self.assertFalse(w.choices())
        self.assertIn("--wave", "\n".join(x.text for x in w.detail()))
        self.assertFalse(w.review()["signoff_granted"])
        with self.assertRaises(ValueError):
            w.cycle_example()

    def test_read_only_approval_boundary(self):
        w = self.board
        for key in navigator.catalog():
            w.go("tools", key)
            self.assertEqual(w.current["action"], navigator.action(key))
            self.assertFalse(w.current["execution_authorized"])
            self.assertFalse(w.current["signoff_granted"])
            self.assertNotIn("python3.9 -IB dft.pyz", "\n".join(x.text for x in w.detail()))

    def test_inspection_has_no_export_and_activation_points_to_relevant_wave(self):
        w = self.board
        w.go("tools", "xtrace")
        w.activate()
        w.go("wave")
        self.assertEqual(w.selected, "x-single")
        with tempfile.TemporaryDirectory() as temp:
            for view in ("wave", "architecture"):
                w.go(view)
                with self.assertRaises(ValueError):
                    w.export(Path(temp) / "misleading.json")
                self.assertFalse(list(Path(temp).iterdir()))

    def test_refresh_preserves_explicit_scope_and_tool(self):
        w = self.board
        w.go("stages", "fir.scan")
        w.activate()
        w.go("tools", "c27")
        w.activate()
        new = w.refresh()
        self.assertEqual(new.current["stage"], "fir.scan")
        self.assertEqual(new.current["primary"], "c27")
        self.assertTrue(all(x.get("stage") == "fir.scan" for x in new.current["evidence"]))

    def test_no_fabricated_routes(self):
        for name, direction in (("stack", "hub_i"), ("chiplet", "pkg/cpu"), ("hybrid", "pkg/")):
            w = self.open(example=name)
            w.go("design")
            edges = w.links()
            self.assertTrue(any(direction in e.source for e in edges))
            for raw in w.scene["edges"]:
                self.assertIn((raw["source"], raw["target"]), [(e.source, e.target) for e in edges])
        w = self.open(example="ssn")
        w.go("design", "FIR_1")
        self.assertTrue(any(e.source == "fir_router" and e.target == "FIR_1" for e in w.links()))
        self.assertFalse(any(e.source == "FIR_1" and e.target == "FIR_2" for e in w.links()))


class SafeTerminalText(unittest.TestCase):
    def test_no_ansi_or_control_characters_from_local_material(self):
        from dft_agent.core.text import clean

        self.assertEqual(clean("根\x1b[12J\u009bX\r\n\t!\u202e$"), "根 [12J X   ! $")
        self.assertNotIn("\u200b", clean("A\u200bB"))

    def test_wrapping_and_clipping_never_splits_a_wide_cell(self):
        from dft_agent.console.text import fit, width, wrap

        self.assertEqual(width("C27 中文e\u0301"), 9)
        self.assertEqual(fit("测量 ✓", 3), "测…")
        self.assertEqual(fit("测量", 1, False), "")
        self.assertEqual("".join(wrap("测试 test", 4)).replace(" ", ""), "测试test")
        for length in range(2, 100):
            for line in wrap("上层 1、2 clk ↗ ".strip() * 20, length):
                self.assertLessEqual(width(line), length)


class ConsoleDistribution(unittest.TestCase):
    def test_cli_build_does_not_contain_browser_assets(self):
        import zipfile

        with tempfile.TemporaryDirectory() as td:
            app = Path(td) / "test.pyz"
            subprocess.run(
                [sys.executable, "-B", HERE / "build.py", "--cli-only", "--out", app],
                check=True,
                capture_output=True,
            )
            with zipfile.ZipFile(app) as z:
                self.assertFalse([n for n in z.namelist() if n.endswith((".html", ".js", ".css"))])
            invoke = [sys.executable, "-IB", app]
            p = cli("--plain", "--example", "stack", "--view", "stages", "--select", "12", cmd=invoke)
            self.assertIn("INCOMPLETE", p.stdout)
            result = Path(td) / "test.json"
            cli("workbench", "--format", "json", "--out", result, cmd=invoke)
            self.assertEqual(len(json.loads(result.read_text())["projects"]), 6)
            html = Path(td) / "test.html"
            cli("workbench", "--out", html, status=1, cmd=invoke)
            self.assertFalse(html.exists())

    def test_guide_and_help_point_to_real_interfaces(self):
        guide = cli("guide").stdout
        self.assertIn("./dft gui", guide)
        self.assertIn("./dft --plain", guide)
        self.assertNotIn("workbench.html", guide)
        help_text = cli("ui", "--help").stdout
        self.assertIn("dft ui", help_text)
        self.assertIn("--view", help_text)
        self.assertIn("阶段", help_text)
        self.assertIn("./dft ui --help", cli("--view", "no-such-page", status=2).stderr)
        self.assertIn("--mouse", cli("ui", "--help").stdout)
        self.assertIn("gui", cli("--help").stdout)
        self.assertIn("TUI", cli("--help").stdout)

    def test_exported_checks_do_not_widen_after_failed_refresh(self):
        from dft_agent.console.workspace import Source, Workspace

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "dft config.json"
            p.write_bytes((HERE / "examples/tam.json").read_bytes())
            w = Workspace(Source(project=str(p)))
            p.write_text("broken")
            with self.assertRaises(ValueError):
                w.refresh()
            self.assertIn("旧视图", w.origin)
            self.assertFalse(w.exportable)

    def test_installed_paired_launcher_and_relocatable_sources(self):
        from tests.release.test_release import ENGINE

        if not ENGINE.exists():
            self.skipTest("paired build needs release supervisor")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "offline 终端"
            result = subprocess.run(
                [sys.executable, "-B", HERE / "build.py", "--cli-only", "--out", path, "--engine", ENGINE],
                check=False,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=path, check=True, capture_output=True)
            self.assertTrue((path / "CONSOLE.md").is_file())
            self.assertTrue((path / "fonts/DroidSansFallbackFull.ttf").is_file())
            self.assertFalse((path / "workbench.html").exists())
            alias = Path(tmp) / "run"
            alias.symlink_to(path / "dft")
            self.assertIn("未载入", cli("--plain", cmd=[alias]).stdout)
            self.assertIn("7/15", cli("--plain", "--example", "ssn", cmd=[alias]).stdout)
            self.assertTrue(json.loads(cli("doctor", cmd=[alias]).stdout)["pair_compatible"])
