"""Convert untrusted output values into single-line printable text."""

import unicodedata


def clean(value):
    text = str(value)
    if text.isascii() and text.isprintable():
        return text
    # C0/C1, escaped surrogate code points, directional overrides and line separators.
    return "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c for c in text)
