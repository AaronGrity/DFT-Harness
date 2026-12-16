"""Live C4 identities. No commercial libraries, TSDBs or EDA licenses needed here."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.console.prompt import Conversation
from dft_agent.console.workspace import Source, Workspace
from dft_agent.eda import tessent as focus_drc
from dft_agent.eda.store import Store

from tests.console.test_light_facts import report

ROWS = [(1, 5, 6), (2, 5, 7), (3, 9, 4)]
DETAIL = "\n".join(report(ROWS).splitlines()[2:]) + "\n"
SUMMARY = "C4:  #fails=3 handling=note (clock may be affected by its captured data)\n"
SITE = ("projectA", "job-04", "r6_gate", "stack/die0/core")
STATE = (
    "2025.4",
    "1",
    "core",
    "gate:module:42:2001",
    "patterns -scan -no_rtl",
    "analysis",
    "edt_transition",
    SUMMARY,
    DETAIL,
)


class LiveCheck(unittest.TestCase):
    def registered(self, detail=DETAIL):
        d = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(d.cleanup)
        env = patch.dict(os.environ, DFT_FOCUS_DIR=d.name)
        env.start()
        self.addCleanup(env.stop)
        store = Store()
        ref = store.register("tessent", os.getpid(), focus_drc.capture(*SITE, *STATE[:-1], detail))
        c = Conversation(Workspace(Source(root=Path(d.name)), check_files=True))
        self.addCleanup(c.close)
        c.start()
        self.assertIn("3 / 3", " ".join(c.submit("/attach " + ref)))
        return c, store, ref

    def test_followup_keeps_exact_occurrence_and_pins(self):
        c, store, ref = self.registered(DETAIL.replace("input 9 of /top/gate", "input 5 of /top/gate"))
        c.submit("C4-2")
        self.assertIn("C4-2", " ".join(c.submit("看依据")))
        self.assertIn("C4-2", " ".join(c.submit("去 Tessent")))
        self.assertIn("输入 7", " ".join(c.submit("展开路径")))
        c.submit("返回")
        out = c.submit("准备定位")
        self.assertIn("C4-2", " ".join(out))
        token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
        self.assertEqual(store.consume(token, "tessent", ref, os.getpid())[1], "C4-2")

    def test_back_restores_visible_target_instead_of_last_target(self):
        c, store, ref = self.registered()
        c.submit("C4-2")
        c.submit("C4-3")
        self.assertIn("C4-2", " ".join(c.submit("返回")))
        c.submit("去 Tessent")
        out = c.submit("准备定位")
        self.assertIn("C4-2", " ".join(out))
        token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
        self.assertEqual(store.consume(token, "tessent", ref, os.getpid())[1], "C4-2")

    def test_live_report_never_interprets_long_log_line(self):
        c, _, _ = self.registered()
        self.assertNotIn("准备定位", " ".join(c.submit("C4@5")))
        self.assertNotIn("dft_focus", " ".join(c.submit("1")))
        self.assertIn("C4-3", " ".join(c.submit("C4-3")))

    def test_missing_target_never_falls_back_to_first_occurrence(self):
        c, _, _ = self.registered(DETAIL.replace("input 9 of /top/gate", "input 5 of /top/gate"))
        self.assertIn("未找到", " ".join(c.submit("C4-99")))
        self.assertNotIn("C4-1", " ".join(c.submit("去 Tessent")))
        self.assertNotIn("dft_focus", " ".join(c.submit("准备定位")))

    def test_unregister_clears_help_history_and_numbers(self):
        for step in ("返回", "C4", "看依据", "1", "准备定位", "刷新"):
            with self.subTest(step=step):
                c, store, ref = self.registered()
                c.submit("C4-2")
                c.submit("看依据")
                store.discard("tessent", ref, os.getpid())
                for q in (step, "返回", "C4", "1"):
                    text = " ".join(c.submit(q))
                    self.assertNotIn("3 / 3", text)
                    self.assertNotIn("C4-2", text)
                    self.assertNotIn("dft_focus ", text)
                self.assertIsNone(c.live)
                self.assertNotIn("现场登记", c.label)
                self.assertFalse(c.history)
                fresh = store.register("tessent", os.getpid(), focus_drc.capture(*SITE, *STATE))
                self.assertIn("3 / 3", " ".join(c.submit("/attach " + fresh)))

    def test_expiry_clears_pending_lease_and_does_not_revive_background_log(self):
        from dft_agent.eda import store as focus_store

        _, store, ref = self.registered()
        path = store.root / "old.log"
        path.write_text(report([(1, 5, 6)], expected=1))
        c = Conversation(Workspace(Source(log=path), "C4"))
        self.addCleanup(c.close)
        self.assertIn("1 / 1", " ".join(c.start()))
        c.submit("/attach " + ref)
        c.submit("C4-2")
        token = next(x.split()[1] for x in c.submit("1") if x.startswith("dft_focus "))
        with patch("dft_agent.eda.store.now", return_value=focus_store.now() + focus_store.SESSION_TTL + 1):
            self.assertIn("失效", " ".join(c.submit("返回")))
        self.assertFalse((store.root / token).exists())
        self.assertNotIn("1 / 1", " ".join(c.submit("C4")))
        self.assertNotIn("3 / 3", " ".join(c.submit("返回")))
        c.submit("/detach")
        self.assertIn("1 / 1", " ".join(c.submit("C4")))

    def test_next_invalid_input_still_revokes_a_prepared_ticket(self):
        c, store, _ = self.registered()
        c.submit("C4-2")
        token = next(x.split()[1] for x in c.submit("1") if x.startswith("dft_focus "))
        c.submit("x" * 2049)
        self.assertFalse((store.root / token).exists())

    def test_stale_or_changed_epoch(self):
        doc = focus_drc.capture(*SITE, *STATE)
        self.assertEqual(focus_drc.resolve(doc, "C4-3", *STATE), ("C4-3", "5", "9"))
        for i, bad in enumerate(
            [
                "2025.3",
                "2",
                "copy",
                "rtl",
                "dft -scan",
                "setup",
                "stuck",
                SUMMARY.replace("=3", "=4"),
                DETAIL.replace("/top/", "/die1/"),
            ]
        ):
            with self.subTest(field=i), self.assertRaises(ValueError):
                focus_drc.resolve(doc, "C4-3", *STATE[:i], bad, *STATE[i + 1 :])
        for change in ("input 4", "input 9", "/clk", "/top/gate", "/top/reg"):
            with self.subTest(pin=change), self.assertRaises(ValueError):
                data = DETAIL.replace(change, change + "2")
                focus_drc.resolve(doc, "C4-3", *STATE[:-1], data)
        for i in range(len(SITE)):
            with self.subTest(field=i), self.assertRaises(ValueError):
                focus_drc.capture(*SITE[:i], "", *SITE[i + 1 :], *STATE)

    def test_duplicate_object_and_safe_args(self):
        for bad in [
            DETAIL.replace("C4-3", "C4-2"),
            DETAIL + DETAIL,
            DETAIL.split("(C4-3)")[0],
            DETAIL.replace("/top/gate", "/top/;exec touch"),
            DETAIL.replace("/top/reg", "/[exit]"),
            DETAIL.replace("/top/gate", "/top/\x1b[2J"),
        ]:
            with self.assertRaises(ValueError):
                focus_drc.capture(*SITE, *STATE[:-1], bad)
        for bad in [SUMMARY + SUMMARY, "", SUMMARY.replace("3", "3000")]:
            with self.assertRaises(ValueError):
                focus_drc.capture(*SITE, *STATE[:-2], bad, DETAIL)
        doc = focus_drc.capture(*SITE, *STATE)
        for target in ("C4-0", "C4-99", "C3-1", "C4-3 ; exit", "[exec id]"):
            with self.assertRaises(ValueError):
                focus_drc.validate(doc, target)
        with self.assertRaises(ValueError):
            focus_drc.validate(dict(doc, callback="exec"), "C4-1")

    def test_an_ambiguous_or_superseded_target_has_no_live_shortcut(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as td, patch.dict(os.environ, DFT_FOCUS_DIR=td):
            ref = Store().register("tessent", os.getpid(), focus_drc.capture(*SITE, *STATE))
            c = Conversation(Workspace(Source(root=Path(td))))
            c.start()
            self.addCleanup(c.close)
            c.submit("/attach " + ref)
            for q in ("C4-1 还是 C4-3", "C3-1", "C4-1 和 C3-1", "C4-2.1", "看波形"):
                with self.subTest(q=q):
                    self.assertIn("准备定位", " ".join(c.submit("C4-3")))
                    self.assertNotIn("准备定位", " ".join(c.submit(q)))
                    self.assertNotIn("dft_focus", " ".join(c.submit("1")))
            c.submit("C4-3")
            self.assertIn("dft_focus", " ".join(c.submit("1")))
            self.assertNotIn("dft_focus", " ".join(c.submit("1")))
            self.assertFalse(list(Path(td).glob("t*")))
            c.close()

    def test_ordinal_never_selects_a_different_rule_or_mixed_targets(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as td, patch.dict(os.environ, DFT_FOCUS_DIR=td):
            ref = Store().register("tessent", os.getpid(), focus_drc.capture(*SITE, *STATE))
            c = Conversation(Workspace(Source(root=Path(td))))
            self.addCleanup(c.close)
            c.start()
            c.submit("/attach " + ref)
            for question in (
                "C3 第二个违规",
                "A6 第二个违规",
                "C27 第二个违规",
                "T1 第二个违规",
                "第一个违规还是第三个违规",
                "C4-3 和第二个违规",
                "C4@2 还是第二组",
                "C4-3，A6-1",
                "C4-3 第 1 个违规",
                "die1 上的 C4-2",
            ):
                with self.subTest(question=question):
                    c.submit("C4")
                    answer = c.submit(question)
                    self.assertNotIn("准备定位", " ".join(answer))
                    self.assertNotIn("dft_focus", " ".join(c.submit("1")))
            self.assertIn("C4-2", " ".join(c.submit("C4 第二个违规")))
            self.assertIn("C4-3", " ".join(c.submit("去 Tessent 看 C4-3")))
            c.close()

    def test_attachment_instructions_do_not_keep_the_last_action(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as td, patch.dict(os.environ, DFT_FOCUS_DIR=td):
            ref = Store().register("tessent", os.getpid(), focus_drc.capture(*SITE, *STATE))
            c = Conversation(Workspace(Source(root=Path(td))))
            self.addCleanup(c.close)
            c.start()
            for help_command in ("关联现场", "/attach"):
                c.submit("/attach " + ref)
                self.assertIn("准备定位", " ".join(c.submit("C4-3")))
                self.assertIn("登记", " ".join(c.submit(help_command)))
                self.assertNotIn("dft_focus", " ".join(c.submit("1")))
                self.assertFalse(list(Path(td).glob("t*")))
            c.close()

    def test_prompt_never_reuses_an_old_log(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as td, patch.dict(os.environ, DFT_FOCUS_DIR=td):
            store = Store()
            doc = focus_drc.capture(*SITE, *STATE)
            ref = store.register("tessent", os.getpid(), doc)
            log = Path(td) / "independent.log"
            log.write_text(report([(1, 1, 10)], expected=1))
            c = Conversation(Workspace(Source(log=log), "C4"))
            self.assertIn("1 / 1", " ".join(c.start()))
            out = " ".join(c.submit("关联现场 " + ref))
            self.assertIn("3 / 3", out)
            self.assertIn("job-04", out)
            self.assertNotIn("dft_focus", out)
            self.assertIn("C4-3", " ".join(c.submit("第二组")))
            expanded = " ".join(c.submit("展开路径"))
            for field in ("输入 9", "stack/die0/core", "r6_gate"):
                self.assertIn(field, expanded)
            c.submit("返回")
            out = c.submit("准备定位")
            token = next(line.split()[1] for line in out if line.startswith("dft_focus "))
            rec, selection = store.consume(token, "tessent", ref, os.getpid())
            self.assertEqual((rec.payload, selection), (doc, "C4-3"))
            self.assertNotIn("已定位", " ".join(out))
            c.submit("断开现场")
            self.assertIn("1 / 1", " ".join(c.submit("C4")))
            self.assertNotIn("dft_focus", " ".join(c.submit("准备定位")))
            c.close()


class TclAdapter(unittest.TestCase):
    def test_same_source_followup_passes_requested_occurrence_to_tcl(self):
        self.tcl.setvar("::report", DETAIL.replace("input 9 of /top/gate", "input 5 of /top/gate"))
        ref = self.tcl.call("dft_register", *SITE)
        c = Conversation(Workspace(Source(root=self.store.root)))
        self.addCleanup(c.close)
        c.submit("/attach " + ref)
        c.submit("C4-2")
        c.submit("去 Tessent")
        out = c.submit("准备定位")
        token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
        self.tcl.call("dft_focus", token)
        self.assertEqual(self.tcl.eval("lindex $::actions 0"), "C4-2 -append")

    def setUp(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("Tcl interpreter unavailable")
        self.tcl = t = tkinter.Tcl()
        d = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(d.cleanup)
        self.env = patch.dict(os.environ, DFT_FOCUS_DIR=d.name)
        self.env.start()
        self.addCleanup(self.env.stop)
        t.setvar("env(DFT_FOCUS_DIR)", d.name)
        t.setvar("::report", DETAIL)
        t.setvar("::summary", SUMMARY)
        t.eval(r"""
            set ::actions {}
            set ::hooks {}
            set ::connected 1
            set ::mode edt_transition
            proc get_current_design {} {return core}
            proc get_name_list {obj} {return $obj}
            proc get_attribute_value_list {obj option key} {
                return [dict get {object_id module:42 design_id gate format 2001} $key]
            }
            proc get_context {opt} {return {patterns -scan -no_rtl}}
            proc get_current_mode {} {return $::mode}
            proc get_system_mode {} {return analysis}
            proc set_current_design args {}
            proc report_registered_callbacks args {return $::hooks}
            proc register_callback {event handler args} {dict set ::hooks $event [list $handler 5]}
            proc catch_output {cmd opt name args} {
                upvar 1 $name output
                switch -exact $cmd {
                    report_version_data {set output {Version data: Tessent Shell 2025.4   Linux}}
                    {report_drc_rules -fails_summary} {set output $::summary}
                    {report_drc_rules C4 -verbose} {set output $::report}
                    {open_visualizer -connection_status} {
                        set output [expr {$::connected ? "//  Client: connected\n" : "//  Client: not connected\n"}]
                    }
                    default {error {unexpected query}}
                }
                return 0
            }
            proc analyze_drc_violation {id option} {lappend ::actions [list $id $option]}
            proc write_schematic_dofile {path args} {
                set file [open $path w]
                foreach id {5 9} {
                    puts $file [format {  add_schematic_callout [list %s] -message "(C4-3) mark"} $id]
                }
                close $file
            }
        """)
        t.call("source", str(Path(__file__).resolve().parents[2] / "eda" / "tessent.tcl"))
        self.ref = t.call("dft_register", *SITE)
        self.store = Store()
        self.record = self.store.read(self.ref)

    def test_callout_cannot_confirm_both_ends_of_the_same_gate(self):
        t = self.tcl
        path = str(self.store.root / "readback")
        self.assertTrue(int(t.call("::dft_native::verify_view", path, "C4-3", 5, 9)))
        self.assertFalse(int(t.call("::dft_native::verify_view", path, "C4-3", 9, 9)))

    def test_simulated_tcl_checks_before_append(self):
        import tkinter

        t = self.tcl
        for setup in ("set ::mode another", "set ::mode edt_transition; set ::connected 0"):
            t.eval(setup)
            with self.assertRaises(tkinter.TclError):
                t.call("dft_focus", self.store.prepare(self.record, "C4-3"))
            self.assertEqual(t.eval("llength $::actions"), "0")
        t.eval("set ::connected 1")
        token = self.store.prepare(self.record, "C4-3")
        self.assertIn("C4-3", t.call("dft_focus", token))
        self.assertEqual(t.eval("lindex $::actions 0"), "C4-3 -append")
        with self.assertRaisesRegex(tkinter.TclError, "already used"):
            t.call("dft_focus", token)
        for invalid in (token, token + ";exit", "a|touch", ">file"):
            with self.assertRaises(tkinter.TclError):
                t.call("dft_focus", invalid)
        self.assertEqual(t.eval("llength $::actions"), "1")
        other = self.store.prepare(self.record, "C4-3")
        t.eval("[lindex [dict get $::hooks system_mode_transition.pre] 0]")
        with self.assertRaises(tkinter.TclError):
            t.call("dft_focus", other)
        self.assertEqual(t.eval("llength $::actions"), "1")
