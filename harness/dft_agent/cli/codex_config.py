"""Reversible edits to one managed TOML block and one private Skill directory."""

import fcntl
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from dft_agent.core.errors import InputError, require
from dft_agent.core.files import read

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10 have no standard TOML reader.
    tomllib = None


BEGIN = b"\n# >>> DFT Harness (managed)\n"
END = b"# <<< DFT Harness\n"
RECEIPT = ".dft-harness.json"
CONFLICT = "已有同名 MCP 或配置冲突，保留原配置。请检查 codex mcp list 和 config.toml"
MODIFIED = "DFT 配置或 Skill 已被修改或由其他安装管理，未覆盖。请先核对本地改动"
LIMIT = 4 * 1024 * 1024
INVALID = "无法解析 config.toml，已保留原文件"
COMPLEX = "复杂 TOML 请使用 Python 3.11+ 执行 setup"


def user_config():
    """Codex config follows CODEX_HOME. Personal skills always live under HOME."""
    override = os.getenv("CODEX_HOME")
    return (Path(override) if override else Path.home() / ".codex") / "config.toml"


def _check_config(raw, *, add_prompt_hook=False):
    """Leave unrelated settings byte-for-byte intact. Never serialize user TOML."""
    text = raw.decode("utf-8")
    if tomllib is not None:
        try:
            servers = tomllib.loads(text).get("mcp_servers", {})
        except ValueError:
            raise InputError(INVALID) from None
        require(isinstance(servers, dict) and not {"dft", "dft_project", "dft_flow", "dft_runner"}.intersection(servers),
                CONFLICT)
        return
    # On older Python only extend ordinary, unambiguous server tables. Do not
    # attempt to rewrite dotted keys, inline server maps or escaped headers.
    depth = 0
    table = ""
    prompt_array = False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        require('"""' not in line and "'''" not in line, COMPLEX)
        # Mask strings and comments before checking simple assignments and
        # arrays. Never guess whether a header is inside an unfinished value.
        syntax = re.sub(r'''("(?:[^"\\]|\\.)*"|'[^']*')''', "s", line).split("#", 1)[0].strip()
        require('"' not in syntax and "'" not in syntax, COMPLEX)
        continuation = depth > 0
        depth += syntax.count("[") - syntax.count("]")
        require(depth >= 0, INVALID)
        if continuation:
            continue
        if line.startswith("["):
            require(depth == 0 and re.fullmatch(r"\[.+\]", syntax), INVALID)
            key = line
        else:
            left, _, right = syntax.partition("=")
            require(left.strip() and right.strip(), INVALID)
            key = line.split("=", 1)[0]
        require("\\" not in key, COMPLEX)
        normalized = re.sub(r"""[\s"']""", "", key)
        if add_prompt_hook:
            # An array of tables can be extended. An inline array or map cannot.
            name = normalized.split("#", 1)[0]
            if name.startswith("["):
                table = name.strip("[]")
                require(name != "[[hooks]]", CONFLICT)
                if table == "hooks.UserPromptSubmit":
                    require(name == "[[hooks.UserPromptSubmit]]", CONFLICT)
                    prompt_array = True
                elif table.startswith("hooks.UserPromptSubmit."):
                    require(prompt_array, CONFLICT)
            else:
                full = table + "." + name if table else name
                require(full not in ("hooks", "hooks.UserPromptSubmit")
                        and (prompt_array or not full.startswith("hooks.UserPromptSubmit.")), CONFLICT)
        if re.match(r"^\[*mcp_servers(?:[.\]#]|$)", normalized):
            header = re.match(r"^\[mcp_servers\.([A-Za-z0-9_-]+)(?:\.|\])", normalized)
            require(header and header[1] not in ("dft", "dft_project", "dft_flow", "dft_runner"), CONFLICT)
    require(depth == 0, INVALID)


def _safe_dir(path):
    require(path.is_absolute() and path.resolve() == path and
            (not os.path.lexists(path) or path.is_dir()), "接入目录必须是普通目录，不能包含符号链接")


def _skill_contents(skill, names):
    _safe_dir(skill)
    contents = {}
    if skill.exists():
        expected = set(names) | {RECEIPT}
        directories = {Path(name).parent.as_posix() for name in expected}
        for path in skill.rglob("*"):
            relative = path.relative_to(skill).as_posix()
            require(not path.is_symlink(), MODIFIED)
            if path.is_dir():
                require(relative in directories, MODIFIED)
            else:
                require(relative in expected, MODIFIED)
                contents[relative] = read(skill, relative, LIMIT)
        # A project can reuse an identical personal skill. In this case it
        # owns just a receipt, so Codex discovers only one SKILL.md.
        require(set(contents) in (expected, {RECEIPT}), MODIFIED)
    return contents


def same_skill(skill, files):
    try:
        found = _skill_contents(skill, files)
    except (InputError, OSError):
        return False
    return found.pop(RECEIPT, None) is not None and found == files


def _snapshot(config, skill, names):
    _safe_dir(config.parent)
    raw = read(config.parent, config.name, LIMIT) if os.path.lexists(config) else None
    return raw, _skill_contents(skill, names)


def _receipt(scope, block, files, had_config):
    digest = hashlib.sha256(block)
    for name, data in sorted(files.items()):
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return json.dumps(dict(schema=1, scope=scope, sha256=digest.hexdigest(),
                           had_config=had_config), sort_keys=True).encode() + b"\n"


def _restore_markers(text):
    """Codex can move the end comment after a new server or drop the first.

    Recover only the fixed, single-table layout we emit. The receipt must
    still match this table byte for byte before anything can be changed.
    """
    require(text.count(END) == 1, MODIFIED)
    candidate = re.search(rb"(?m)^\[mcp_servers\.dft\]\n(?:[a-z_]+ = [^\n]+\n)+", text)
    require(candidate, MODIFIED)
    prefix = text[:candidate.start()]
    suffix = text[candidate.end():]
    require(END in suffix and END not in prefix, MODIFIED)
    if BEGIN in text:
        require(prefix.endswith(BEGIN), MODIFIED)
        prefix = prefix.removesuffix(BEGIN)
    else:
        prefix = prefix.removesuffix(b"\n")
    return prefix + BEGIN + candidate[0] + END + suffix.replace(END, b"", 1)


def _edit(scope, before, tables, files):
    raw, installed = before
    text = raw or b""
    if scope == "global" and installed:
        text = _restore_markers(text)
    prefix, marker, rest = text.partition(BEGIN)
    body, end, suffix = rest.partition(END)
    had_config = raw is not None
    if marker or installed:
        require(marker and end and installed and text.count(BEGIN) == text.count(END) == 1, MODIFIED)
        owned = installed.copy()
        receipt = owned.pop(RECEIPT)
        had_config = json.loads(receipt)["had_config"]
        require(type(had_config) is bool and
                receipt == _receipt(scope, BEGIN + body + END, owned, had_config), MODIFIED)
        # An assignment under our last table belongs to that table even if it
        # was appended after the end marker. Never move it to another table.
        following = (s.strip() for s in suffix.splitlines() if s.strip() and not s.lstrip().startswith(b"#"))
        require(next(following, b"[").startswith(b"["), MODIFIED)
    separator = b"\n" if prefix and suffix and not (prefix.endswith(b"\n") or suffix.startswith(b"\n")) else b""
    clean = prefix + separator + suffix
    require(b"# >>> DFT Harness" not in clean and b"# <<< DFT Harness" not in clean, MODIFIED)
    _check_config(clean, add_prompt_hook="\n[[hooks.UserPromptSubmit]]\n" in tables)
    if not tables:
        return (clean if had_config or clean else None), {}
    block = BEGIN + tables.encode("utf-8") + END
    updated = prefix + block + suffix
    require(len(updated) <= LIMIT, "config.toml 超出大小限制")
    if tomllib is not None:
        try:
            tomllib.loads(updated.decode("utf-8"))
        except ValueError:
            raise InputError(CONFLICT) from None
    return updated, {**files, RECEIPT: _receipt(scope, block, files, had_config)}


def _mkdir(path):
    if not path.exists():
        _mkdir(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
    _safe_dir(path)


def _publish(config, skill, before, after, names):
    """Stage on each target filesystem. The config rename is the commit point."""
    raw, contents = after
    with tempfile.TemporaryDirectory(dir=skill.parent) as folder, \
            tempfile.TemporaryDirectory(dir=config.parent) as staging:
        old, new = Path(folder) / "old", Path(folder) / "new"
        temp = Path(staging) / "config.toml"
        for name, data in contents.items():
            path = new / name
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.write_bytes(data)
            path.chmod(0o600)
        if raw is not None:
            temp.write_bytes(raw)
            temp.chmod(0o600)
        require(_snapshot(config, skill, names) == before, MODIFIED)
        if before[1]:
            skill.rename(old)
        try:
            if contents:
                new.rename(skill)
            if raw is None:
                config.unlink()
            else:
                temp.replace(config)
        except BaseException:
            if contents and not new.exists():
                skill.rename(new)
            if old.exists():
                old.rename(skill)
            raise


def update(config, skill, scope, tables, files, preview, reuse=False):
    before = _snapshot(config, skill, files)
    after = _edit(scope, before, tables, {} if reuse else files)
    if before == after or preview:
        return before != after
    _mkdir(config.parent)
    _mkdir(skill.parent)
    lock = os.open(config.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _publish(config, skill, before, after, files)
    finally:
        os.close(lock)
    return True
