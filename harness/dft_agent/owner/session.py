"""Append-only local exercise sessions, for a single user's trusted terminal.

The hash chain detects inconsistent edits. It cannot defend against the file
owner rewriting or truncating the entire session. Site review remains separate.
"""

import fcntl
import os
import stat
import time
from contextlib import contextmanager

from dft_agent.core.errors import require
from dft_agent.core.records import compact, fields, parse, sha


@contextmanager
def session(path, create=False, readonly=False):
    flags = os.O_RDONLY if readonly else os.O_RDWR | os.O_APPEND
    if create:
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb" if readonly else "a+b", buffering=0) as log:
        fcntl.flock(fd, (fcntl.LOCK_SH if readonly else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        meta = os.fstat(fd)
        require(
            stat.S_ISREG(meta.st_mode)
            and meta.st_uid == os.getuid()
            and meta.st_nlink == 1
            and not meta.st_mode & 0o077,
            "session is not private",
        )
        log.seek(0)
        events, chain = [], None
        for line in log:
            event = parse(line)
            fields(event, ("previous", "time_ns", "action", "data", "digest"))
            stored = event.pop("digest")
            require(
                line.endswith(b"\n") and event["previous"] == chain and sha(event) == stored,
                "session chain mismatch",
            )
            event["digest"] = chain = stored
            events.append(event)
        require(create == (not events), "uninitialized session")

        def append(action, data):
            last = events[-1]["digest"] if events else None
            event = dict(action=action, data=data, previous=last, time_ns=time.time_ns())
            event["digest"] = sha(event)
            raw = compact(event) + b"\n"
            require(log.write(raw) == len(raw), "incomplete session record")
            os.fsync(fd)
            events.append(event)
            return event["digest"]

        yield events, append
