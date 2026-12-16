"""Bounded local file picker. Names and stat data never enter project evidence or model calls."""

import os
import stat
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path

from dft_agent.core.errors import require
from dft_agent.core.resources import HOME
from dft_agent.core.text import clean

# Breadth first so a large TSDB or generated tree does not bury top-level inputs.
DEPTH = 2
DIRECTORIES = 128
ENTRIES = 4096
PER_DIRECTORY = 1024
VISIBLE = 96
SKIP = {"__pycache__", "node_modules", "target", "dist", "venv", "tsdb_outdir"}
LABELS = {"project": "工程", "log": "日志", "wave": "波形报告"}
HINTS = {
    "project": "核对来源后打开工程描述。会按描述读取其声明的设计和依赖。",
    "log": "打开一份独立日志，核对同名 .exit。可定位规则和首错，不计入工程通过数。",
    "wave": "打开诊断结果 JSON。波形仅作独立观察。",
}
GROUPS = {
    "HDL": (".v", ".sv", ".vhd", ".vhdl", ".vg"),
    "脚本": (".do", ".tcl", ".dofile"),
    "约束": (".sdc", ".upf"),
    "ICL / PDL": (".icl", ".pdl"),
    "VCD / FST": (".vcd", ".fst"),
}


def _category(name):
    name = name.casefold()
    if name in ("dft.project.json", "project.json") or name.endswith(".dft.json"):
        return "project"
    if name == "transcript" or name.endswith((".log", ".rpt")):
        return "log"
    if name.endswith(".wave.json"):
        return "wave"
    return next((k for k, extensions in GROUPS.items() if name.endswith(extensions)), None)


def _identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def input_stamps(source):
    """Check explicit prompt inputs and their implicit exit record before and after reading."""
    from dft_agent.diagnostics.logs import exit_file

    receipt = exit_file(source.log) if source.log else None
    paths = [source.log, receipt, source.wave, source.index, source.bundle]
    if source.project and source.project not in ("stack", "ssn"):
        paths.append(Path(source.project))
    result = []
    if source.run_dir:
        run = source.run_dir
        info = run.lstat()
        require(
            stat.S_ISDIR(info.st_mode) and run.resolve(strict=True) == Path(os.path.abspath(run)),
            "请使用运行目录的原路径。",
        )
        result.append((info.st_dev, info.st_ino, info.st_mode))
    for path in filter(None, paths):
        try:
            st = path.lstat()
        except FileNotFoundError:
            if path != receipt:
                raise
            result.append(None)
            continue
        try:
            resolved = path.resolve(strict=True)
        except RuntimeError:
            require(False, "请核对输入文件与目录，不能使用符号链接。")
        require(
            stat.S_ISREG(st.st_mode) and resolved == Path(os.path.abspath(path)),
            "请使用普通文件，路径不能含符号链接。",
        )
        if path == receipt:
            require(st.st_size <= 128, "请核对同名 .exit 的文件类型与大小。")
        result.append(_identity(st))
    return tuple(result)


@dataclass(frozen=True)
class Candidate:
    kind: str
    relative: str
    identity: tuple

    def checked(self, root):
        path = root / self.relative
        changed = "所选文件已变更或不可用，请刷新目录后重新选择。"
        st = path.lstat()
        require(
            stat.S_ISREG(st.st_mode)
            and path.resolve(strict=True) == path
            and _identity(st) == self.identity,
            changed,
        )
        if self.kind == "log":
            from dft_agent.diagnostics.logs import exit_file

            try:
                rc = exit_file(path).lstat()
            except FileNotFoundError:
                pass
            else:
                require(
                    stat.S_ISREG(rc.st_mode) and rc.st_size <= 128, "请核对同名 .exit 的文件类型与大小。"
                )
        return path


@dataclass(frozen=True)
class Listing:
    root: Path
    items: dict
    counts: dict
    partial: bool

    @property
    def summary(self):
        return "   ".join(f"{key} {self.counts[key]}" for key in GROUPS if self.counts.get(key))


def _open_dir(root, relative):
    # Avoid following links even if a directory is replaced during the walk.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in relative.parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _sample_directories(fd, folder):
    """Recognize a separate source or release tree by its files, without reading them."""
    if folder == "harness":
        markers = ("agent.py", "flow.csv", "modules.txt")
        samples = ("examples", "integrations", "tests", "workbench")
    elif folder == "console":
        markers = ("dft.pyz", "dft-supervisor", "versions.json")
        samples = ("examples", "reset", "xtrace", "pattern")
    else:
        return ()
    try:
        if all(stat.S_ISREG(os.stat(f, dir_fd=fd, follow_symlinks=False).st_mode) for f in markers):
            return samples
    except OSError:
        pass
    return ()


def discover(directory):
    root = Path(directory).resolve(strict=True)
    require(root.is_dir(), "请指定有效的工作目录。")
    package = HOME if HOME.is_dir() else HOME.parent
    # Suppress the application's own test assets. Never walk the filesystem root.
    if root in (Path("/"), package):
        return Listing(root, {}, {}, False)
    ignored = {package}
    # A checkout can contain its own paired release. Ignore both halves when
    # looking at that installation, never a user's unrelated "harness" directory.
    if (
        root == package.parent
        and package.name in ("harness", "console")
        and (root / "dft").is_file()
        and (root / "harness/dft_agent/__init__.py").is_file()
    ):
        ignored.update(root / name for name in ("harness", "console", "runtime", "exports", "build"))
    found = []
    counts = Counter()
    pending = deque([Path()])
    directory_count = entries = 0
    partial = False
    while pending and entries < ENTRIES and directory_count < DIRECTORIES:
        relative = pending.popleft()
        directory_count += 1
        children = []
        try:
            fd = _open_dir(root, relative)
            try:
                samples = _sample_directories(fd, (root / relative).name)
                with os.scandir(fd) as it:
                    for index, entry in enumerate(it):
                        if index >= PER_DIRECTORY or entries >= ENTRIES:
                            partial = True
                            break
                        entries += 1
                        name = entry.name
                        if name.startswith(".") or name != clean(name) or name != name.strip():
                            continue
                        rel = relative / name
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if (
                                    len(rel.parts) <= DEPTH
                                    and name not in SKIP
                                    and name not in samples
                                    and root / rel not in ignored
                                ):
                                    children.append(rel)
                                continue
                            kind = _category(name)
                            if kind and entry.is_file(follow_symlinks=False):
                                if kind in LABELS:
                                    meta = entry.stat(follow_symlinks=False)
                                    if not stat.S_ISREG(meta.st_mode):
                                        continue
                                    found.append(Candidate(kind, str(rel), _identity(meta)))
                                counts[kind] += 1
                        except OSError:
                            partial = True
            finally:
                os.close(fd)
        except OSError:
            if not relative.parts:
                raise
            partial = True
        pending.extend(sorted(children))

    def rank(row):
        return (
            list(LABELS).index(row.kind),
            row.relative.count("/"),
            Path(row.relative).name != "dft.project.json",
            row.relative.casefold(),
            row.relative,
        )

    items = {row.relative: row for row in sorted(found, key=rank)[:VISIBLE]}
    return Listing(root, items, dict(counts), partial or bool(pending) or len(found) > VISIBLE)
