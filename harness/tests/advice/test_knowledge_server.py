"""The unbound server is useful before any project or disclosure exists."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from dft_agent.core.resources import HOME
from tests.advice.test_host_setup import messages, read_value


class KnowledgeServer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.server = {"command": sys.executable, "args": ["-EsB", HOME / "agent.py", "mcp-knowledge"]}

    def test_only_reviewed_builtin_cards_and_no_project_access(self):
        (self.cwd / "dft.project.json").write_text("invalid project")
        (self.cwd / "report.md").write_text("debug.drc.playbook PRIVATE_REPORT")
        names, replies = messages(
            self.server, self.cwd,
            ("dft_capabilities", {}),
            ("dft_lookup", {"query": "debug.drc.playbook"}),
            ("dft_lookup", {"query": "qzv-987654321"}),
            ("dft_lookup", {"query": "C4"}),
            ("dft_plan", {}),
            ("dft_debug", {}),
            ("dft_lookup", {"query": "DRC", "docs": "report.md"}),
            ("dft_lookup", {"query": "z" * 601}),
        )
        self.assertEqual(sorted(names), ["dft_capabilities", "dft_lookup"])
        panel = read_value(replies[0])
        self.assertEqual(panel["scope"], "knowledge")
        self.assertEqual(sorted(panel["tools"]), sorted(names))
        self.assertFalse(panel["safety"]["execution_authorized"] or panel["safety"]["signoff_granted"])
        hit = read_value(replies[1])
        self.assertFalse(hit["knowledge_gap"])
        self.assertEqual(hit["hits"][0]["id"], "debug.drc.playbook")
        self.assertEqual(read_value(replies[2]), {"hits": [], "knowledge_gap": True})
        self.assertTrue(read_value(replies[3])["hits"])
        for row in read_value(replies[3])["hits"]:
            self.assertEqual((row["origin"], row["status"]), ("builtin", "reviewed"))
        for reply in replies[4:]:
            self.assertEqual(reply["error"]["code"], -32602)
        self.assertNotIn("PRIVATE_REPORT", str(replies))
        self.assertNotIn(str(self.cwd), str(replies))

    def test_rejects_paths_and_project_arguments_at_startup(self):
        for option in ("--docs", "--log", "--root", "-p", "--disclosure"):
            with self.subTest(option=option):
                p = subprocess.run(
                    [sys.executable, *self.server["args"], option, "private"], cwd=self.cwd,
                    input=b"", capture_output=True, timeout=10,
                )
                self.assertEqual(p.returncode, 2)
                self.assertNotIn(b"private", p.stderr)

    def test_aliases_rank_the_relevant_reviewed_card_in_natural_questions(self):
        queries = {
            "How do I investigate Tessent C4 clock load violations? Cite the knowledge cards "
            "and list the evidence I still need.": "debug.drc.playbook",
            "Tessent 报 C4 时钟负载违规，第一步查什么？": "debug.drc.playbook",
            "波形 X 怎么排查？": "debug.waveform.x-playbook",
            "unknown": "debug.waveform.x-playbook",
            "未知": "debug.waveform.x-playbook",
        }
        _, replies = messages(self.server, self.cwd, *(("dft_lookup", {"query": q}) for q in queries))
        for (question, expected), reply in zip(queries.items(), replies):
            with self.subTest(question=question):
                hits = read_value(reply)["hits"]
                self.assertTrue(hits)
                self.assertEqual(hits[0]["id"], expected)
                self.assertTrue(hits[0]["versions"])
