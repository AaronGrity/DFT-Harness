"""Authorization precedes project inventory, including hook calls from all three hosts."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dft_agent.advice.flow_assist import route
from dft_agent.cli import prompt


class PromptScope(unittest.TestCase):
    def test_no_project_io_or_project_fields_for_negation_ambiguity_or_mismatched_scope(self):
        questions = [
            "请勿读取当前工程，讲一下 scan_en。", "禁止对工程做任何读取，讨论 scan_en。",
            "当前项目 scan_en 选对了吗？严禁访问文件。", "不要去看项目文件，解释 scan_en。",
            "不要用本地项目，介绍 DFT flow。", "请勿自动检查这个项目的 scan_en。",
            "只为另一个工程 amber 的 scan_en 给建议。当前项目与 amber 无关，请不要代用它的材料。",
            "当前工程只核对第二个裸片 die_b 的 scan_en。", "核对当前项目 core_aux 的 scan_en。",
            "为工程旧版 old_rev 核对 scan_en。", "核对当前项目的 post_layout 阶段 scan_en。",
            "核对当前工程 v12 版本的 scan_en。", "只查本工程上个版本的 scan_en。",
            "核对本工程 die_b.rtl.logic 的 test_clock。", "请查本项目另一个实例的 scan_en。",
            "检查当前工程的 scan_en，模式为 mbist。", "当前工程 scan_en 的一般原理是什么？",
            "DFT flow", "请检查 scan_en。", "怎么搭建 DFT flow？",
            "Please do not look at project files. Describe scan_en.", "No file access for this project. Discuss scan enable.",
            "Without reading our project, check the DFT flow.", "Don't check scan_en in our design.",
            "Check scan_en in our design for instance X.", "Check this project's scan_en on another revision.",
            "Check the scan_en of our project beta.", "Check scan_en in our project, do NOT use its files.",
            "Check this project's scan_en, read no files.", "本项目的 scan_en 选对了吗？请勿\u200b读取工程。",
        ]
        with patch.object(prompt.flow_service, "preflight", side_effect=AssertionError("project access")) as lookup:
            for q in questions:
                with self.subTest(q=q):
                    answer = prompt.assist(SimpleNamespace(question=q, stage="rtl.drc", hook=False, emit_hook=None))
                    self.assertEqual(answer["kind"], "guidance")
                    self.assertNotIn("choices", answer)
                    self.assertNotIn("selected", answer)
                    self.assertNotIn("amber", str(answer))
            lookup.assert_not_called()

    def test_positive_local_intent_and_domain_wording(self):
        for q in ("现在请核对当前工程的 scan_en 映射。", "这个项目的扫描使能是否选对了？",
                  "根据本工程已有记录，测试时钟是否能到达负载？", "本工程 SE 脚 shift_go 的移位协议对得上吗？",
                  "帮忙规划这个项目的 DFT flow。", "当前工程 rtl.drc 的输入够了吗？",
                  "Can we prepare rtl.drc for this design?", "Is the selected scan enable consistent in our project?",
                  "核对本项目 scan_en_n 的有效极性。只做只读核对，不修改文件或运行 EDA，不引用书籍。"):
            self.assertEqual(route(q, "rtl.drc")["kind"], "plan", q)
        for q in ("检查数字 1687 能否被 7 整除。", "日历里 EDT 时间如何换成 UTC？"):
            self.assertEqual(route(q, "rtl.drc")["kind"], "unrelated", q)
