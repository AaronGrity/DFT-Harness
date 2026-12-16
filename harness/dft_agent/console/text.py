"""Terminal display cells, width and line wrapping."""

import unicodedata
from functools import lru_cache


@lru_cache(maxsize=2048)
def cells(c):
    if unicodedata.category(c) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1


def width(text):
    return len(text) if text.isascii() else sum(map(cells, text))


def fit(text, limit, ellipsis=True):
    if limit < 1:
        return ""
    if width(text) <= limit:
        return text
    room = limit - int(ellipsis)
    for i, char in enumerate(text):
        room -= cells(char)
        if room < 0:
            return text[:i] + ("…" if ellipsis else "")
    return text


def pad(text, size):
    short = fit(text, size)
    return short + " " * (size - width(short))


def wrap(text, limit):
    """Wrap with a preference for word breaks in commands, never break UTF-8 bytes."""
    limit = max(limit, 2)
    start = used = 0
    last_space = 0
    for i, c in enumerate(text):
        n = cells(c)
        if used + n > limit:
            if last_space > start and i - last_space < limit // 3 and c != " ":
                yield text[start:last_space].rstrip()
                start = last_space
                used = width(text[start:i])
            else:
                yield text[start:i].rstrip()
                start = i
                used = 0
        if c == " ":
            if start == i:
                start += 1
                continue
            last_space = i + 1
        used += n
    if start < len(text) or not text:
        yield text[start:]
