import tempfile
import unittest
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dft_agent.cli.knowledge import command
from dft_agent.core.resources import HOME


CARD = '''---
id: cli.draft-card
title: Draft Card
domain: debug
topic: waveform-playbook
versions: 2026.1
design_types: flat
evidence: authored-engineering-note
status: {status}
---
## Candidate causes
clock
## First checks
reset
## How to falsify each candidate
isolate
## Evidence that remains insufficient
missing waveform
## Recheck and stop conditions
stop
'''


class KnowledgeCLI(unittest.TestCase):
    def test_check_and_list_return_metadata_without_bodies(self):
        checked = command(SimpleNamespace(operation="check", docs=None, include_draft=False,
                                          include_deprecated=False))
        self.assertTrue(checked["ok"])
        self.assertGreaterEqual(checked["counts"]["reviewed"], 21)
        listed = command(SimpleNamespace(operation="list", docs=None, include_draft=False,
                                         include_deprecated=False))
        self.assertTrue(listed["cards"])
        self.assertNotIn("body", listed["cards"][0])
        self.assertEqual({card["status"] for card in listed["cards"]}, {"reviewed"})

    def test_search_reports_gap_and_honors_draft_visibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = root / "skills/tessent-dft-assistant/references"
            refs.mkdir(parents=True)
            (refs / "draft.md").write_text(CARD.format(status="draft"), encoding="utf-8")
            base = dict(operation="search", docs=refs, include_draft=False, include_deprecated=False,
                        query="Draft Card")
            local = root / "local.txt"
            local.write_text("local manual evidence", encoding="utf-8")
            with patch("dft_agent.cli.knowledge.ASSETS", root), patch(
                "dft_agent.advice.reference.SKILL", root / "skills/tessent-dft-assistant"
            ):
                base["docs"] = None
                self.assertEqual(command(SimpleNamespace(**base))["hits"], [])
                base["include_draft"] = True
                self.assertEqual(command(SimpleNamespace(**base))["hits"][0]["status"], "draft")
            gap = command(SimpleNamespace(operation="search", docs=local, include_draft=False,
                                          include_deprecated=False, query="qzv-987654321"))
            self.assertEqual(gap["hits"], [])
            self.assertTrue(gap["knowledge_gap"])

    def test_check_reports_invalid_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "broken.md").write_text("---\nid: broken\n", encoding="utf-8")
            result = command(SimpleNamespace(operation="check", docs=root, include_draft=False,
                                             include_deprecated=False))
            self.assertFalse(result["ok"])
            self.assertTrue(result["errors"])

    def test_public_launcher_exposes_all_knowledge_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            for operation, extra in (("check", []), ("list", []), ("search", ["qzv-987654321"])):
                proc = subprocess.run(
                    [sys.executable, "-B", str(HOME / "agent.py"), "knowledge", operation, *extra],
                    cwd=tmp, capture_output=True, text=True, timeout=20,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                payload = json.loads(proc.stdout)
                if operation == "search":
                    self.assertTrue(payload["knowledge_gap"])

    def test_zipapp_check_reports_malformed_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "bad.pyz"
            with zipfile.ZipFile(archive, "w") as app:
                app.writestr("skills/tessent-dft-assistant/references/index.md", "# pack\n")
                app.writestr("skills/tessent-dft-assistant/references/broken.md", "---\nid: broken\n")
            with zipfile.ZipFile(archive) as app, patch("dft_agent.cli.knowledge.ASSETS", zipfile.Path(app)), patch(
                "dft_agent.advice.reference.SKILL", zipfile.Path(app) / "skills/tessent-dft-assistant"
            ):
                result = command(SimpleNamespace(operation="check", docs=None,
                                                 include_draft=False, include_deprecated=False))
            self.assertFalse(result["ok"])
            self.assertTrue(result["errors"])
