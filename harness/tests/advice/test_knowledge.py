import tempfile
import unittest
from pathlib import Path
from dft_agent.advice.knowledge import parse_card, validate_pack, discover_cards, pack_status

VALID_CARD = '''---
id: debug.x.first-unknown
title: First unknown
 domain: debug
topic: waveform-playbook
versions: 2025.4
design_types: flat, 3d
evidence: site-reviewed
status: reviewed
---
# First unknown
## Candidate causes
Clock issue
## First checks
Check clock
## How to falsify each candidate
Try again
## Evidence that remains insufficient
Need waveform
## Recheck and stop conditions
Stop when fixed
'''.replace(' domain:', 'domain:')

class KnowledgeTests(unittest.TestCase):
    def write_card(self, name, text):
        root = Path(self.tmp.name); path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text, encoding='utf-8'); return path
    def setUp(self): self.tmp = tempfile.TemporaryDirectory()
    def tearDown(self): self.tmp.cleanup()
    def test_parse_card_returns_metadata_and_sections(self):
        card = parse_card(self.write_card('good.md', VALID_CARD))
        self.assertEqual(card['id'], 'debug.x.first-unknown'); self.assertEqual(card['metadata']['versions'], ['2025.4']); self.assertIn('Candidate causes', card['sections'])
    def test_missing_metadata(self):
        with self.assertRaises(ValueError): parse_card(self.write_card('x.md', VALID_CARD.replace('title: First unknown\n', '')))
    def test_invalid_status_and_evidence(self):
        with self.assertRaises(ValueError): parse_card(self.write_card('x.md', VALID_CARD.replace('status: reviewed', 'status: nope')))
        with self.assertRaises(ValueError): parse_card(self.write_card('y.md', VALID_CARD.replace('evidence: site-reviewed', 'evidence: nope')))
    def test_malformed_header(self):
        with self.assertRaises(ValueError): parse_card(self.write_card('x.md', '---\nid: x\n'))
    def test_duplicate_ids_reported(self):
        self.write_card('a.md', VALID_CARD); self.write_card('b.md', VALID_CARD)
        result = validate_pack(Path(self.tmp.name)); self.assertFalse(result['ok']); self.assertTrue(any('duplicate id' in e for e in result['errors']))
    def test_source_validation_and_safe_text(self):
        with self.assertRaises(ValueError): parse_card(self.write_card('x.md', VALID_CARD), source='remote')
        self.assertEqual(parse_card(self.write_card('safe.md', VALID_CARD.replace('Clock issue', 'Clock issue is often caused by gating')), source='local')['source'], 'local')
        for value in ('password=secret123', 'Authorization: Bearer abc', 'INFO 2026-12-19 05:00:00 payload'):
            with self.assertRaises(ValueError): parse_card(self.write_card('unsafe.md', VALID_CARD + '\n' + value))
    def test_discovery_filters_recursively_and_include_draft(self):
        self.write_card('nested/reviewed.md', VALID_CARD)
        self.write_card('nested/draft.md', VALID_CARD.replace('status: reviewed', 'status: draft').replace('debug.x.first-unknown', 'debug.x.draft'))
        self.assertEqual(len(discover_cards(Path(self.tmp.name))), 1)
        self.assertEqual(len(validate_pack(Path(self.tmp.name))['cards']), 1)
        self.assertEqual(len(validate_pack(Path(self.tmp.name), include_draft=True)['cards']), 2)
    def test_empty_playbook_sections_fail_even_for_draft(self):
        card = VALID_CARD.replace('status: reviewed', 'status: draft').replace('Clock issue', '')
        path = self.write_card('empty.md', card)
        result = validate_pack(Path(self.tmp.name))
        self.assertFalse(result['ok']); self.assertTrue(any('Candidate causes' in error for error in result['errors']))
    def test_pack_status(self):
        self.write_card('reviewed.md', VALID_CARD)
        self.write_card('index.md', '---\npack_revision: 7\n---\n')
        status = pack_status(Path(self.tmp.name))
        self.assertTrue(status['ok']); self.assertEqual(status['card_count'], 1); self.assertEqual(status['reviewed_count'], 1); self.assertEqual(status['pack_revision'], '7')
    def test_legacy_markdown_is_ignored_by_card_validation(self):
        self.write_card('legacy.md', '## Legacy locator\nUse the manual index for the release-specific spelling.')
        result = validate_pack(Path(self.tmp.name))
        self.assertTrue(result['ok']); self.assertEqual(result['cards'], [])
