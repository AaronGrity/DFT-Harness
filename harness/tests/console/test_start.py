"""A new project starts with local input selection, never with demo evidence."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.console.present import plain
from dft_agent.console.workspace import Source, Workspace

from tests.console.test_console import LAUNCH


class DirectoryFirst(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "芯片 A"
        self.folder.mkdir()

    def cli(self, *args, rc=0):
        result = subprocess.run(
            [LAUNCH, *args],
            cwd=self.folder,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=12,
            env={**os.environ, "DFT_PYTHON": sys.executable, "DISPLAY": ""},
        )
        self.assertEqual(result.returncode, rc, (result.stderr[:240], result.stdout[:240]))
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_default_cannot_consult_examples_or_export_a_project(self):
        with patch("dft_agent.console.workspace.examples", side_effect=AssertionError("unexpected example read")):
            w = Workspace(Source())
            self.assertFalse(w.is_example)
            self.assertFalse(w.exportable)
            self.assertFalse(w.scene["facts"] or w.waves or w.scene["stages"] or w.scene["nodes"])
            w.search("C27")
            self.assertEqual(w.current["primary"], "c27")
            self.assertFalse(w.current["evidence"])
            self.assertFalse(w.exportable)
            w.go("wave")
            self.assertIsNone(w.cursor)
        for args in [(), ("tui",), ("workbench",), ("--plain", "-q", "C27"), ("--view", "architecture")]:
            text = self.cli(*args).stdout
            self.assertNotIn("7/15", text)
            self.assertNotIn("filter_unit", text)
            self.assertNotIn("共同负载", text)
        self.cli("-q", "C27", "--export", "draft.json", rc=1)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertIn("--example", self.cli("--view", "wave", "--select", "clock", rc=1).stderr)
        self.assertIn("mid_clk", self.cli("--example", "ssn", "--view", "wave", "--select", "clock").stdout)

    def test_query_and_other_pages_do_not_enumerate_cwd(self):
        from dft_agent.console import inputs as console_inputs

        with patch.object(console_inputs, "discover", side_effect=AssertionError("unexpected walk")):
            for view in ("wave", "architecture", "design", "tools", "stages", "evidence"):
                w = Workspace(Source(root=self.folder), view=view)
                self.assertTrue(plain(w))
            self.assertIn("C27", plain(Workspace(Source(root=self.folder), "C27")))

    def test_return_to_directory_with_pending_question_preserves_the_file_selection(self):
        (self.folder / "a.log").touch()
        (self.folder / "b.log").touch()
        w = Workspace(Source(root=self.folder), "C27").home()
        w.select("b.log")
        w.go("tools", "atpg")
        w.activate()
        w.back()
        w.go("overview")
        self.assertTrue(w.browsing)
        self.assertEqual(w.selected, "b.log")
        self.assertEqual(w.query, "C27")
        self.assertFalse(w.exportable)
        w = w.refresh()
        self.assertEqual(w.selected, "b.log")
        self.assertEqual(w.activate().query, "C27")

    def test_same_leaf_filename_needs_a_unique_filter(self):
        from dft_agent.console.terminal import Terminal

        for area in ("alpha", "beta"):
            folder = self.folder / area
            folder.mkdir()
            (folder / "test.log").touch()
        w = Workspace(Source(root=self.folder))
        ui = Terminal(w)
        for ch in "ftest.log\n":
            ui.key(ch)
        self.assertTrue(ui.error)
        self.assertIn("多个", ui.message)
        for ch in "fbeta/test.log\n\n":
            ui.key(ch)
        self.assertEqual(ui.board.source.log, self.folder / "beta/test.log")

    def test_only_local_metadata_is_shown_before_deliberate_selection(self):
        from dft_agent.console.terminal import Terminal

        run = self.folder / "runs" / "yesterday"
        run.mkdir(parents=True)
        log = run / "drc check.log"
        log.write_text("// Warning: Rule C27 violation occurs 2\n// NEVER_ECHO_THIS\n")
        (self.folder / "dft.project.json").write_text("not a profile")
        (self.folder / "control.wave.json").write_text("not a wave")
        (self.folder / "job.do").write_text("exit 1")
        (self.folder / "chip.sv").write_text("module top; endmodule")
        (run / "dump.vcd").touch()
        (self.folder / "not-related.json").write_text("private")
        with (
            patch("dft_agent.diagnostics.logs.read_log", side_effect=AssertionError("no eager logs")),
            patch("dft_agent.project.profiles.profile", side_effect=AssertionError("no eager profiles")),
            patch("dft_agent.console.wave.load_waves", side_effect=AssertionError("no eager waves")),
        ):
            w = Workspace(Source(root=self.folder))
            self.assertTrue(w.browsing)
            text = plain(w)
            self.assertEqual(
                [c.key for c in w.choices()],
                ["dft.project.json", "runs/yesterday/drc check.log", "control.wave.json"],
            )
            for marker in (
                "dft.project.json",
                "runs/yesterday/drc check.log",
                "control.wave.json",
                "HDL",
                "VCD",
                "脚本",
            ):
                self.assertIn(marker, text)
            for marker in ("NEVER_ECHO_THIS", "not-related", "C27 结构风险", "not a profile"):
                self.assertNotIn(marker, text)
        self.assertEqual(text, self.cli().stdout)
        ui = Terminal(w)
        ui.key("\n")
        self.assertIs(ui.board, w)
        self.assertTrue(ui.error)
        for ch in "/C27\nhfcheck.log\n\n":
            ui.key(ch)
        self.assertFalse(ui.board.is_example)
        self.assertEqual(ui.board.query, "C27")
        self.assertEqual(ui.board.scene["origin"], "unbound-log")
        self.assertIn("C27 结构风险", plain(ui.board))
        self.assertNotIn("NEVER_ECHO_THIS", plain(ui.board))
        self.assertIn("drc check.log", plain(ui.board))
        self.assertNotIn("drc check.log", json.dumps(ui.board.review()))
        ui.key("h")
        self.assertTrue(ui.board.browsing)
        self.assertFalse(ui.board.scene["facts"])
        ui.key("p")
        ui.key("1")
        self.assertTrue(ui.board.is_example)
        ui.key("h")
        self.assertFalse(ui.board.waves)
        self.assertTrue(ui.board.browsing)
        self.assertEqual(ui.board.query, "")

    def test_no_hidden_files_links_devices_foreign_names_or_oversized_walk(self):
        outside = self.root / "private.log"
        outside.write_text("unrelated")
        child = self.folder / "logs"
        child.mkdir()
        (child / "stale.log").symlink_to(outside)
        (self.folder / "other").symlink_to(self.root)
        (self.folder / ".hidden.log").touch()
        (self.folder / "bad\x1b[2J.log").touch()
        os.mkfifo(self.folder / "device.log")
        hidden = self.folder / ".git"
        hidden.mkdir()
        (hidden / "secrets.log").touch()
        nested = child / "sub" / "deep"
        nested.mkdir(parents=True)
        (nested / "deeper.log").touch()
        for i in range(145):
            (child / ("item%03d.log" % i)).touch()
        w = Workspace(Source(root=self.folder))
        self.assertTrue(1 <= len(w.choices()) <= 100)
        self.assertTrue(all(i.key.startswith("logs/item") for i in w.choices()))
        self.assertIn("部分", plain(w))
        self.assertNotIn("\x1b", plain(w))
        self.assertNotIn(str(self.root), plain(w))

    def test_changed_candidate_is_not_silently_replaced(self):
        path = self.folder / "checks.log"
        path.write_text("before\n")
        w = Workspace(Source(root=self.folder))
        path.write_text("different after listing\n")
        with self.assertRaises(ValueError):
            w.activate()
        self.assertFalse(w.scene["facts"])
        w = w.refresh()
        self.assertEqual(w.activate().scene["origin"], "unbound-log")
        sidecar = self.folder / "checks.exit"
        sidecar.symlink_to(self.root / "status")
        with self.assertRaises(ValueError):
            w.activate()
        sidecar.unlink()
        path.unlink()
        path.symlink_to(self.root / "private.log")
        with self.assertRaises((ValueError, OSError)):
            w.activate()
        self.assertFalse(w.refresh().choices())

    def test_explicit_log_example_and_wave_do_not_scan_a_directory(self):
        from dft_agent.console import inputs as console_inputs

        with patch.object(console_inputs, "discover", side_effect=AssertionError("unexpected scan")):
            p = self.folder / "test.log"
            p.write_text("ok\n")
            self.assertFalse(Workspace(Source(log=p)).is_example)
            self.assertTrue(Workspace(Source(example="flat")).is_example)
            with self.assertRaises((ValueError, FileNotFoundError)):
                Workspace(Source(wave=self.folder / "no.json"))
            with self.assertRaises(ValueError):
                Workspace(Source(root=self.folder, log=p))
        self.cli("--run-dir", ".", rc=1)
        self.cli("--root", ".", "--example", "ssn", rc=1)

    def test_project_draft_uses_only_declared_facts_and_keeps_goals_unresolved(self):
        result = json.loads(
            self.cli("init", "--top", "soc_top", "--version", "eco2", "--input", "rtl").stdout
        )
        self.assertFalse(result["executable"])
        self.assertIn("goals", result["missing"])
        self.assertIn("manufacture", result["missing"])
        self.assertNotIn("input", result["missing"])
        profile = self.folder / "dft.project.json"
        self.assertEqual(stat.S_IMODE(profile.stat().st_mode), 0o600)
        raw = profile.read_bytes()
        obj = json.loads(raw)
        self.assertEqual(obj["top"], "soc_top")
        self.assertEqual(obj["definitions"], [{"id": "soc_top", "version": "eco2"}])
        self.assertFalse(obj.get("synthetic"))
        for v in ("scripts", "capabilities", "paths"):
            self.assertFalse(obj[v])
        self.assertFalse(obj["intent"]["goals"])
        self.assertNotIn("observations", obj)
        self.assertNotIn("approved_stages", obj["intent"])
        self.cli("init", "--top", "other", rc=1)
        self.assertEqual(raw, profile.read_bytes())
        self.assertIn("dft.project.json", self.cli().stdout)
        w = Workspace(Source(root=self.folder)).activate()
        self.assertFalse(w.is_example)
        self.assertEqual(w.scene["project_id"], "soc_top")
        self.assertFalse(w.scene["stages"])
        self.assertEqual([b["ref"] for b in w.review()["blockers"]], ["plan.missing_inputs"])
        self.assertIn("goals", plain(w))
        plan = json.loads(self.cli("plan", "-p", profile).stdout)
        self.assertEqual(plan["passed"], [])
        self.assertFalse(plan["project_scope"]["defined"])
        self.assertFalse(plan["executable"])
        self.assertIn("goals", plan["blockers"]["project"])
        self.assertFalse(w.review()["signoff_granted"])

    def test_separate_write_directory_and_missing_metadata(self):
        out = self.root / "alpha.dft.json"
        result = json.loads(self.cli("init", "--name", "alpha", "--top", "chip", "--out", out).stdout)
        self.assertIn("definitions.chip.version", result["missing"])
        self.assertIn("input", result["missing"])
        self.assertEqual(list(self.folder.iterdir()), [])
        plan = json.loads(self.cli("plan", "-p", out).stdout)
        self.assertEqual(plan["root"], str(self.folder))
        self.assertEqual(plan["project"], "alpha")
        w = Workspace(Source(project=str(out)))
        self.assertEqual(w.scene["kind"], "project")
        self.assertIn("版本", plain(w))

    def test_bad_top_and_symlink_dest_never_write(self):
        self.cli("init", "--top", "bad/hierarchy", rc=1)
        p = self.folder / "dft.project.json"
        self.assertFalse(p.exists())
        out = self.root / "unrelated"
        p.symlink_to(out)
        self.cli("init", "--top", "chip", rc=1)
        self.assertFalse(out.exists())


class StandaloneLogs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.log = Path(temp.name) / "run.log"
        self.exit = self.log.with_suffix(".exit")

    def board(self, content, query="", code=0):
        self.log.write_text(content)
        if code is not None:
            self.exit.write_text(str(code))
        elif self.exit.exists():
            self.exit.unlink()
        w = Workspace(Source(log=self.log), query)
        self.assertEqual(w.scene["counts"]["passed"], 0)
        self.assertIsNone(w.scene["counts"]["full_flow"])
        self.assertFalse(w.review()["execution_authorized"] or w.review()["signoff_granted"])
        self.assertNotIn("PRIVATE", str(w.review()))
        self.assertTrue(all(r["origin"] == "unbound-log" for r in w.current["evidence"]))
        return w

    def test_open_failure_locates_first_error_without_raw_content(self):
        for message, kind, check in [
            ("Segmentation fault private/PRIVATE", "CRASH", "崩溃"),
            ("// Error: License checkout PRIVATE", "LICENSE", "许可"),
            ("// Error: TSDB read_design PRIVATE", "TSDB", "TSDB"),
            ("// Error: rule PRIVATE", "DRC", "DRC"),
        ]:
            with self.subTest(kind=kind):
                w = self.board(
                    "// foo\n" + message + "\n// Error: later PRIVATE\n",
                    "为什么失败？",
                    139 if kind == "CRASH" else 1,
                )
                self.assertEqual(w.current["primary"], "receipt")
                value = plain(w)
                self.assertIn("独立日志", w.stats)
                self.assertNotIn("0 项阻塞", w.stats)
                self.assertIn(check, value)
                self.assertIn("L2", value)
                self.assertIn(kind, value)
                self.assertNotIn("PRIVATE", value)
                self.assertIn("debug", value)
                self.assertNotIn("owner brief", value)
                self.assertIn('dft debug "$LOG"', value)
                self.assertNotIn("./dft debug", value)
                self.assertIn("退出码 139" if kind == "CRASH" else "退出码 1", value)
                self.assertTrue(w.current["evidence"])
        self.assertIn("退出码 7", plain(self.board("// no fatal marker\n", code=7)))
        self.assertIn("缺少", plain(self.board("// no rc\n", code=None)))
        self.assertNotIn("通过判定为", plain(self.board("// command: exit\n")))

    def test_reported_coverage_keeps_metric_denominators_lines_and_scope(self):
        text = (
            "// command: set_current_design PRIVATE\n"
            "test_coverage 91.00% 95.00%\n"
            "fault_coverage 88.75% 91.50%\n"
            "atpg_effectiveness 96.5% 96.5%\n"
            "#test_patterns 128\n"
        )
        w = self.board(text, "ATPG 覆盖率下降")
        self.assertEqual(w.current["primary"], "coverage")
        values = plain(w)
        for item in [
            "test_coverage",
            "fault_coverage",
            "atpg_effectiveness",
            "total 91.0%",
            "relevant 95.0%",
            "88.75%",
            "96.5%",
            "128",
            "L2",
            "L5",
        ]:
            self.assertIn(item, values)
        self.assertNotIn("PRIVATE", values)
        self.assertFalse(w.scene["measurements"]["coverage"])
        w.search("实例 UNKNOWN_1 覆盖率")
        self.assertEqual(w.current["scope_issue"], "not_found")
        self.assertFalse(w.current["evidence"])
        w = self.board(text + "// command: set_current_mode changed\ntest_coverage 75.03%\n", "覆盖率")
        self.assertNotIn("91.00%", plain(w))
        self.assertNotIn("128", plain(w))
        self.assertIn("total 75.03%", plain(w))
        self.assertNotIn("relevant 0%", plain(w))
        invalid = self.board("test_coverage 120.23%\n", "覆盖率")
        self.assertNotIn("120.23%", plain(invalid))
        self.assertIn("超出", plain(invalid))

    def test_scan_and_simulation_counts_are_separate_and_cannot_claim_full_pass(self):
        w = self.board(
            "Scan mode 'site_PRIVATE' has 17 scan chains:\nScan mode 'int' has 2 scan chains:\n", "扫描链"
        )
        for item in ["17 条", "2 条", "L1", "L2"]:
            self.assertIn(item, plain(w))
        w = self.board("# Simulated 28 scan patterns\n# Number of miscompares = 0\n", "仿真")
        self.assertIn("28", plain(w))
        self.assertIn("L1", plain(w))
        self.assertIn("L2", plain(w))
        self.assertNotIn("全部通过", plain(w))
        w = self.board("Starting 11 simulations\nunscheduled 0 queued 0 running 0 pass 10 fail 1\n", "仿真")
        self.assertIn("失败 1", plain(w))
        self.assertIn("通过 10", plain(w))
        self.assertIn("L2", plain(w))

    def test_unbound_metrics_never_claim_a_bound_stage(self):
        from tests.console.test_console import HERE

        self.log.write_text("test_coverage 72.25%\n// Error: PRIVATE\n")
        base = str(HERE / "examples/tam.json")
        before = Workspace(Source(project=base))
        after = Workspace(Source(project=base, log=self.log), "覆盖率")
        self.assertEqual(before.scene["counts"], after.scene["counts"])
        self.assertEqual(before.scene["stages"], after.scene["stages"])
        self.assertEqual(before.review()["blockers"], after.review()["blockers"])
        self.assertIn("72.25", plain(after))
        after.search("retarget.FIR_2 的覆盖率")
        self.assertEqual(after.current["primary"], "coverage")
        self.assertEqual(after.current["stage"], "retarget.FIR_2")
        self.assertFalse(after.current["evidence"])
        self.assertNotIn("72.25", str(after.review()))
