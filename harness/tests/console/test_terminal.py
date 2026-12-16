"""Exercise full-screen navigation offline, including a real UTF-8 pseudo-terminal."""

import os
import signal
import subprocess
import sys
import time
import unittest

from tests.console.test_console import HERE, LAUNCH


class TerminalFlow(unittest.TestCase):
    def setUp(self):
        from dft_agent.console.terminal import Terminal
        from dft_agent.console.workspace import Source, Workspace

        self.ui = Terminal(Workspace(Source(example="ssn")))

    def keys(self, chars):
        for char in chars:
            self.ui.key(char)

    def test_ssh_keyboard_lifecycle(self):
        from curses import KEY_DOWN, KEY_NPAGE, KEY_PPAGE, KEY_RESIZE, KEY_RIGHT

        u = self.ui
        self.keys("/扫描链异常\n")
        self.assertEqual(u.board.current["primary"], "scan")
        self.keys("4")
        u.key(" ")
        u.key(KEY_DOWN)
        self.assertEqual(u.board.pinned, "scan")
        u.key(KEY_NPAGE)
        self.assertGreater(u.offset, 0)
        u.key(KEY_PPAGE)
        self.assertEqual(u.offset, 0)
        u.key(KEY_RIGHT)
        self.assertEqual(u.board.view, "evidence")
        self.keys("p5")
        self.assertEqual(u.board.scene["kind"], "stack")
        self.keys("3f12\n")
        self.assertEqual(u.board.selected, "12")
        u.key(KEY_RESIZE)
        self.assertEqual(u.board.selected, "12")
        self.keys("\n")
        self.assertEqual(u.board.view, "overview")
        self.assertEqual(u.board.current["stage"], "12")
        self.keys("\x1b")
        self.assertEqual(u.board.view, "stages")
        self.keys("?\x1bq")
        self.assertFalse(u.running)

    def test_wave_shortcuts_and_failed_project_change(self):
        u = self.ui
        self.keys("6fclock\n")
        self.assertEqual(u.board.selected, "clock")
        self.keys("g200\n")
        self.assertEqual(u.board.cursor.time, 200)
        self.keys("]+v")
        self.assertEqual(u.board.cursor.time, 201)
        self.assertFalse(u.board.cursor.reference)
        self.assertLess(u.board.cursor.span, 335)
        prior = u.board
        self.keys("o/private/confidential.json\n")
        self.assertIs(u.board, prior)
        self.assertNotIn("confidential", u.message)
        self.keys("o" + str(HERE / "examples/tam.json") + "\n")
        self.assertFalse(u.board.is_example)
        self.keys("6")
        self.assertFalse(u.board.waves)

    def test_panel_content_is_readable_even_at_80_columns(self):
        from dft_agent.console.terminal import body_lines
        from dft_agent.console.text import width

        u = self.ui
        for view in "1234567":
            self.keys(view)
            for n in (18, 38, 48, 64, 115):
                rows = body_lines(u.board, n)
                self.assertTrue(rows)
                for row in rows:
                    self.assertLessEqual(width(row.text), n, (view, row, n))
        self.keys("6fclock\n")
        text = "\n".join(x.text for x in body_lines(u.board, 66))
        self.assertIn("200 ps", text)
        self.assertIn("mid_clk", text)
        self.assertIn("0/1", text)
        self.assertIn("参考", text)
        markers = [line for line in text.splitlines() if line.strip() in ("▲", "▼")]
        self.assertEqual(len(markers), 2)
        self.assertGreater(width(markers[0]), 35)
        self.assertEqual(width(markers[0]), width(markers[1]))
        u.board.cursor.jump(15)
        start = next(x.text for x in body_lines(u.board, 66) if "▼" in x.text)
        self.assertLess(width(start), width(markers[0]))

    def test_click_hits_tabs_rows_and_the_waveform_not_export(self):
        from curses import BUTTON1_CLICKED
        from unittest.mock import Mock, patch

        from dft_agent.console.terminal import PALETTE

        screen = Mock()
        screen.getmaxyx.return_value = (33, 118)
        u = self.ui

        def repaint():
            with patch("curses.curs_set"):
                u.draw(screen, {k: 0 for k in PALETTE})

        repaint()
        u.click(47, 2, BUTTON1_CLICKED)
        self.assertEqual(u.board.view, "wave")
        repaint()
        u.click(4, 11, BUTTON1_CLICKED)
        self.assertEqual(u.board.selected, "clock")
        repaint()
        u.click(111, 9, BUTTON1_CLICKED)
        self.assertGreater(u.board.cursor.time, 290)
        u.click(0, 32, BUTTON1_CLICKED)
        self.assertIsNone(u.prompt)

    def test_phase_strip_click_and_directed_connection_tree(self):
        from curses import BUTTON1_CLICKED
        from unittest.mock import Mock, patch

        from dft_agent.console.terminal import PALETTE, body_lines

        screen = Mock()
        screen.getmaxyx.return_value = (33, 118)
        u = self.ui
        self.keys("p5")
        with patch("curses.curs_set"):
            u.draw(screen, {k: 0 for k in PALETTE})
        stages = [r for r in u.hits if r[3] == "stage"]
        self.assertEqual(len(stages), 12)
        y, x, _, _, _ = stages[-1]
        u.click(x, y, BUTTON1_CLICKED)
        self.assertEqual((u.board.view, u.board.selected), ("stages", "12"))
        self.keys("2")
        txt = " ".join(x.text for x in body_lines(u.board, 78))
        self.assertIn("└─→ relay", txt)
        self.assertIn("└─→ sensor", txt)
        self.keys("p6")
        hybrid = " ".join(x.text for x in body_lines(u.board, 78))
        for edge in u.board.links():
            self.assertIn(edge.source + " → " + edge.target, hybrid)

    def test_independent_log_sidebar_does_not_display_a_fake_project_scope(self):
        from unittest.mock import Mock, patch

        from dft_agent.console.terminal import PALETTE

        u = self.ui
        self.keys("l" + str(HERE / "integrations/wave-mcp/pattern/clock.log") + "\n")
        screen = Mock()
        screen.getmaxyx.return_value = (32, 118)
        with patch("curses.curs_set"):
            u.draw(screen, {k: 0 for k in PALETTE})
        text = " ".join(str(c.args[2]) for c in screen.addstr.call_args_list)
        self.assertNotIn("0 个实例", text)
        self.assertIn("输入来源", text)
        self.assertIn("clock.log", text)

    def test_prompt_editing_and_control_bytes(self):
        from curses import KEY_BACKSPACE, KEY_LEFT

        self.keys("/C7")
        self.ui.key(KEY_LEFT)
        self.keys("x")
        self.ui.key(KEY_BACKSPACE)
        self.keys("2\n")
        self.assertEqual(self.ui.board.query, "C27")
        self.keys("/\x15atpg\n")
        self.assertEqual(self.ui.board.current["primary"], "atpg")
        self.keys("/\x15乱写\x1b")
        self.assertEqual(self.ui.board.query, "atpg")
        self.keys("/\x15C27\x03")
        self.assertIsNone(self.ui.prompt)
        self.assertTrue(self.ui.running)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux CLI acceptance test")
class PtyConsole(unittest.TestCase):
    def test_curses_process_receives_chinese_and_restores_terminal(self):
        import fcntl
        import pty
        import select
        import struct
        import termios

        master, slave = pty.openpty()
        self.addCleanup(os.close, slave)
        self.addCleanup(os.close, master)

        def size(y, x):
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", y, x, 0, 0))

        size(30, 110)
        flags = termios.tcgetattr(slave)
        with subprocess.Popen(
            [LAUNCH, "workbench"],
            env={
                **os.environ,
                "DFT_PYTHON": sys.executable,
                "TERM": "xterm-256color",
                "LANG": "C",
                "LC_ALL": "C",
                "DISPLAY": "",
            },
            stdin=slave,
            stdout=slave,
            stderr=slave,
        ) as proc:

            def until(marker, timeout=7):
                deadline = time.monotonic() + timeout
                buf = b""
                while marker.encode() not in buf and time.monotonic() < deadline:
                    if select.select([master], [], [], 0.1)[0]:
                        buf += os.read(master, 65536)
                    elif proc.poll() is not None:
                        break
                self.assertIn(marker.encode(), buf, buf[-360:])

            try:
                until("未载入")
                os.write(master, b"p1")
                until("C27")
                os.write(master, "/扫描链异常\r".encode())
                until("扫描链异常")
                os.write(master, b"7")
                until("Codex")
                size(14, 56)
                proc.send_signal(signal.SIGWINCH)
                time.sleep(0.1)
                size(34, 118)
                proc.send_signal(signal.SIGWINCH)
                os.write(master, b"6")
                until("ps")
                os.write(master, b"q")
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual(flags, termios.tcgetattr(slave))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=3)
