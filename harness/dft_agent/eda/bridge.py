"""Bounded hex fields for trusted, opt-in Tcl adapters. No commands cross the pipe."""

import re
import sys

from dft_agent.core.errors import InputError, require
from dft_agent.eda.session import provider
from dft_agent.eda.store import MAX_BYTES, Store


def _unpack(data):
    require(len(data) <= MAX_BYTES * 2 and data, "适配器输入缺失或过长。")
    parts = data.removesuffix(b"\n").split(b" ", 32)
    require(1 <= len(parts) <= 32, "适配器字段数无效。")
    require(
        all(x == b"-" or re.fullmatch(b"[a-f0-9]+", x) and not len(x) % 2 for x in parts),
        "适配器字段编码无效。",
    )
    return ["" if x == b"-" else bytes.fromhex(x.decode("ascii")).decode("utf-8") for x in parts]


def _send(status, values):
    print(status, *(x.encode("utf-8").hex() or "-" for x in values))


def _request(kind, operation, data):
    first, *values = _unpack(data)
    require(re.fullmatch("[1-9][0-9]{0,9}", first), "缺少会话进程号。")
    pid = int(first)
    store = Store()
    if operation == "register":
        adapter = provider(kind)
        # capture performs the full validation. inspect is for the client display.
        payload = adapter.capture(*values)
        return (store.register(kind, pid, payload),)
    if operation == "discard":
        (ref,) = values
        store.discard(kind, ref, pid)
        return ("discarded",)
    require(operation in ("consume", "cancel"), "不支持的操作。")
    token, ref, *current = values
    record, target = store.consume(token, kind, ref, pid)
    if operation == "cancel":
        return ("cancelled",)
    adapter = provider(kind)
    # Both resolvers revalidate the original target and compare the native state.
    return adapter.resolve(record.payload, target, *current)


def bridge(args):
    try:
        data = sys.stdin.buffer.read(MAX_BYTES * 2 + 1)
        _send("OK", _request(args.tool, args.operation, data))
        return 0
    except InputError as exc:
        # Tool transcripts may be ASCII-only. Never reflect untrusted error text.
        native = getattr(exc.args[0], "native", "Invalid DFT record. Check the required fields in EDA.md.")
        _send("ERROR", (native,))
    except (ImportError, ValueError, OSError, KeyError, TypeError, RecursionError, OverflowError):
        _send("ERROR", ("Cannot verify input. Check the adapter, version and local files.",))
    return 1
