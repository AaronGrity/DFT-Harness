"""Atomically create a fresh Flow review directory without replacing a prior one."""

import ctypes
import errno
import hashlib
import os
import re
import tempfile
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.flow.files import DIRS


def publish(output, files):
    require(output.name not in ("", ".", ".."), "请指定全新的输出目录")
    parent = output.parent.resolve(strict=True)
    dest = parent / output.name
    if os.path.lexists(dest):
        raise FileExistsError
    with tempfile.TemporaryDirectory(prefix=".dft-flow-", dir=parent) as tmp:
        draft = Path(tmp) / "review"
        draft.mkdir(mode=0o700)
        for name in DIRS:
            (draft / name).mkdir(mode=0o700)
        sums = []
        for key, data in sorted(files.items()):
            require(
                re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", key) and ".." not in Path(key).parts,
                "无效的生成文件名",
            )
            file = draft / key
            file.parent.mkdir(exist_ok=True, mode=0o700)
            with file.open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  {key}\n")
        with (draft / "SHA256SUMS").open("x", encoding="ascii") as f:
            os.fchmod(f.fileno(), 0o600)
            f.writelines(sums)
        # Never replace a concurrent creator, even if their directory is empty.
        libc = ctypes.CDLL(None, use_errno=True)
        require(hasattr(libc, "renameat2"), "需要 Linux renameat2 原子新建支持")
        if libc.renameat2(-100, os.fsencode(draft), -100, os.fsencode(dest), 1):
            code = ctypes.get_errno()
            if code == errno.EEXIST:
                raise FileExistsError
            raise OSError(code, os.strerror(code))
    return hashlib.sha256("".join(sums).encode("ascii")).hexdigest()
