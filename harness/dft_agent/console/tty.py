"""A scrollback-friendly, local, single-line prompt for Linux terminals."""

import codecs
import os
import re
import select
import signal
import sys
import termios
from contextlib import contextmanager

from dft_agent.console.prompt import Conversation
from dft_agent.console.text import cells, fit, width, wrap
from dft_agent.console.views import APP_NAME
from dft_agent.core.text import clean

PROMPT = "› "
LIMIT = 2048
ESC = "\x1b"
PASTE = ESC + "[200~"
END = ESC + "[201~"
PASTE_CANCELLED = object()
DELETE = ESC + "[3~"


def _write(text):
    sys.stdout.buffer.write(text.encode("utf8", "replace"))
    sys.stdout.buffer.flush()


def _accent(text):
    if "NO_COLOR" in os.environ:
        return text
    return "\x1b[1;36m" + text + "\x1b[0m"


def _cols():
    return max(4, (os.get_terminal_size(sys.stdout.fileno()).columns or 80) - 1)


def _header(label):
    right = "本地只读  /help"
    cols = _cols()
    brand = APP_NAME if cols >= 54 else "DFT"
    room = cols - width(brand) - width(right) - 5
    if room < 15:
        return _accent(brand) + "  " + fit(label, cols - width(brand) - 2) + "\n"
    left = fit(label, room)
    return _accent(brand) + "   " + left + " " * (room + 2 - width(left)) + right + "\n"


def _output(lines):
    for line in lines:
        line = clean(line)
        if line.startswith(("dft flow build ", "dft_focus ")):
            # Soft wrapping keeps commands intact in the terminal copy buffer.
            _write(line + "\n")
            continue
        for part in wrap(line, _cols()):
            _write(re.sub(r"(?<!\S)[123](?= )|\d+ / \d+（\d+\.\d+%）", lambda m: _accent(m[0]), part) + "\n")


@contextmanager
def _screen(fd):
    """Keep output processing, but handle line editing and Ctrl+C in this process."""
    original = termios.tcgetattr(fd)
    raw = termios.tcgetattr(fd)
    raw[0] &= ~(termios.IXON | termios.ICRNL | termios.INLCR)
    raw[3] &= ~(termios.ICANON | termios.ECHO | termios.IEXTEN | termios.ISIG)
    raw[6][termios.VMIN] = 1
    raw[6][termios.VTIME] = 0

    def terminate(signum, _frame):
        raise SystemExit(128 + signum)

    handlers = {s: signal.signal(s, terminate) for s in (signal.SIGHUP, signal.SIGTERM)}
    try:
        termios.tcsetattr(fd, termios.TCSANOW, raw)
        _write(ESC + "[?2004h")
        yield
    finally:
        for s, h in handlers.items():
            signal.signal(s, h)
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, original)
        finally:
            _write(ESC + "[?2004l\n")


def _keys(fd):
    """Decode fragmented UTF-8 and CSI keys. ESC by itself means back."""
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    sequence = ""
    paste = cancelled = None
    delayed = None
    while True:
        if sequence == ESC and not select.select([fd], [], [], 0.08)[0]:
            yield ESC
            sequence = ""
            delayed = ""
        data = os.read(fd, 4096)
        if not data:
            return
        for ch in decoder.decode(data):
            if delayed is not None:
                # A bare Esc has already acted as Back. SSH may still deliver the
                # rest of a bracketed paste marker. Replay ordinary text on mismatch.
                if PASTE[1:].startswith(delayed + ch):
                    delayed += ch
                    if delayed == PASTE[1:]:
                        paste, delayed = "", None
                    continue
                yield from delayed
                delayed = None
            if cancelled is not None:
                # SSH may delay both the tail and the terminator. A second explicit
                # cancel recovers from a lost terminator. Neither silence nor CR does.
                cancelled = (cancelled + ch)[-len(END) :]
                if cancelled == END or ch == "\x03":
                    cancelled = None
                    yield "\x03"
            elif paste is not None:
                if ch == "\x03":
                    paste, cancelled = None, ""
                    yield PASTE_CANCELLED
                    continue
                paste += ch
                if paste.endswith(END):
                    text = paste[: -len(END)]
                    if len(text) > LIMIT or text != clean(text):
                        yield None
                    else:
                        yield (text,)
                    paste = None
                elif len(paste) > LIMIT + 2 * len(END):
                    # Keep scanning to its end even if a paste exceeds the input bound.
                    paste = "\0" + paste[-len(END) :]
            elif sequence:
                if ch in ("\x03", "\x04", "\r", "\n"):
                    sequence = ""
                    yield ch
                    continue
                if sequence == ESC and ch not in ("[", "O"):
                    yield ESC
                    sequence = ""
                    yield ch
                    continue
                sequence += ch
                if len(sequence) > 2 and "@" <= ch <= "~":
                    if sequence == PASTE:
                        paste = ""
                    else:
                        yield sequence
                    sequence = ""
                elif len(sequence) > 32:
                    sequence = ""
            elif ch == ESC:
                sequence = ch
            else:
                yield ch


def _draw(line, index):
    """Keep the insertion point in view even in a narrow tmux pane."""
    room = _cols() - width(PROMPT)
    start, used = index, 0
    while start and used + cells(line[start - 1]) <= room:
        start -= 1
        used += cells(line[start])
    tail = fit(line[index:], room - used, ellipsis=False)
    move = f"\x1b[{width(tail)}D" if width(tail) else ""
    _write("\r" + _accent(PROMPT) + line[start:index] + tail + ESC + "[K" + move)


def _questions(fd):
    history = []
    line = draft = ""
    index = slot = 0
    _draw(line, index)
    discard = False
    for key in _keys(fd):
        if key is PASTE_CANCELLED:
            line = draft = ""
            slot, index = len(history), 0
            discard = False
            _write("\r\x1b[K粘贴已取消。若结束标记丢失，再按 Ctrl+C 恢复输入。\n")
            continue
        if discard:
            if key in ("\r", "\n", ESC, "\x03", "\x15"):
                discard = False
                _draw(line, index)
            continue
        if key is None:
            line = draft = ""
            slot, index = len(history), 0
            _write("\r\x1b[K仅接受单行纯文本，已忽略这次粘贴并清空本行。\n")
        elif key in ("\n", "\r", ESC, "\x03"):
            if key == ESC and not line:
                _write("\r\x1b[K")
                yield "/back"
            elif key in (ESC, "\x03"):
                _write("\r\x1b[K")
            elif line.strip():
                _write("\r\x1b[K" + _accent(PROMPT) + line + "\n")
                yield line
                if not history or history[-1] != line:
                    history = (history + [line])[-64:]
            line = draft = ""
            slot, index = len(history), 0
        elif key == "\x04" and not line:
            return
        elif key in ("\x04", DELETE):
            line = line[:index] + line[index + 1 :]
        elif key in ("\b", "\x7f") and index:
            line = line[: index - 1] + line[index:]
            index -= 1
        elif key in ("\x1b[A", "\x1bOA", "\x10", "\x1b[B", "\x1bOB", "\x0e"):
            if slot == len(history):
                draft = line
            delta = -1 if key.endswith(("A", "\x10")) else 1
            slot = max(0, min(len(history), slot + delta))
            line = draft if slot == len(history) else history[slot]
            index = len(line)
        elif key in ("\x1b[D", "\x1bOD", "\x02"):
            index = max(0, index - 1)
        elif key in ("\x1b[C", "\x1bOC", "\x06"):
            index = min(len(line), index + 1)
        elif key in ("\x1b[H", "\x1bOH", "\x01"):
            index = 0
        elif key in ("\x1b[F", "\x1bOF", "\x05"):
            index = len(line)
        elif key == "\x15":
            line, index = line[index:], 0
        elif key == "\x0b":
            line = line[:index]
        elif isinstance(key, tuple) or (len(key) == 1 and key.isprintable()):
            value = key[0]
            if len(line) + len(value) <= LIMIT:
                line = line[:index] + value + line[index:]
                index += len(value)
            else:
                _write("\r\x1b[K输入过长，已取消本行。\n")
                line, index = "", 0
                discard = not isinstance(key, tuple)
        _draw(line, index)


def interactive(board):
    conversation = Conversation(board)
    try:
        fd = sys.stdin.fileno()
        with _screen(fd):
            _write(_header(clean(conversation.label)))
            if conversation.question:
                _write(_accent(PROMPT) + clean(conversation.question) + "\n")
            _output(conversation.start())
            if not conversation.closed and not conversation.full:
                for question in _questions(fd):
                    _output(conversation.submit(question))
                    if conversation.closed or conversation.full:
                        break
            return conversation.board if conversation.full else None
    finally:
        conversation.close()
