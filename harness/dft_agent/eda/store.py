"""Private same-host handoff. Only a random, content-bound name leaves the directory."""

import hashlib
import os
import re
import secrets
import stat
import time
import weakref
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from dft_agent.core.errors import InputError, require
from dft_agent.core.records import compact, fields, parse, schema

MAX_BYTES = 6 * 1024 * 1024
TTL = 600
SESSION_TTL = 8 * 3600
TOOLS = ("tessent", "questa")
BASE = ("schema", "uid", "issued", "process", "nonce", "kind")
FLAGS = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK


@dataclass(frozen=True)
class Reason:
    """Some native consoles only display ASCII, even in UTF-8 environments."""

    cli: str
    native: str

    def __str__(self):
        return self.cli


UNAVAILABLE = Reason(
    "现场记录不可用。请检查同机私有目录与登记号，或人工核对。",
    "Check the private focus directory and registration on this host.",
)
MISSING = Reason(
    "记录不存在、已撤销或已用过。请重新准备定位。",
    "Missing, revoked or already used. Prepare a fresh request.",
)
EXPIRED = Reason("定位号或现场登记已过期。", "Request or session expired. Register again.")
CHANGED = Reason("定位材料已经变更，请重新登记。", "Material changed. Register again.")
MISMATCH = Reason(
    "工具或登记会话不符，请重新定位。", "Wrong viewer or registration. Prepare a fresh request."
)
PROCESS = Reason(
    "无法验证原会话进程。请在同一主机重新登记。", "Original session is gone or on a different host."
)


def now():
    # CLOCK_BOOTTIME includes suspend and cannot be moved back by setting wall time.
    return int(time.clock_gettime(time.CLOCK_BOOTTIME))


def identifier(value, prefix):
    require(isinstance(value, str) and re.fullmatch(prefix + "[a-f0-9]{40}", value), "无效的登记号或定位号。")


def _digest(raw, prefix):
    return prefix + hashlib.sha256(raw).hexdigest()[:40]


def _process(pid):
    """Distinguish PID reuse and separate hosts, including shared home directories."""
    require(type(pid) is int and 0 < pid < 2**31, "无效的会话进程。")
    path = Path("/proc") / str(pid)
    try:
        require(path.stat().st_uid == os.geteuid(), "进程不属于当前用户。")
        parts = (path / "stat").read_bytes().rsplit(b") ", 1)[1].split()
        require(parts[0] not in (b"Z", b"X"), "原会话已结束。")
        boot = Path("/proc/sys/kernel/random/boot_id").read_text("ascii").strip()
        return [pid, int(parts[19]), boot]
    except (OSError, IndexError):
        raise InputError(PROCESS) from None


def _validate(doc, more, timeout):
    fields(doc, (*BASE, *more))
    schema(doc)
    require(type(doc["uid"]) is int and doc["uid"] == os.geteuid() and doc["kind"] in TOOLS, UNAVAILABLE)
    require(isinstance(doc["nonce"], str) and re.fullmatch("[0-9a-f]{32}", doc["nonce"]), UNAVAILABLE)
    require(type(doc["issued"]) is int and 0 <= now() - doc["issued"] < timeout, EXPIRED)
    p = doc["process"]
    require(isinstance(p, list) and len(p) == 3 and _process(p[0]) == p, PROCESS)


def _target(kind, target):
    valid = (
        isinstance(target, str) and re.fullmatch("C4-[1-9][0-9]{0,8}", target)
        if kind == "tessent"
        else target in ("reported", "divergence")
    )
    require(valid, "目标必须是本次登记中的 C4 发生项或已核对的波形标记。")


def _private(s):
    require(
        stat.S_ISREG(s.st_mode)
        and s.st_uid == os.geteuid()
        and stat.S_IMODE(s.st_mode) == 0o600
        and s.st_nlink == 1
        and 0 < s.st_size <= MAX_BYTES,
        UNAVAILABLE,
    )


@dataclass(frozen=True)
class Record:
    id: str
    kind: str
    pid: int
    payload: dict


class Store:
    def __init__(self):
        self.root = Path(os.environ.get("DFT_FOCUS_DIR", str(Path.home() / ".dft-focus")))
        self._leases = {}

    @contextmanager
    def _directory(self, create=False):
        """Walk from / using directory fds. Never follow a link or create parent folders."""
        p = self.root
        require(p.is_absolute() and len(p.parts) > 1 and ".." not in p.parts, UNAVAILABLE)
        options = os.O_RDONLY | os.O_DIRECTORY | FLAGS
        fd = None
        try:
            fd = os.open("/", options)
            for i, name in enumerate(p.parts[1:], 1):
                parent = os.fstat(fd)
                require(
                    parent.st_uid in (0, os.geteuid())
                    and (not parent.st_mode & 0o022 or parent.st_mode & stat.S_ISVTX),
                    UNAVAILABLE,
                )
                if create and i == len(p.parts) - 1:
                    try:
                        os.mkdir(name, 0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                other = os.open(name, options, dir_fd=fd)
                os.close(fd)
                fd = other
            directory = os.fstat(fd)
            require(
                directory.st_uid == os.geteuid() and stat.S_IMODE(directory.st_mode) == 0o700, UNAVAILABLE
            )
            yield fd
        except OSError:
            raise InputError(UNAVAILABLE) from None
        finally:
            if fd is not None:
                os.close(fd)

    def _write(self, prefix, kind, pid, **data):
        require(kind in TOOLS, "不支持该工具。")
        raw = compact(
            dict(
                schema=1,
                uid=os.geteuid(),
                issued=now(),
                process=_process(pid),
                nonce=secrets.token_hex(16),
                kind=kind,
                **data,
            )
        )
        require(len(raw) <= MAX_BYTES, "现场记录超出限制。请改用人工定位。")
        name = _digest(raw, prefix)
        with self._directory(create=prefix == "r") as fd:
            file = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | FLAGS, 0o600, dir_fd=fd)
            try:
                with os.fdopen(file, "wb") as stream:
                    os.fchmod(file, 0o600)
                    stream.write(raw)
                    stream.flush()
                    _private(os.fstat(file))
                    if prefix == "t":
                        # Keep exactly this inode alive in the issuing CLI until cancellation.
                        os.dup2(file, data["lease"], inheritable=False)
            except BaseException:
                os.unlink(name, dir_fd=fd)
                raise
        return name

    def _read(self, name, prefix, *, claim=False):
        identifier(name, prefix)
        with self._directory() as fd:
            try:
                opened = os.open(name, os.O_RDONLY | FLAGS, dir_fd=fd)
            except FileNotFoundError:
                raise InputError(MISSING) from None
            with os.fdopen(opened, "rb") as stream:
                item = os.fstat(opened)
                _private(item)
                if claim:
                    # Unlink before granting anything, even for a failed identity check.
                    # Only one racing reader can remove this unique directory entry.
                    require(
                        os.path.samestat(item, os.stat(name, dir_fd=fd, follow_symlinks=False)), UNAVAILABLE
                    )
                    os.unlink(name, dir_fd=fd)
                raw = stream.read(MAX_BYTES + 1)
        require(len(raw) == item.st_size and _digest(raw, prefix) == name, CHANGED)
        try:
            doc = parse(raw.decode("utf-8"))
            return (doc, item) if claim else doc
        except (ValueError, RecursionError, OverflowError):
            raise InputError(UNAVAILABLE) from None

    def _purge(self):
        # A crashed terminal or viewer cannot run its usual cleanup. Only examine
        # content-bound names and only retire expired records created on this boot.
        with self._directory(create=True) as fd, os.scandir(fd) as entries:
            boot = _process(os.getpid())[-1]
            for index, entry in enumerate(entries):
                if index >= 256:
                    break
                name = entry.name
                if not re.fullmatch("[rt][0-9a-f]{40}", name):
                    continue
                try:
                    doc = self._read(name, name[0])
                    ttl = SESSION_TTL if name[0] == "r" else TTL
                    if (
                        doc["uid"] == os.geteuid()
                        and doc["process"][2] == boot
                        and now() - doc["issued"] >= ttl
                    ):
                        self._read(name, name[0], claim=True)
                except (InputError, KeyError, IndexError, TypeError):
                    continue

    def register(self, kind, pid, payload):
        require(isinstance(payload, dict) and payload, "缺少登记材料。")
        self._purge()
        return self._write("r", kind, pid, payload=payload)

    def read(self, ref):
        doc = self._read(ref, "r")
        _validate(doc, ("payload",), SESSION_TTL)
        require(isinstance(doc["payload"], dict) and doc["payload"], UNAVAILABLE)
        return Record(ref, doc["kind"], doc["process"][0], doc["payload"])

    def prepare(self, record, target):
        _target(record.kind, target)
        require(record == self.read(record.id), "现场登记已经变更，请重新关联。")
        # Reserve a descriptor before computing the content hash. _write binds it
        # to the ticket so restoring its bytes under the same name cannot replay it.
        fd = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)
        release = weakref.finalize(self, os.close, fd)
        try:
            token = self._write(
                "t", record.kind, os.getpid(), registration=record.id, target=target, lease=fd
            )
        except BaseException:
            release()
            raise
        self._leases[token] = release
        return token

    def consume(self, token, kind, ref, pid):
        doc, item = self._read(token, "t", claim=True)
        _validate(doc, ("registration", "target", "lease"), TTL)
        require(doc["kind"] == kind and doc["registration"] == ref, MISMATCH)
        record = self.read(ref)
        require(record.kind == kind and record.pid == pid, MISMATCH)
        _target(kind, doc["target"])
        # The consumer has closed its own copy. Only an original, still-active
        # request has this exact unlinked file open at the issuer's reserved fd.
        lease = doc["lease"]
        require(type(lease) is int and 0 <= lease < 2**31, MISSING)
        try:
            held = os.stat(f"/proc/{doc['process'][0]}/fd/{lease}")
        except OSError:
            raise InputError(MISSING) from None
        require(held.st_nlink == 0 and os.path.samestat(held, item), MISSING)
        return record, doc["target"]

    def revoke(self, token):
        release = self._leases.pop(token, None)
        if release:
            release()
        try:
            self._read(token, "t", claim=True)
        except InputError:
            # Even if storage is unavailable, the issuer has closed its descriptor.
            pass

    def discard(self, kind, ref, pid):
        record = self.read(ref)
        require((record.kind, record.pid) == (kind, pid), "只能注销当前会话。")
        self._read(ref, "r", claim=True)
