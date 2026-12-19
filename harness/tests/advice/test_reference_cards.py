import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dft_agent.advice.reference import lookup

CARD='''---\nid: tessent.drc.clock-load\ntitle: Clock Load\ndomain: drc\ntopic: clock\nversions: 2026.1\ndesign_types: 3d\nevidence: site-reviewed\nstatus: {status}\n---\n## Clock Load\nC4 时钟负载 clock load\n'''
class ReferenceCards(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); (self.root/'references/nested').mkdir(parents=True)
 def tearDown(self): self.tmp.cleanup()
 def test_recursive_metadata_aliases_and_draft(self):
  (self.root/'references/nested/card.md').write_text(CARD.format(status='reviewed'),encoding='utf8')
  draft = CARD.replace('tessent.drc.clock-load','tessent.drc.unique-draft')
  (self.root/'references/draft.md').write_text(draft.format(status='draft'),encoding='utf8')
  with patch('dft_agent.advice.reference.SKILL',self.root):
   hit=lookup('C4 时钟负载')[0]
   self.assertEqual(hit['id'],'tessent.drc.clock-load'); self.assertEqual(hit['status'],'reviewed'); self.assertIn('source',hit); self.assertIn('text',hit)
   self.assertEqual(lookup('clock load')[0]['id'],'tessent.drc.clock-load')
 def test_local_symlink_and_bounded_excerpt(self):
  local=self.root/'docs'; local.mkdir(); (local/'a.txt').write_text('needle '+'x'*1000)
  self.assertLessEqual(len(lookup('needle',local)[0]['text']),460)
  link=self.root/'link'; link.symlink_to(local, target_is_directory=True)
  with self.assertRaises(ValueError): lookup('needle',link)

class ContractTests(ReferenceCards):
 def _cards(self):
  (self.root/'references/nested/card.md').write_text(CARD.format(status='reviewed'),encoding='utf8')
  draft = CARD.replace('tessent.drc.clock-load','tessent.drc.unique-draft')
  (self.root/'references/draft.md').write_text(draft.format(status='draft'),encoding='utf8')
  (self.root/'references/nested/other.md').write_text(CARD.replace('clock-load','other').replace('Clock Load','Other Topic').format(status='reviewed'),encoding='utf8')
 def test_draft_filter_and_all_fields(self):
  self._cards()
  with patch('dft_agent.advice.reference.SKILL',self.root):
   hit=lookup('C4 时钟负载')[0]
  self.assertEqual(hit['id'],'tessent.drc.clock-load'); self.assertEqual(hit['status'],'reviewed')
  for key in ('origin','source','line','page','title','text','domain','topic','versions','design_types','evidence'): self.assertIn(key,hit)
  with patch('dft_agent.advice.reference.SKILL', self.root):
   self.assertEqual(lookup('C4 时钟负载')[0]['id'], 'tessent.drc.clock-load')
   self.assertFalse(lookup('unique-draft'))
 def test_bidirectional_alias_and_stable_source_order(self):
  self._cards()
  with patch('dft_agent.advice.reference.SKILL',self.root):
   self.assertEqual(lookup('时钟负载')[0]['id'], 'tessent.drc.clock-load')
   first=lookup('clock')[0]['source']; second=lookup('clock')[0]['source']
  self.assertEqual(first,second)
 def test_exact_title_beats_body(self):
  self._cards()
  with patch('dft_agent.advice.reference.SKILL',self.root): self.assertEqual(lookup('Clock Load')[0]['title'],'Clock Load')

class AliasGroupTests(ReferenceCards):
 def test_chinese_queries_match_english_canonical_terms(self):
  card = CARD.replace('C4 时钟负载 clock load', 'DRC C4 ATPG OCC EDT MBIST IJTAG ICL SSN unknown first miscompare')
  (self.root/'references/english.md').write_text(card.format(status='reviewed'),encoding='utf8')
  queries = ('设计规则检查','自动测试图样生成','片上时钟控制','嵌入式确定性测试','存储器内建自测','集成芯片内置测试访问','扫描串行网络','未知','首个错配')
  with patch('dft_agent.advice.reference.SKILL', self.root):
   for query in queries:
    self.assertTrue(lookup(query), query)

class ZipPathRegression(unittest.TestCase):
 def test_zip_cards_and_legacy(self):
  import zipfile
  with tempfile.TemporaryDirectory() as td:
   zp=Path(td)/'pack.zip'
   with zipfile.ZipFile(zp,'w') as z:
    z.writestr('references/reviewed.md', CARD.format(status='reviewed'))
    z.writestr('references/draft.md', CARD.replace('clock-load','zip-draft').format(status='draft'))
    z.writestr('references/bad.md', '---\nid: bad\n')
    z.writestr('references/legacy.md', '## Legacy\nlegacy unique term')
   with zipfile.ZipFile(zp) as z:
    with patch('dft_agent.advice.reference.SKILL', zipfile.Path(z)):
     hit=lookup('C4 时钟负载')[0]
     self.assertEqual(hit['id'],'tessent.drc.clock-load')
     for key in ('domain','topic','versions','design_types','evidence','status'): self.assertIn(key,hit)
     self.assertEqual(lookup('legacy unique term')[0]['source'],'legacy.md')
     self.assertFalse(lookup('zip-draft'))
