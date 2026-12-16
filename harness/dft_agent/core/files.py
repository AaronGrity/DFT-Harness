"""Read a declared file, observing the descriptor and parent identities in use."""

import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.records import parse, text
from dft_agent.core.watch import observe_fd as _observe
from dft_agent.core.watch import observe_path


def open_input(base, name, directory=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    path = Path(name)
    require(
        not path.is_absolute() and path.parts and ".." not in path.parts and path.as_posix() == name,
        "只读取工程内的普通相对路径",
    )
    parent = os.open(base, flags)
    try:
        where = Path(base)
        _observe(where, parent)
        for part in path.parts[:-1]:
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
            where = where / part
            _observe(where, parent)
        mode = os.stat(path.name, dir_fd=parent, follow_symlinks=False).st_mode
        require(
            stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode),
            "输入类型不符，不能使用符号链接或特殊文件",
        )
        option = flags if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(path.name, option, dir_fd=parent)
        try:
            _observe(where / path.name, fd)
        except BaseException:
            os.close(fd)
            raise
        return fd
    except FileNotFoundError:
        _observe(Path(base) / path, None)
        raise
    finally:
        os.close(parent)


@contextmanager
def stable_stream(base, name):
    """Open only a regular single-link file, checking for changes while consumed."""
    fd = open_input(base, name)
    with os.fdopen(fd, "rb") as src:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "请使用单独的普通文件")
        yield src
        after = os.fstat(fd)
        require(
            (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            == (after.st_size, after.st_mtime_ns, after.st_ctime_ns),
            "文件在读取时发生变化",
        )


def read(base, name, limit=None):
    """With a size limit read bounded configuration bytes, otherwise hash incrementally."""
    with stable_stream(base, name) as src:
        if limit:
            result = src.read(limit + 1)
            require(len(result) <= limit, "输入文件超出大小限制")
            return result
        h = hashlib.sha256()
        for chunk in iter(lambda: src.read(1048576), b""):
            h.update(chunk)
        return src.tell(), h.hexdigest()


def read_json(path, limit=2**20):
    p = Path(path)
    return parse(read(p.parent.resolve(strict=True), p.name, limit).decode("utf-8"))


def local_file(base, ref):
    require(base is not None and text(ref), "missing local evidence")
    base = Path(base).resolve(strict=True)
    path = base / ref
    require(
        not Path(ref).is_absolute()
        and ".." not in Path(ref).parts
        and base in path.parents
        and path.resolve() == path,
        "invalid local evidence",
    )
    observe_path(path)
    require(path.is_file() and path.stat().st_nlink == 1, "invalid local evidence")
    return path
