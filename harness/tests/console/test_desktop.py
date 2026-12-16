"""Native widget acceptance. Run with DFT_TEST_GUI=1 on an isolated X display."""

import os
import tempfile
import unittest
from pathlib import Path

from dft_agent.console.views import VIEWS
from dft_agent.console.workspace import Source, Workspace

from tests.console.test_console import HERE


@unittest.skipUnless(
    os.environ.get("DFT_TEST_GUI") == "1" and os.environ.get("DISPLAY"), "requires isolated Tk display"
)
class NativeGui(unittest.TestCase):
    def setUp(self):
        from dft_agent.console.desktop import Desktop, new_root

        self.errors = []
        self.root = new_root()
        self.root.report_callback_exception = lambda cls, err, tb: self.errors.append(err)
        self.addCleanup(self.root.destroy)
        self.app = Desktop(self.root, Workspace(Source(example="ssn")))
        self.root.geometry("900x620+0+0")
        self.root.update()
        self.root.focus_force()

    def tearDown(self):
        if hasattr(self, "root"):
            self.root.update()
            self.assertFalse(self.errors, self.errors)

    def test_directory_picker_only_opens_explicitly_and_returns_without_evidence(self):
        a = self.app
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            (folder / "drc.log").write_text("// Warning: Rule C27 violation occurs 3\n")
            (folder / "bad.dft.json").write_text("not a profile")
            a.load(Workspace(Source(root=folder)))
            self.root.update()
            self.assertEqual(a.export_btn["state"], "disabled")
            self.assertEqual(a.inspect_btn["text"], "打开所选文件")
            self.assertFalse(a.chart.find_withtag("stage"))
            self.assertIn("当前目录", a.notes.get("1.0", "end"))
            self.assertEqual(a.project.get(), a.board.title)
            a.activate()
            self.assertTrue(a.board.browsing)
            self.assertTrue(a.status.get())
            a.go("overview", "drc.log")
            a.activate()
            self.root.update()
            self.assertEqual(a.board.scene["origin"], "unbound-log")
            self.assertIn("C27 结构风险", a.notes.get("1.0", "end"))
            a.home_btn.invoke()
            self.root.update()
            self.assertTrue(a.board.browsing)
            self.assertFalse(a.board.scene["facts"])
            self.assertEqual(a.board.directory, folder.resolve())

    def test_filter_cannot_open_an_invisible_file(self):
        a = self.app
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.log").write_text("// Error: license check")
            (folder / "b.log").write_text("test_coverage 80.0%")
            a.load(Workspace(Source(root=folder)))
            a.find.set("absent")
            self.root.update()
            self.assertEqual(a.inspect_btn["state"], "disabled")
            a.activate()
            self.assertTrue(a.board.browsing)
            a.find.set("b.log")
            self.root.update()
            self.assertEqual(a.board.selected, "b.log")
            self.assertEqual(a.inspect_btn["state"], "normal")
            a.inspect_btn.invoke()
            self.root.update()
            self.assertEqual(a.board.source.log, folder / "b.log")
            self.assertIn("80.0%", a.notes.get("1.0", "end"))
            self.assertNotIn("LICENSE", a.notes.get("1.0", "end"))

    def test_real_window_search_stage_click_and_keyboard(self):
        import tkinter as tk
        import tkinter.font as font

        a = self.app
        self.assertIsInstance(a.chart, tk.Canvas)
        self.assertEqual(a.tree.xview(), (0.0, 1.0))
        self.assertGreaterEqual(font.Font(family="DejaVu Sans", size=-16).measure("诊断拓扑"), 60)
        self.assertIn("C27", a.notes.get("1.0", "end"))
        self.assertEqual(len(a.chart.find_withtag("stage")), 15)
        a.query.set("实例 FIR_9 C27")
        a.search()
        self.root.update()
        self.assertFalse(a.board.current["evidence"])
        self.assertIn("范围待确认", a.notes.get("1.0", "end"))
        a.query.set("")
        a.search()
        self.root.update()
        x1, y1, x2, y2 = a.chart.bbox(a.chart.find_withtag("stage")[2])
        a.chart.event_generate("<Motion>", x=int((x1 + x2) / 2), y=int((y1 + y2) / 2))
        a.chart.event_generate("<Button-1>", x=int((x1 + x2) / 2), y=int((y1 + y2) / 2))
        self.root.update()
        self.assertEqual((a.board.view, a.board.selected), ("stages", "fir.scan"))
        a.activate()
        self.assertEqual(a.board.current["stage"], "fir.scan")
        a.tree.focus_set()
        self.root.update()
        self.root.event_generate("<KeyPress-7>")
        self.root.update()
        self.assertEqual(a.board.view, "architecture")
        self.assertGreaterEqual(len(a.chart.find_withtag("component")), 9)

    def test_draft_flow_diagram_follows_real_edges(self):
        from dft_agent.flow.draft import compile_design
        from dft_agent.flow.publish import publish
        from dft_agent.flow.report import bundle
        a = self.app
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"flow"
            doc,spec,scripts=compile_design(Path(td),dict(top="top",features=["scan"],faults=["stuck","transition"]))
            publish(path,bundle(doc,spec,scripts))
            a.load(Workspace(Source(project=str(path/"dft.project.json")),view="stages",select="gate.verify"))
            self.root.update()
            self.assertGreaterEqual(len(a.chart.find_withtag("flow_edge")),3)
            self.assertIn("门级检查",a.notes.get("1.0","end"))
            found = [hit for hit in a.plot.hits if hit[2]=="atpg.stuck"]
            self.assertEqual(len(found),1)
            (x1,y1,x2,y2),_,_=found[0]
            a.chart.event_generate("<Button-1>",x=int((x1+x2)/2),y=int((y1+y2)/2))
            self.root.update()
            self.assertEqual(a.board.selected,"atpg.stuck")
            self.assertIn("sim.stuck",a.notes.get("1.0","end"))

    def test_click_wave_zoom_and_reference(self):
        a = self.app
        a.go("wave", "clock")
        self.root.update()
        self.assertGreater(len(a.chart.find_withtag("observed")), 10)
        self.assertTrue(a.chart.find_withtag("ref"))
        self.assertTrue(a.chart.find_withtag("cursor"))
        self.assertEqual(a.board.cursor.time, 200)
        a.chart.event_generate("<Button-1>", x=a.chart.winfo_width() - 32, y=70)
        self.root.update()
        self.assertGreater(a.board.cursor.time, 300)
        a.wave_action("+")
        a.wave_action("v")
        self.root.update()
        self.assertLess(a.board.cursor.span, 335)
        self.assertFalse(a.chart.find_withtag("ref"))
        a.jump.set("210")
        a.seek()
        self.assertEqual(a.board.cursor.time, 210)
        a.jump.set("4000")
        a.seek()
        self.assertEqual(a.board.cursor.time, 210)
        self.assertTrue(a.status.get())

    def test_project_switch_and_export(self):
        a = self.app
        a.open_path("project", str(HERE / "examples/tam.json"))
        self.root.update()
        self.assertFalse(a.board.is_example)
        a.go("design", "top/FIR_2")
        self.root.update()
        self.assertIn("selection", a.notes.get("1.0", "end"))
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "review.json"
            a.save_path(out)
            self.assertTrue(out.is_file())
            a.save_path(out)
            self.assertIn("已存在", a.status.get())
        a.go("wave")
        self.root.update()
        self.assertFalse(a.chart.find_withtag("observed"))
        self.assertFalse(a.board.waves)
        self.assertIn("--wave", a.notes.get("1.0", "end"))

    def test_small_and_large_window_navigation_and_compare(self):
        a = self.app
        for size in ("900x620", "1420x940", "880x600"):
            self.root.geometry(size + "+0+0")
            for kind in ("flat", "stack", "hybrid", "ssn", "chiplet", "tam"):
                a.load(Workspace(Source(example=kind)))
                for view in VIEWS:
                    a.go(view)
                    self.root.update()
                    self.assertGreater(a.notes.winfo_height(), 45, (size, kind, view))
                    self.assertGreater(a.tree.winfo_height(), 100)
                    self.assertLessEqual(
                        a.tree.column("#0", "width") + a.tree.column("tag", "width"),
                        a.tree.winfo_width(),
                        (view, kind),
                    )
                    self.assertGreater(a.notes.winfo_width(), 360)
                    self.assertLessEqual(
                        a.notes.winfo_rootx() + a.notes.winfo_width(), self.root.winfo_width()
                    )
                    if view == "design":
                        self.assertTrue(a.chart.find_withtag("component"))
                    if view == "wave":
                        self.assertGreaterEqual(a.timebox.winfo_width(), 60)
                        self.assertGreaterEqual(a.controls.winfo_width(), a.controls.winfo_reqwidth())
                        self.assertFalse(a.plot.at(0, 0))
                        self.assertEqual(a.export_btn["state"], "disabled")
        a.go("tools", "atpg")
        a.pin()
        a.go("tools", "c27")
        self.root.update()
        self.assertEqual(a.board.pinned, "atpg")
        self.assertIn("ATPG", a.notes.get("1.0", "end"))
        self.assertIn("C27", a.notes.get("1.0", "end"))
