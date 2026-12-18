"""Conversation contracts at the same boundary used by SSH and desktop hosts."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from dft_agent.console.prompt import Conversation
from dft_agent.console.workspace import Source, Workspace
from dft_agent.flow.draft import compile_design
from dft_agent.flow.publish import publish
from dft_agent.flow.report import bundle

from tests.console.test_light_facts import report

DETAIL = report([(1, 2, 3), (2, 2, 4), (3, 5, 6)], expected=3)


class Prompt(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.path = self.root / "rtl 芯片.log"

    def open(self, q="", **kw):
        self.c = Conversation(Workspace(Source(**kw) if kw else Source(root=self.root), q))
        self.addCleanup(self.c.close)
        return "\n".join(self.c.start())

    def ask(self, s):
        return "\n".join(self.c.submit(s))

    def log(self, text=DETAIL):
        self.path.write_text(text)
        self.path.with_suffix(".exit").write_text("0")
        return self.path

    def test_same_name_and_changed_input(self):
        for name in ("A", "B", "C", "D"):
            (self.root / name).mkdir()
            (self.root / name / "native.log").write_text(DETAIL)
        start = self.open()
        self.assertNotIn("C4", start)
        self.assertNotIn("native.log", start)
        menu = self.ask("C4 先看哪里")
        for value in ("A/native.log", "B/native.log", "C/native.log"):
            self.assertIn(value, menu)
        self.assertNotIn("D/native.log", menu)
        self.assertNotIn("100.0%", menu)
        (self.root / "B/native.log").write_text("other")
        self.assertIn("变更", self.ask("2"))
        self.ask("换日志")
        self.assertIn("D/native.log", self.ask("筛选 D/"))
        result = self.ask("1")
        self.assertIn("3 / 3", result)
        self.assertIn("C4-3", result)
        self.assertNotIn("/top", result)

    def test_only_current_actions(self):
        answer = self.open("C4", log=self.log(DETAIL + report([(1, 1, 2)], "C3", 1)))
        self.assertIn("3 / 3", answer)
        self.assertNotIn("C3", answer)
        self.assertNotIn("C3", self.ask("看依据"))
        self.assertIn("C4-3", self.ask("第二组"))
        self.assertIn("C4", self.ask("返回"))
        self.ask("换日志")
        self.assertNotIn("C4-3", self.ask("第二组"))
        self.assertNotIn("C4-3", self.ask("2"))
        self.assertNotIn("C4-3", self.ask("依据"))

    def test_back_after_changing_sources_never_revives_old_evidence(self):
        self.open("C4", log=self.log())
        self.ask("看依据")
        self.path.write_text("replaced")
        self.assertIn("变更", self.ask("返回"))
        self.assertNotIn("C4-3", self.ask("返回"))
        self.assertNotIn("C4-3", self.ask("断开现场"))

    def test_delivery_bundle_change_blocks_history_before_refresh(self):
        from tests.owner.test_delivery import record, sample

        data = sample()
        job = record(data)
        path = self.root / "delivery.json"
        path.write_text(json.dumps(data))
        self.assertIn("REVIEW", self.open("handoff", bundle=path))
        self.ask("看依据")
        self.ask("帮助")
        job["source"]["exit"] = 1
        path.write_text(json.dumps(data))
        self.assertIn("变更", self.ask("返回"))
        self.assertNotIn("REVIEW", self.ask("handoff"))
        self.assertIn("HOLD", self.ask("刷新"))

    def test_delivery_reviewed_document_must_remain_current(self):
        import hashlib

        from tests.owner.test_delivery import item, record, sample

        data = sample(item(kind="document", domain="architecture", criteria={}))
        doc = self.root / "protocol.md"
        doc.write_text("spec A")
        record(data)["source"] = dict(
            kind="document",
            file=doc.name,
            by="lead",
            reason="checked",
            sha256=hashlib.sha256(doc.read_bytes()).hexdigest(),
            verdict="PASS",
        )
        path = self.root / "bundle.json"
        path.write_text(json.dumps(data))
        self.assertIn("REVIEW", self.open("handoff", bundle=path))
        doc.write_text("spec B")
        self.assertIn("变更", self.ask("handoff"))
        self.assertIn("NEED_EVIDENCE", self.ask("刷新"))

    def test_waiver_deadline_expires_without_a_bundle_edit(self):
        from unittest.mock import patch

        from tests.owner.test_owner_changes import exception_case

        path = self.root / "bundle.json"
        path.write_text(json.dumps(exception_case()))
        with patch("time.time", return_value=199):
            self.assertIn("RECOMMEND_WITH_EXCEPTION", self.open("handoff", bundle=path))
        with patch("time.time", return_value=200):
            self.assertNotIn("RECOMMEND_WITH_EXCEPTION", self.ask("handoff"))
            self.assertIn("HOLD", self.ask("刷新"))

    def test_native_run_rechecks_declared_documents_and_live_inputs(self):
        from tests.runs.test_run_binding import fixture

        project, run, script, rtl = fixture(self.root, register_script=True)
        attempt = run / "attempts/inspect/1-t"
        for path in (
            run / "published.json",
            run / "plan.json",
            script,
            rtl,
            attempt / "receipt.json",
            attempt / "manifest.json",
            attempt / "tool.log",
            attempt / "case/report.txt",
        ):
            with self.subTest(name=path.name):
                self.open("inspect", project=project, run_dir=run)
                self.assertIn("PASS", str(self.c.board.scene["stages"]))
                before = path.read_bytes()
                timestamp = path.stat().st_mtime_ns
                try:
                    path.write_bytes(b"changed")
                    self.assertIn("变更", self.ask("看依据"))
                    self.assertFalse(self.c.history)
                finally:
                    path.write_bytes(before)
                    os.utime(path, ns=(timestamp, timestamp))

    def test_same_receipt_bytes_reached_through_an_aliased_case_are_stale(self):
        from tests.runs.test_run_binding import fixture

        project, run, _, _ = fixture(self.root, register_script=True)
        self.open("inspect", project=project, run_dir=run)
        case = run / "attempts/inspect/1-t/case"
        moved = self.root / "previous-case"
        case.rename(moved)
        case.symlink_to(moved, target_is_directory=True)
        self.assertIn("变更", self.ask("inspect"))

    def test_missing_wave(self):
        self.open("C4", log=self.log())
        resp = self.ask("看波形")
        self.assertIn("没有绑定", resp)
        self.assertNotIn("ps", resp)
        self.assertNotIn("已定位", resp)
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_choose_explicit_path_and_refresh(self):
        self.log()
        self.open()
        self.ask("C4")
        self.assertIn("3 / 3", self.ask("打开 " + str(self.path)))
        self.path.unlink()
        self.assertIn("失败", self.ask("刷新"))
        self.assertNotIn("C4-3", self.ask("看依据"))
        self.assertNotIn("3 / 3", self.ask("C4"))

    def test_changed_project_root_alias_invalidates_previous_pass(self):
        from tests.runs.test_run_binding import fixture

        for source in ("argument", "profile", "nested"):
            with self.subTest(source=source):
                folder = self.root / source
                rev1, rev2 = folder / "v1", folder / "v2"
                rev1.mkdir(parents=True)
                rev2.mkdir()
                project, run, script, rtl = fixture(rev1, register_script=True)
                (rev2 / script.name).write_bytes(script.read_bytes())
                (rev2 / rtl.name).write_text("module core; /* next revision */ endmodule\n")
                current = folder / "current"
                current.symlink_to(rev1, target_is_directory=True)
                root = current
                if source == "profile":
                    path = Path(project)
                    profile = json.loads(path.read_text())
                    profile["root"] = "../current"
                    path.write_text(json.dumps(profile))
                    root = None
                if source == "nested":
                    root = folder / "selected"
                    root.symlink_to(current, target_is_directory=True)
                self.open("inspect", project=project, root=root, run_dir=run)
                self.assertIn("PASS", self.ask("阶段"))
                current.unlink()
                current.symlink_to(rev2, target_is_directory=True)
                self.assertIn("变更", self.ask("阶段"))
                self.assertNotIn("PASS", self.ask("返回"))
                self.ask("刷新")
                self.assertIn("UNVERIFIED", self.ask("阶段"))

    def test_stage_scope(self):
        doc, spec, scripts = compile_design(
            self.root,
            dict(top="chip", input="rtl", features=["edt", "occ", "atpg"], faults=["stuck", "transition"]),
        )
        p = self.root / "review"
        publish(p, bundle(doc, spec, scripts))
        start = self.open(project=str(p / "dft.project.json"))
        self.assertIn("rtl.drc", start)
        self.assertIn("待补", start)
        self.assertIn("atpg.transition", self.ask("Transition 覆盖率"))
        self.assertNotIn("%", self.ask("看依据"))
        self.assertIn("atpg.stuck", self.ask("atpg.stuck"))
        self.assertNotIn("atpg.transition", self.ask("看依据"))

    def test_simulation_and_conflicting_stage_questions(self):
        doc, spec, scripts = compile_design(
            self.root,
            dict(top="chip", input="scanned", faults=["stuck", "transition"]),
        )
        out = self.root / "draft"
        publish(out, bundle(doc, spec, scripts))
        self.open(project=str(out / "dft.project.json"))
        for q in ("sim.transition 失败原因", "sim TDF 失败原因", "转换故障仿真为什么失败"):
            with self.subTest(q=q):
                self.assertTrue(self.ask(q).startswith("sim.transition"))
                self.assertTrue(self.ask("看依据").startswith("sim.transition"))
                self.assertTrue(self.ask("relevant").startswith("sim.transition"))
                self.assertTrue(self.ask("返回").startswith("sim.transition"))
        for q in (
            "atpg.stuck 和 atpg.transition 覆盖率",
            "stuck 和 TDF 覆盖率",
            "atpg.stuck transition 覆盖率",
            "other.atpg.transition 覆盖率",
            "sim.unknown transition",
        ):
            with self.subTest(q=q):
                self.assertNotIn("流程草稿", self.ask(q))
                self.assertNotIn("流程草稿", self.ask("relevant"))
        self.assertTrue(self.ask("固定型覆盖率").startswith("atpg.stuck"))
        self.assertTrue(self.ask("TDF 覆盖率").startswith("atpg.transition"))

    def test_instance_boundaries_across_reused_designs(self):
        blocks = [
            dict(
                name="chiplet",
                role="die",
                input="scanned",
                instances=["cpu_0", "cpu_1"],
                faults=["stuck", "transition"],
            ),
            dict(name="io", role="bridge", input="rtl", instances=["io_a"], features=["mbist"]),
        ]
        links = [dict(id=f"pair{n}", **{"from": "io_a", "to": f"cpu_{n}"}) for n in range(2)]
        for kind in ("2.5d", "3d"):
            doc, spec, scripts = compile_design(
                self.root, dict(top="pkg", topology=kind, blocks=blocks, active=False, links=links)
            )
            out = self.root / kind
            publish(out, bundle(doc, spec, scripts))
            self.open(project=str(out / "dft.project.json"))
            for q in (
                "实例 io_a transition 覆盖率",
                "实例 cpu_9 transition 覆盖率",
                "实例 cpu_0 transition 覆盖率",
                "io transition 覆盖率",
                "cpu_0 和 cpu_1 transition",
                "实例=bad transition 覆盖率",
                "实例 9 transition 覆盖率",
                "实例不存在 transition 覆盖率",
                "stage=xxx transition",
                "io chiplet.atpg.transition 覆盖率",
                "design=other transition",
                "instance=io_a transition 覆盖率",
            ):
                with self.subTest(kind=kind, q=q):
                    self.assertNotIn("chiplet.atpg.transition", self.ask(q))
                    self.assertNotIn("chiplet.atpg.transition", self.ask("看依据"))
            for stage in ("retarget.cpu_0.transition", "sim.retarget.cpu_1.transition"):
                answer = self.ask(stage + " 失败原因")
                self.assertTrue(answer.startswith(stage), answer)
                self.assertIn("pkg/" + stage.split(".")[-2], answer)
                self.assertNotIn("chiplet.atpg.transition", self.ask("看依据"))
            answer = self.ask("实例 pkg/cpu_0 transition 重定向失败")
            self.assertTrue(answer.startswith("retarget.cpu_0.transition"), answer)
            self.assertNotIn("cpu_1", self.ask("看依据"))
            self.assertTrue(self.ask("instance=cpu_1 TDF 仿真").startswith("sim.retarget.cpu_1.transition"))
            self.assertTrue(self.ask("chiplet.atpg.transition 覆盖率").startswith("chiplet.atpg.transition"))

    def test_identity_words_do_not_choose_fault_or_operation(self):
        for kind in ("2.5d", "3d"):
            blocks = [
                dict(name="transition", role="die", input="scanned", instances=["tdf", "sim"],
                     faults=["stuck", "transition"]),
                dict(name="io", role="bridge", input="rtl", instances=["io_a"], features=["mbist"]),
            ]
            links = [dict(id=f"pair{n}", **{"from": "io_a", "to": v}) for n, v in enumerate(("tdf", "sim"))]
            doc, spec, scripts = compile_design(
                self.root, dict(top="pkg", topology=kind, blocks=blocks, active=False, links=links)
            )
            out = self.root / kind
            publish(out, bundle(doc, spec, scripts))
            self.open(project=str(out / "dft.project.json"))
            for query, base in (
                ("实例 tdf 重定向", "retarget.tdf"),
                ("实例 pkg/tdf 重定向", "retarget.tdf"),
                ("实例 sim 重定向", "retarget.sim"),
                ("设计=transition 覆盖率", "transition.atpg"),
                ("裸片 transition 覆盖率", "transition.atpg"),
            ):
                with self.subTest(kind=kind, query=query):
                    page = self.ask(query)
                    self.assertTrue(page.startswith(base + ".stuck"), page)
                    self.assertIn(base + ".transition", page)
                    self.assertNotIn("流程草稿", page)
            for query, stage in (
                ("实例 tdf stuck 重定向", "retarget.tdf.stuck"),
                ("实例 pkg/tdf stuck 重定向", "retarget.tdf.stuck"),
                ("实例 sim stuck 重定向", "retarget.sim.stuck"),
                ("设计=transition stuck 覆盖率", "transition.atpg.stuck"),
                ("设计 transition transition 覆盖率", "transition.atpg.transition"),
            ):
                with self.subTest(kind=kind, query=query):
                    page = self.ask(query)
                    self.assertTrue(page.startswith(stage), page)
                    self.assertIn("流程草稿", page)
                    self.assertTrue(self.ask("看依据").startswith(stage))
            for query in ("sim.retarget.tdf.transition unk.atpg.transition", "裸片 other transition 覆盖率"):
                self.assertNotIn("流程草稿", self.ask(query))

    def test_log_coverage_requires_matching_identity_and_mode(self):
        log = self.log(
            "// command: set_current_design chip\n// command: set_current_mode modeA\n"
            "// command: import_scan_mode scanA\n// command: set_fault_type stuck\n"
            "(total)\ntest_coverage 98.01%\n"
        )
        self.open(log=log)
        for query in (
            "design=bad stuck 覆盖率", "裸片 bad stuck 覆盖率", "模式 modeB stuck 覆盖率",
            "模式=modeB stuck 覆盖率", "scan_mode=bad stuck 覆盖率", "实例 i0 stuck 覆盖率",
            "stage=9 stuck 覆盖率", "atpg.stuck 覆盖率", "设计=bad atpg.stuck",
            "atpg.stuck other.atpg.stuck", "job=other stuck 覆盖率", "模式 bad stuck",
        ):
            with self.subTest(query=query):
                for key in (query, "看依据", "total", "relevant", "看依据"):
                    self.assertNotIn("98.01%", self.ask(key), key)
        for query in ("design=chip 模式 modeA stuck 覆盖率", "scan_mode=scanA stuck 覆盖率"):
            self.assertIn("98.01%", self.ask(query))
            proof = self.ask("看依据")
            for field in ("98.01%", "chip", "modeA", "scanA"):
                self.assertIn(field, proof)

    def test_new_design(self):
        self.open()
        self.assertIn("顶层", self.ask("搭建 Flow，MBIST EDT"))
        self.assertIn("RTL", self.ask("chip_core"))
        reply = self.ask("rtl")
        self.assertIn("chip_core", reply)
        self.assertIn("MBIST", reply)
        self.assertIn("EDT", reply)
        self.assertIn("dft flow build", self.ask("怎么生成"))
        self.assertFalse(list(self.root.iterdir()))

    def test_full_top_and_input_tokens_are_required_before_flow_preview(self):
        for text in (
            "top=" + "n" * 49 + " rtl",
            "top=cpu0 top=cpu1 rtl",
            "顶层名为cpu0 TOP=CPU0 rtl",
            "top=core.invalid rtl",
            "top=core/other rtl",
            "top=core-1 rtl",
            "top=core$tail rtl",
            "top=core中文 rtl",
            "top=9chip rtl",
            "top=cpu0 rtl scanned",
            "top=cpu0 input=rtl input=synthesized",
            "top=cpu0 input=rtl_bad",
        ):
            with self.subTest(text=text):
                self.open()
                answer = self.ask("规划 Flow " + text + " EDT")
                self.assertNotIn("仅预览", answer)
                self.assertRegex(answer, "冲突|有效|完整|支持")
                self.assertNotIn("dft flow build", self.ask("生成命令"))

    def test_inline_name_round_trip_and_no_implicit_feature(self):
        import shlex

        for top in ("_x" + "N" * 46, "chip_core", "MBIST", "rtl", "TOP"):
            with self.subTest(top=top):
                self.open()
                answer = self.ask(f"规划 Flow 顶层名为{top}，top={top}，input=RTL，rtl，EDT")
                self.assertIn(top + "  /  RTL", answer)
                command = shlex.split(self.c.submit("生成命令")[-1])
                self.assertEqual(command[:7], ["dft", "flow", "build", "--top", top, "--input", "rtl"])
                query = command[command.index("-q") + 1]
                self.assertIn("EDT", query)
                self.assertNotIn("MBIST", query)
        self.assertFalse(list(self.root.iterdir()))

    def test_late_declaration_cannot_change_a_staged_answer(self):
        self.open()
        self.ask("规划 Flow")
        self.ask("core0")
        self.ask("rtl")
        self.assertIn("冲突", self.ask("top=core1 EDT"))
        self.assertNotIn("dft flow build", self.ask("生成命令"))
        self.ask("规划 Flow top=ok rtl EDT")
        self.assertIn("--top ok ", self.ask("生成命令"))

    def test_invalid_plan_can_be_corrected_without_opening_a_file(self):
        self.open()
        self.ask("规划 Flow top=first top=second rtl EDT")
        refused = self.ask("生成命令")
        self.assertNotIn("打开", refused)
        self.assertNotIn("--top", refused)
        self.assertIn("仅预览", self.ask("规划 Flow top=correct rtl EDT"))
        self.assertIn("--top correct ", self.ask("生成命令"))
        self.ask("选文件")
        self.assertIn("仅预览", self.ask("规划 Flow top=other rtl EDT"))

    def test_separate_scopes_and_manual_representative(self):
        self.open("C4", log=self.log(DETAIL + report([(1, 9, 4)], expected=1)))
        out = self.ask("2")
        self.assertIn("1 / 1", out)
        manual = self.ask("去 Tessent")
        self.assertIn("C4-1", manual)
        self.assertNotIn("C4-3", manual)
        self.assertNotIn("dft_focus", manual)
        self.assertNotIn("/top", manual)
        self.assertIn("/top/gate", self.ask("展开路径"))

    def test_log_starts_with_most_frequent_details_and_keeps_reports_separate(self):
        a = report([(1, 2, 3)], "C3", 1)
        start = self.open(log=self.log(a + DETAIL + DETAIL))
        self.assertIn("已见明细", start)
        self.assertIn("C4 6", start)
        self.assertIn("1 C4    2 C3", start)
        self.assertIn("2 份 C4", self.ask("1"))

    def test_single_exit_warning_when_receipt_present_or_missing(self):
        p = self.log("Segmentation fault\n")
        p.with_suffix(".exit").write_text("139")
        failed = self.open("为什么失败", log=p)
        self.assertEqual(failed.count("139"), 1)
        self.assertEqual(failed.count("崩溃"), 1)
        self.assertIn("CRASH", failed)
        self.assertIn("L1", self.ask("看依据"))
        p.with_suffix(".exit").unlink()
        failed = self.open("为什么失败", log=p)
        self.assertNotIn("None", failed)
        self.assertIn("缺少同名 .exit", failed)
        failed = self.open("C4", log=p)
        self.assertIn("异常", failed)

    def test_direct_target_retains_exit_and_ignore_warnings(self):
        p = self.log("// command: set_drc_handling C4 ignore\n" + DETAIL)
        p.with_suffix(".exit").write_text("139")
        for q in ("C4-2", "C4@7"):
            with self.subTest(q=q):
                answer = self.open(q, log=p)
                self.assertIn("C4-2", answer)
                self.assertIn("139", answer)
                self.assertIn("忽略", answer)
                self.assertIn("139", self.ask("展开路径"))
        p.with_suffix(".exit").unlink()
        self.assertIn("缺", self.open("C4-1", log=p))

    def test_latest_check_with_missing_details_is_visible(self):
        for ending in ("// command: report_drc_rules C4 -verbose\n", ""):
            with self.subTest(ending=ending):
                p = self.log(
                    "// command: set_current_mode mode_A\n"
                    + DETAIL
                    + "// command: set_current_mode mode_B\n// command: check_design_rules\n"
                    + "// There were 17 clock rule C4 fails (test).\n"
                    + ending
                )
                answer = self.open("C4", log=p)
                self.assertNotIn("100.0%", answer)
                self.assertIn("mode_B", answer)
                self.assertIn("17", answer)
                absent = self.ask("2")
                self.assertIn("17", absent)
                self.assertIn("明细", absent)
                self.assertNotIn("C4-1", self.ask("去 Tessent"))
                self.ask("C4")
                prior = self.ask("1")
                self.assertIn("mode_A", prior)
                self.assertIn("3 / 3", prior)

    def test_occurrence_choice_stays_with_paged_report(self):
        p = self.log(DETAIL * 3)
        self.open("C4-2", log=p)
        last = self.ask("下一页")
        picked = self.ask("1")
        self.assertIn("C4-2", picked)
        self.assertIn("报错端 L24", picked)
        self.assertIn("报错端 L24", self.ask("去 Tessent"))
        self.assertEqual(picked, self.ask("返回"))
        self.assertEqual(last, self.ask("返回"))
        self.assertEqual(picked, self.ask("1"))

    def test_active_mode_preserved_across_common_scan_mode_and_truncation(self):
        def mode(name):
            return f"// command: set_current_mode {name}\n// command: import_scan_mode shared\n"

        p = self.log(mode("atpg_A") + DETAIL + mode("atpg_B") + report([], expected=0))
        answer = self.open("C4", log=p)
        for name in ("atpg_A", "atpg_B", "shared"):
            self.assertIn(name, answer)
        self.assertIn("汇总 0 项", self.ask("2"))
        self.assertNotIn("%", self.ask("看依据"))
        p = self.log(mode("atpg_A") + DETAIL + mode("atpg_B") + "// command: check_design_rules\n")
        self.assertIn("后续", self.open("C4", log=p))

    def test_clock_history_limit_does_not_promote_old_detail(self):
        p = self.log(DETAIL + report([], expected=2) * 520)
        answer = self.open("C4-1", log=p)
        self.assertIn("上限", answer)
        self.assertNotIn("报错端", answer)

    def test_zero_is_distinct_from_absent_fault_count(self):
        body = "test_coverage 86.25% 92.00%\nfault_coverage 81.25% 86.67%\n"
        header = "(total) (total relevant)\n"
        self.open(log=self.log(header + "FU (full) 0 111\n" + body))
        for text in (self.ask("覆盖率"), self.ask("看依据"), str(self.c.board.scene["facts"])):
            self.assertIn("total 故障数为 0", text)
            self.assertNotIn("86.25", text)
            self.assertNotIn("81.25", text)
            self.assertIn("92.0", text)
        self.assertNotIn("%", self.ask("total 覆盖率"))
        self.open(log=self.log(header + body))
        self.assertIn("86.25%", self.ask("total 覆盖率"))

    def test_specific_scope_cannot_fall_back_or_mix_columns(self):
        start = "// command: set_fault_type transition\n(total) (total relevant)\n"
        self.open(log=self.log(start + "test_coverage 86.25% 92.00%\nfault_coverage 81.25% 86.67%\n"))
        for q in ("relevant", "Transition relevant 覆盖率"):
            answer = self.ask(q)
            self.assertIn("92.00%", answer)
            self.assertNotIn("86.25%", answer)
        self.assertNotIn("92.00%", self.ask("total"))
        self.open(log=self.log("// command: set_fault_type stuck\n(total)\ntest_coverage 94.25%\n"))
        absent = self.ask("relevant")
        self.assertNotIn("94.25%", absent)
        self.assertIn("缺少 relevant", absent)

    def test_denominator_proof_is_the_same_filtered_measurement(self):
        header = "// command: set_fault_type stuck\n(total) (total relevant)\n"
        p = self.log(header + "test_coverage 125.47% 99.20%\nfault_coverage 102% 98.11%\n")
        answer = self.open("Stuck-at 覆盖率", log=p)
        for page in (answer, self.ask("看依据"), self.ask("total"), self.ask("看依据")):
            self.assertIn("超出", page)
            self.assertNotIn("125.47%", page)
            self.assertNotIn("102.00%", page)
        self.assertIn("99.20%", self.ask("relevant"))
        proof = self.ask("看依据")
        for field in ("L3", "L4", "relevant", "99.20%", "98.11%", "log#"):
            self.assertIn(field, proof)
        self.assertNotIn("超出", proof)
        for q in ("stuck 和 transition 覆盖率", "TDF 覆盖率"):
            self.assertNotIn("99.20%", self.ask(q))

    def test_proof_cannot_restore_the_other_denominator(self):
        p = self.log(
            "// command: set_fault_type stuck\n(total) (total relevant)\n"
            "test_coverage 91% 97%\nfault_coverage 90% 96%\n"
        )
        self.open("Stuck-at 覆盖率", log=p)
        for q, expected, other in (("relevant", "97.00%", "91."), ("total", "91.00%", "97.")):
            self.assertIn(expected, self.ask(q))
            proof = self.ask("1")
            self.assertIn(expected, proof)
            self.assertIn("L3", proof)
            self.assertNotIn(other, proof)

    def test_c27_avoids_repeating_evidence_in_the_recommendation(self):
        block = """// command: import_scan_mode int
// command: check_design_rules
// command: report_drc_rules C27 -verbose
// Warning: Internal pin '/g/Y' (22) may generate a glitch that propagates to reset ports of 2 sequential elements
//   '/left/reg/' (11)
//   '/right/reg/' (12)
//   The glitch point is driven by 1 gate:
//   '/driver/' (13) (C27-1)
"""
        p = self.log("// command: set_current_design chip\n" + block + block.replace("mode int", "mode ext"))
        answer = self.open("C27 是不是实际毛刺？", log=p)
        self.assertEqual(answer.count("2 个共同负载"), 1)
        self.assertIn("无法证明", answer)
        self.assertIn("时钟", answer)

    def test_log_status_and_coverage(self):
        log = self.log(
            "// command: set_current_design chip\n(total) (total relevant)\n"
            "test_coverage 86.25% 92.00%\nfault_coverage 81.25% 86.67%\n" + DETAIL
        )
        self.open(log=log)
        self.assertIn("86.25%", self.ask("ATPG 覆盖率"))
        self.assertIn("92.00%", self.ask("relevant"))
        log.with_suffix(".exit").write_text("139")
        failed = self.open("C4", log=log)
        self.assertIn("139", failed)
        self.assertIn("139", self.ask("为什么失败"))
        self.assertNotIn("已通过", failed)

    def test_detached_wave_and_no_scope_leak(self):
        self.open(example="ssn")
        self.assertIn("示例", self.ask("看波形"))
        self.ask("换日志")
        self.assertNotIn("示例", self.ask("看波形"))
        self.assertNotIn("ps", self.ask("波形"))

    def test_raw_pin_identity_not_exported_by_default(self):
        w = Workspace(Source(log=self.log()), "C4")
        self.assertNotIn("/top/gate", json.dumps(w.scene, ensure_ascii=False))
        self.assertNotIn("/top/gate", json.dumps(w.review(), ensure_ascii=False))
        self.assertEqual(w.local["log"]["drc_findings"][2]["occurrence"], 3)

    def test_coverage_does_not_relabel_the_wrong_fault_model(self):
        p = self.log(
            "// command: set_fault_type stuck\n(total)\ntest_coverage 94.25%\nfault_coverage 95.57%\n"
        )
        self.open(log=p)
        wrong = self.ask("Transition 覆盖率")
        self.assertNotIn("94.25%", wrong)
        self.assertIn("stuck", wrong)
        self.assertIn("94.25%", self.ask("Stuck-at 覆盖率"))

    def test_wrong_fault_model_with_only_transition_coverage(self):
        log = self.log("// command: set_fault_type transition\n(total)\ntest_coverage 88.50%\n")
        self.open(log=log)
        wrong = self.ask("Stuck-at 覆盖率")
        self.assertNotIn("88.50%", wrong)
        self.assertIn("transition", wrong.lower())
        self.assertIn("88.50%", self.ask("Transition 覆盖率"))

    def test_model_specific_request_needs_a_model_even_on_standalone_log(self):
        self.open(log=self.log("(total)\ntest_coverage 90%\n"))
        self.assertNotIn("90.00%", self.ask("TDF 覆盖率"))
        self.assertIn("90.00%", self.ask("覆盖率"))
        self.assertIn("未确认", self.ask("覆盖率"))

    def test_requested_occurrence_cannot_silently_fall_back_to_the_first(self):
        self.open("C4", log=self.log())
        self.assertIn("C4-2", self.ask("去 Tessent 看 C4-2"))
        self.assertNotIn("C4-1", self.ask("C4-208"))
        self.assertIn("未找到", self.ask("C4-208"))
        self.ask("C4")
        self.assertIn("C4-3", self.ask("去 Tessent 看第三个违规点"))
        self.assertNotIn("dft_focus", self.ask("查看定位"))

    def test_stage_follow_up_and_ambiguity(self):
        doc, spec, scripts = compile_design(
            self.root, dict(top="chip", input="rtl", features=["edt", "atpg"], faults=["stuck", "transition"])
        )
        project = self.root / "draft"
        publish(project, bundle(doc, spec, scripts))
        self.open(project=str(project / "dft.project.json"))
        self.ask("Transition覆盖率")
        self.assertIn("atpg.transition", self.ask("relevant"))
        self.assertIn("atpg.stuck", self.ask("stuck coverage"))
        self.assertIn("atpg.stuck", self.ask("看依据"))
        self.assertIn("atpg.stuck", self.ask("relevant"))

    def test_filtered_picker_does_not_consume_hidden_digits(self):
        self.log()
        self.open()
        self.ask("C4")
        self.ask("/help")
        self.assertNotIn("3 / 3", self.ask("1"))
        self.ask("换日志")
        self.assertIn("3 / 3", self.ask("1"))

    def test_selected_log_keeps_distinguishing_die_directories(self):
        for die in ("A", "B"):
            folder = self.root / die / "log"
            folder.mkdir(parents=True)
            (folder / "native.log").write_text(DETAIL)
        self.open()
        self.ask("C4")
        self.assertIn("A/log/native.log", self.ask("1"))
        self.ask("换日志")
        self.assertIn("B/log/native.log", self.ask("2"))

    def test_manual_duplicate_occurrences_offer_distinct_lines(self):
        self.open("C4", log=self.log(report([(1, 1, 4), (1, 2, 8)], expected=2)))
        options = self.ask("去 Tessent")
        self.assertIn("C4-1 L4", options)
        self.assertIn("C4-1 L6", options)
        self.assertIn("报错端 L6", self.ask("2"))

    def test_report_pager_restores_its_actual_offset(self):
        self.open("C4", log=self.log(DETAIL * 5))
        second = self.ask("下一页")
        self.ask("返回")
        self.assertEqual(self.ask("下一页"), second)

    def test_failed_open_hides_picker_actions(self):
        self.log()
        self.open()
        self.ask("C4")
        self.ask("打开 不存在.log")
        self.assertNotIn("3 / 3", self.ask("1"))
        self.ask("换日志")
        self.assertIn("3 / 3", self.ask("1"))

    def test_refresh_rejects_a_replaced_log_or_receipt_link(self):
        path = self.log()
        self.open("C4", log=path)
        other = self.root / "other"
        other.write_text(report([(1, 1, 1)], expected=1))
        path.unlink()
        path.symlink_to(other)
        self.assertIn("变更", self.ask("看依据"))
        self.assertIn("失败", self.ask("刷新"))
        self.assertNotIn("1 / 1", self.ask("C4"))
        path.unlink()
        self.log()
        self.assertIn("3 / 3", self.ask("刷新"))
        receipt = path.with_suffix(".exit")
        receipt.unlink()
        other.write_text("0")
        receipt.symlink_to(other)
        self.assertIn("失败", self.ask("刷新"))
        self.assertNotIn("3 / 3", self.ask("C4"))

    def test_direct_open_enforces_log_and_receipt_file_types(self):
        folder = self.root / "sub"
        folder.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(folder, target_is_directory=True)
        (folder / "native.log").write_text(DETAIL)
        path = self.log()
        receipt = path.with_suffix(".exit")
        valid = self.root / "value"
        valid.write_text("0")
        for mode in ("linked_parent", "linked_receipt", "oversize_receipt", "fifo_receipt"):
            with self.subTest(mode=mode):
                self.open()
                self.ask("C4")
                receipt.unlink(missing_ok=True)
                target = path
                if mode == "linked_parent":
                    target = alias / "native.log"
                elif mode == "linked_receipt":
                    receipt.symlink_to(valid)
                elif mode == "oversize_receipt":
                    receipt.write_text("0" + " " * 200)
                else:
                    os.mkfifo(receipt)
                # Never block this test suite if a regression opens the FIFO.
                from unittest.mock import patch

                original = Path.read_text

                def bounded(file, *args, **kwargs):
                    if file == receipt and file.is_fifo():
                        raise AssertionError("attempted blocking read")
                    return original(file, *args, **kwargs)

                with patch.object(Path, "read_text", bounded):
                    result = self.ask("打开 " + str(target))
                self.assertNotIn("已选择", result)
                self.assertNotIn("3 / 3", result)

    def test_switch_to_full_cannot_reuse_stale_log(self):
        path = self.log()
        self.open("C4", log=path)
        path.write_text("replacement")
        self.assertIn("变更", self.ask("完整工作台"))
        self.assertFalse(self.c.full)

    def test_more_than_two_reports(self):
        self.open("C4", log=self.log(DETAIL * 2 + report([(1, 1, 1)], expected=1)))
        self.ask("下一页")
        self.assertIn("1 / 1", self.ask("1"))
        self.ask("返回")
        self.assertNotIn("L23", self.ask("第二组"))
