"""File, process, and conversation boundaries for a single local EDA selection."""

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dft_agent.console.prompt import Conversation
from dft_agent.console.workspace import Source, Workspace
from dft_agent.eda import store as focus_store
from dft_agent.eda.context import Context
from dft_agent.eda.store import Store

from tests.console.test_console import LAUNCH, cli


class FocusStore(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.root = self.base / "共用目录"
        self.env = patch.dict(os.environ, DFT_FOCUS_DIR=str(self.root))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.pid = os.getpid()
        self.store = Store()

    def record(self, kind="tessent"):
        return self.store.read(self.store.register(kind, self.pid, {"sample": "design-a"}))

    def take(self, token, record):
        return self.store.consume(token, record.kind, record.id, self.pid)

    def test_revoke_and_expire(self):
        self.assertFalse(self.root.exists())
        record = self.record()
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
        a, b = [self.store.prepare(record, "C4-2") for _ in range(2)]
        self.assertNotEqual(a, b)
        self.assertLessEqual(len("dft_focus " + a), 78)
        self.assertTrue(all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in self.root.iterdir()))
        self.store.revoke(a)
        self.store.revoke(a)
        with self.assertRaises(ValueError):
            self.take(a, record)
        with patch("dft_agent.eda.store.now", return_value=focus_store.now() + 600):
            with self.assertRaisesRegex(ValueError, "过期"):
                self.take(b, record)
        with self.assertRaises(ValueError):
            self.take(b, record)

    def test_claim_once(self):
        record = self.record()
        token = self.store.prepare(record, "C4-3")

        def contender(i):
            try:
                return self.take(token, record)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=12) as pool:
            self.assertEqual([x for x in pool.map(contender, range(32)) if x], [(record, "C4-3")])
        with self.assertRaises(ValueError):
            self.take(token, record)

    def test_wrong_record_tool_and_process(self):
        record, other = self.record(), self.record()
        for kind, ref, pid in [
            ("questa", record.id, self.pid),
            ("tessent", other.id, self.pid),
            ("tessent", record.id, self.pid + 1),
        ]:
            token = self.store.prepare(record, "C4-3")
            with self.assertRaises(ValueError):
                self.store.consume(token, kind, ref, pid)
            with self.assertRaises(ValueError):
                self.take(token, record)
        p = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        try:
            ref = self.store.register("tessent", p.pid, {"sample": "test"})
            self.store.read(ref)
        finally:
            p.communicate(timeout=5)
        with self.assertRaises(ValueError):
            self.store.read(ref)

    def test_symlinks_and_bad_fields(self):
        record = self.record()
        for raw in ["C4-1;quit", "C4-0", "C4-1\n", "[exit]", "reported", "../", 1, True, None]:
            with self.assertRaises(ValueError):
                self.store.prepare(record, raw)
        for raw in ["..", "/etc/passwd", "t" + "a" * 41, ";quit", ""]:
            with self.assertRaises(ValueError):
                self.take(raw, record)
        token = self.store.prepare(record, "C4-3")
        path = self.root / token
        other = self.base / "another"
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            self.take(token, record)
        self.assertTrue(other.exists())
        path.unlink(missing_ok=True)
        os.link(other, path)
        with self.assertRaises(ValueError):
            self.take(token, record)
        self.assertTrue(other.exists())
        other.unlink()
        t = self.store.prepare(record, "C4-3")
        (self.root / t).chmod(0o640)
        with self.assertRaises(ValueError):
            self.take(t, record)
        self.root.chmod(0o750)
        with self.assertRaises(ValueError):
            self.store.prepare(record, "C4-3")
        self.root.chmod(0o700)
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        for name in [alias, alias / "more", Path("relative"), self.base / ".." / "temp"]:
            with patch.dict(os.environ, DFT_FOCUS_DIR=str(name)), self.assertRaises(ValueError):
                Store().register("tessent", self.pid, {"sample": "design-a"})

    def test_changed_bytes_and_duplicate_keys(self):
        record = self.record()
        token = self.store.prepare(record, "C4-3")
        path = self.root / token
        path.write_bytes(path.read_bytes().replace(b"C4-3", b"C4-4"))
        with self.assertRaises(ValueError):
            self.take(token, record)
        path = self.root / record.id
        path.write_bytes(path.read_bytes().replace(b"{", b'{"schema":1,', 1))
        with self.assertRaises(ValueError):
            self.store.read(record.id)

    def test_no_requests_in_plain_mode_or_unbound_sessions(self):
        cli("--plain", "-q", "准备定位")
        c = Conversation(Workspace(Source(root=self.base)))
        c.start()
        self.assertNotIn("dft_focus", " ".join(c.submit("准备定位")))
        c.submit("关联现场 ../file")
        c.close()
        self.assertFalse(self.root.exists())

    def test_explicit_prepare_and_scope_cleanup(self):
        record = self.record("questa")
        c = Conversation(Workspace(Source(root=self.base)))
        c.start()
        with patch("dft_agent.eda.session.provider") as adapter:
            adapter.return_value.inspect.return_value = Context(
                label="Questa · offline",
                answer=("已报告错配",),
                evidence=("same test",),
                choices=(("报错", "reported"),),
            )
            out = c.submit("关联现场 " + record.id)
            self.assertIn("Questa", " ".join(out))
            self.assertNotIn("dft_focus", " ".join(out))
            self.assertEqual(len(list(self.root.iterdir())), 1)
            out = c.submit("准备定位")
            token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
            self.assertTrue((self.root / token).exists())
            c.submit("帮助")
            self.assertNotIn(token, " ".join(c.submit("返回")))
            self.assertFalse((self.root / token).exists())
            out = c.submit("准备定位")
            token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
            c.submit("换日志")
            with self.assertRaises(ValueError):
                self.take(token, record)
            c.submit("关联现场 " + record.id)
            out = c.submit("准备定位")
            token = next(x.split()[1] for x in out if x.startswith("dft_focus "))
            c.close()
            with self.assertRaises(ValueError):
                self.take(token, record)

    def test_revoke_survives_directory_loss_and_request_restoration(self):
        record = self.record("questa")
        c = Conversation(Workspace(Source(root=self.base)))
        self.addCleanup(c.close)
        c.start()
        with patch("dft_agent.eda.session.provider") as adapter:
            adapter.return_value.inspect.return_value = Context(
                label="Questa", answer=("evidence",), choices=(("reported", "reported"),)
            )
            c.submit("/attach " + record.id)
            lines = c.submit("准备定位")
            token = next(x.split()[1] for x in lines if x.startswith("dft_focus "))
            self.root.chmod(0o750)
            try:
                c.submit("换日志")
            finally:
                self.root.chmod(0o700)
            with self.assertRaises(ValueError):
                self.take(token, record)
        c.close()

    def test_restoring_a_consumed_file_does_not_revive_a_request(self):
        record = self.record()
        token = self.store.prepare(record, "C4-2")
        p = self.root / token
        raw = p.read_bytes()
        self.assertEqual(Store().consume(token, "tessent", record.id, self.pid)[1], "C4-2")
        p.write_bytes(raw)
        p.chmod(0o600)
        with self.assertRaises(ValueError):
            self.take(token, record)
        self.store.revoke(token)

    def test_old_files_and_wrong_owner(self):
        record = self.record()
        note = self.root / "notes"
        note.write_text("keep")
        token = self.store.prepare(record, "C4-2")
        with patch("dft_agent.eda.store.os.geteuid", return_value=self.pid + 123456), self.assertRaises(ValueError):
            self.store.read(record.id)
        with patch("dft_agent.eda.store.now", return_value=focus_store.now() + focus_store.SESSION_TTL + 1):
            new = self.record()
        self.assertTrue(note.exists())
        self.assertTrue((self.root / new.id).is_file())
        self.assertFalse((self.root / record.id).exists())
        self.assertFalse((self.root / token).exists())

    def test_protocol_rejects_arbitrary_input(self):
        for arg in [b"abc\n", b"01ZZ", b"set malicious [exec id]", b"", b"aa " * 50]:
            proc = subprocess.run(
                [LAUNCH, "focus", "tessent", "register"],
                input=arg,
                capture_output=True,
                timeout=12,
                env={**os.environ, "DFT_PYTHON": sys.executable},
            )
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(proc.stdout.startswith(b"ERROR "), proc.stderr[:100])
            self.assertNotIn(b"malicious", proc.stdout)
            self.assertNotIn(b"Traceback", proc.stderr)
