"""Private dependencies of one read-only console snapshot. Never serialized into evidence."""

import os
import stat
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dft_agent.core.errors import InputError


@dataclass
class Snapshot:
    paths: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)
    inventories: dict = field(default_factory=dict)
    expires: Optional[int] = None
    changed: bool = False


_active = ContextVar("console_read_set", default=None)


def _fingerprint(st, inventory=False):
    identity = st.st_dev, st.st_ino, st.st_mode
    if stat.S_ISDIR(st.st_mode) and not inventory:
        return identity  # A named input directory does not imply an inventory of its contents.
    return (*identity, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _status(path):
    try:
        return _fingerprint(path.lstat())
    except FileNotFoundError:
        return None


def _remember(entries, path, value):
    if entries.setdefault(path, value) != value:
        # A reader can catch a missing or changed optional file. The cache must still expire.
        _active.get().changed = True


def observe_fd(path, fd):
    snapshot = _active.get()
    if snapshot is not None:
        _remember(snapshot.paths, path, _fingerprint(os.fstat(fd)) if fd is not None else None)


def observe_path(path):
    """Register a validated local dependency, including a missing optional file."""
    snapshot = _active.get()
    if snapshot is not None:
        _remember(snapshot.paths, path, _status(path))
        # A parent can be replaced by a symlink to the same file. Track its identity
        # but leave unrelated siblings, including job scratch files, out of the watch.
        for parent in path.parents:
            if parent in snapshot.paths:
                break
            snapshot.paths[parent] = _status(parent)


def resolve_input(path):
    """Keep the selected spelling as well as the destination of a project path."""
    path = Path(path)
    try:
        resolved = path.resolve()
    except RuntimeError as exc:
        raise ValueError("无法解析工程路径，请核对符号链接。") from exc
    snapshot = _active.get()
    if snapshot is not None:
        original = path if path.is_absolute() else Path.cwd() / path
        observe_path(original)
        if original != resolved:
            # The first link and the old destination can both survive a retargeted
            # intermediate link. Only aliased inputs need resolution on each query.
            _remember(snapshot.aliases, original, resolved)
            observe_path(resolved)
    return resolved


def observe_inventory(path, names=None):
    """Track membership only for directories whose entire contents were checked."""
    snapshot = _active.get()
    if snapshot is not None:
        stamp = _fingerprint(path.lstat(), True)
        _remember(snapshot.inventories, path, (stamp, frozenset(names) if names is not None else None))


def observe_expiry(deadline):
    snapshot = _active.get()
    if snapshot is not None:
        snapshot.expires = min(deadline, snapshot.expires) if snapshot.expires is not None else deadline


def _same_members(path, names):
    count = 0
    with os.scandir(path) as stream:
        for entry in stream:
            if entry.name not in names:
                return False
            count += 1
    return count == len(names)


def unchanged(snapshot):
    if snapshot is None:
        return True
    if snapshot.changed or (snapshot.expires is not None and time.time() >= snapshot.expires):
        return False
    try:
        if any(path.resolve() != target for path, target in snapshot.aliases.items()):
            return False
        for path, (stamp, names) in snapshot.inventories.items():
            if _fingerprint(path.lstat(), True) != stamp:
                return False
            if names is not None and not _same_members(path, names):
                return False
        return all(_status(path) == expected for path, expected in snapshot.paths.items())
    except (OSError, RuntimeError):
        return False


@contextmanager
def observe_inputs():
    """Accumulate only paths used by the current console read, including nested audits."""
    prior = _active.get()
    if prior is not None:
        yield prior
        return
    snapshot = Snapshot()
    token = _active.set(snapshot)
    try:
        yield snapshot
        if not unchanged(snapshot):

            raise InputError("材料在核查时已变更或过期，请刷新。")
    finally:
        _active.reset(token)
