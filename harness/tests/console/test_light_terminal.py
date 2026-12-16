"""Small-terminal acceptance using a real Linux PTY without a display."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.console.test_console import LAUNCH, cli
from tests.console.test_light_prompt import DETAIL


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux PTY required")
class PromptTerminal(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)

    def resize(self, cols):
        import fcntl
        import struct
        import termios

        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, cols, 0, 0))

    def start(self, *args):
        import pty
        import termios

        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.slave)
        self.addCleanup(os.close, self.master)
        self.resize(80)
        self.before = termios.tcgetattr(self.slave)
        self.proc = subprocess.Popen(
            [LAUNCH, *args],
            env={
                **os.environ,
                "DFT_PYTHON": sys.executable,
                "HOME": str(self.home),
                "LANG": "C",
                "LC_ALL": "C",
                "TERM": "xterm-256color",
                "NO_COLOR": "1",
                "DISPLAY": "",
            },
            stdin=self.slave,
            stdout=self.slave,
            stderr=self.slave,
            cwd=self.home,
        )
        self.addCleanup(self.stop)
        return self.until("\r› ")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=3)

    def until(self, needle):
        import select

        deadline = time.monotonic() + 4
        buf = b""
        while needle.encode() not in buf and time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.1)[0]:
                buf += os.read(self.master, 65536)
            elif self.proc.poll() is not None:
                break
        text = buf.decode("utf8", "replace")
        self.assertIn(needle, text, text[-320:])
        self.assertNotIn("\x1b[?1049", text)
        self.assertNotIn("\x1b[2J", text)
        self.assertNotRegex(text, r"\x1b\[[\d;]*m")
        return text

    def send(self, text):
        os.write(self.master, text.encode())

    def finish(self, keys="\x04"):
        import termios

        self.send(keys)
        self.assertEqual(self.proc.wait(timeout=4), 0)
        self.assertEqual(self.before, termios.tcgetattr(self.slave))

    def test_prompt_pty(self):
        first = self.start()
        for word in ("当前目录", "未选材料", "本地只读", "选文件", "规划 Flow", "/help"):
            self.assertIn(word, first)
        self.assertLessEqual(first.count("\n"), 5)
        self.assertNotIn("C4", first)
        self.send("规划 Flow\r")
        self.until("顶层")
        self.send("\x1b")
        self.until("想查什么")
        self.send("\x1b[A\r")
        self.until("顶层")
        self.finish()
        self.assertEqual(list(self.home.iterdir()), [])

    def test_control_and_cancel(self):
        self.start("tui")
        self.send("规划 Flow\x03\r/help\r")
        self.assertNotIn("顶层", self.until("Ctrl+D"))
        self.send("\x1b[200~/quit\r规划 Flow\n\x1b]title\x07\x1b[201~\r/help\r")
        got = self.until("Ctrl+D")
        self.assertNotIn("顶层", got)
        self.assertNotIn("\x1b]", got)
        self.send("\x1b[200~规划 Flow\x1b[201~\r")
        self.until("顶层")
        self.send("\x1b")
        self.until("想查什么")
        self.send("\x1b[200~" + "中" * 2051 + "/quit\x1b[201~\r/help\r")
        got = self.until("Ctrl+D")
        self.assertIn("忽略", got)
        self.resize(18)
        self.proc.send_signal(signal.SIGWINCH)
        self.send("别" * 49 + "\x15/helx\x7fp\r")
        self.until("Ctrl+D")
        self.finish("/quit\r")

    def test_early_exit_restores_terminal(self):
        import termios

        self.start("ui")
        self.proc.terminate()
        self.proc.wait(timeout=4)
        self.assertEqual(self.before, termios.tcgetattr(self.slave))

    def test_log_and_question(self):
        log = self.home / "时钟.log"
        log.write_text(DETAIL)
        first = self.start("--log", log, "-q", "C4")
        self.assertIn("时钟.log", first)
        self.assertIn("3 / 3", first)
        self.assertIn("C4-3", first)
        self.assertNotIn("架构", first)
        self.send("C4-3\x1b[D\x1b[3~1\r")
        self.until("C4-1  ·")
        self.finish()

    def test_copyable_commands_use_soft_wrapping(self):
        self.start()
        self.resize(36)
        self.send("规划 Flow，MBIST EDT\r")
        self.until("设计顶层")
        self.send("soc_dft\r")
        self.until("post_layout")
        self.send("rtl\r")
        self.until("生成命令")
        self.send("生成命令\r")
        output = self.until("review-01")
        self.assertIn(
            "dft flow build --top soc_dft --input rtl -q '规划 Flow，MBIST EDT' --out review-01", output
        )
        self.finish()

    def test_invalid_paste_does_not_submit_the_previous_text(self):
        self.start()
        self.send("规划 Flow\x1b[200~bad\ninput\x1b[201~\r/help\r")
        self.assertNotIn("设计顶层", self.until("Ctrl+D"))
        self.finish()

    def test_cancel_interrupted_bracketed_paste(self):
        self.start()
        self.send("\x1b[200~规划 Flow\x03\r/help\r")
        self.assertNotIn("设计顶层", self.until("恢复输入"))
        self.send("\x03/help\r")
        self.assertNotIn("设计顶层", self.until("本地规则匹配"))
        self.finish()

    def test_cancel_holds_past_long_gap_until_fragmented_end(self):
        self.start()
        for prefix in ("", "\r"):
            self.send("\x1b[200~paste\x03")
            time.sleep(0.30)
            self.send(prefix + "规划 Flow\r\x1b[20")
            time.sleep(0.17)
            self.send("1~\r/help\r")
            output = self.until("本地规则匹配")
            self.assertNotIn("设计顶层", output)
            self.assertNotIn("› 规划 Flow", output)
        self.send("规划 Flow\r")
        self.until("设计顶层")
        self.finish()

    def test_interrupted_start_marker_after_csi_prefix(self):
        self.start()
        self.send("\x1b[20")
        time.sleep(0.20)
        self.send("0~paste\x03")
        time.sleep(0.30)
        self.send("规划 Flow\r\x1b[201~\r/help\r")
        output = self.until("本地规则匹配")
        self.assertNotIn("设计顶层", output)
        self.finish()

    def test_cancel_after_delayed_start_at_every_byte_boundary(self):
        self.start()
        marker = "\x1b[200~"
        for split in range(1, len(marker)):
            with self.subTest(split=split):
                self.send(marker[:split])
                time.sleep(0.2)
                self.send(marker[split:] + "paste\x03")
                time.sleep(0.3)
                self.send("规划 Flow\r\x1b[201~\r/help\r")
                output = self.until("本地规则匹配")
                self.assertNotIn("设计顶层", output)
                self.assertIn("恢复输入", output)
        self.finish()

    def test_lone_escape_preserves_non_marker_text_and_valid_paste(self):
        self.start()
        self.send("discard\x1b")
        time.sleep(0.20)
        self.send("[20x\r")
        self.until("› [20x")
        self.send("\x1b")
        time.sleep(0.20)
        self.send("[200~规划 Flow\x1b[201~\r")
        self.assertIn("› 规划 Flow", self.until("设计顶层"))
        self.finish()

    def test_cancel_after_overlong_paste_keeps_tail_out_of_history(self):
        self.start()
        self.send("\x1b[200~" + "a" * 4900 + "\x03")
        time.sleep(0.3)
        self.send("/quit\r\x1b[201~\r/help\r")
        self.assertNotIn("› /quit", self.until("本地规则匹配"))
        self.finish()

    def test_fragmented_paste_with_cancel_cannot_submit_its_tail(self):
        self.start()
        self.send("\x1b[200~paste\x03规划 Flow\r" + "a" * 5000 + "\x1b[201~\r/help\r")
        self.assertNotIn("设计顶层", self.until("Ctrl+D"))
        self.finish()

    def test_keep_batch(self):
        args = ["--example", "ssn", "-q", "C27"]
        plain = cli(*args, "--plain").stdout
        for action in ("tui", "ui", "workbench"):
            self.assertEqual(cli(action, *args).stdout, plain)
        self.assertNotIn("› ", plain)
        self.assertNotIn("\x1b", plain)
