"""Install the source CLI or a checked Linux release under a user prefix."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def copy_release(source, target):
    # Copy only listed artifacts. Local configuration, logs and site data stay behind.
    manifest = source / "SHA256SUMS"
    for line in manifest.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        relative = Path(name)
        path = source / relative
        if (relative.is_absolute() or ".." in relative.parts or path.resolve() != path
                or not path.is_file() or not relative.parts):
            raise ValueError("invalid release path")
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as src, out.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if hashlib.sha256(out.read_bytes()).hexdigest() != expected:
            raise ValueError("checksum mismatch for " + name)
        out.chmod(0o755 if name in ("dft", "dft-supervisor") else 0o644)
    shutil.copyfile(manifest, target / manifest.name)


def install(args):
    prefix = args.prefix.expanduser().resolve()
    home = prefix / "lib/dft-harness"
    link = prefix / "bin/dft"
    source = ROOT / "harness/build.py"
    release = not source.is_file()
    if os.path.lexists(link) or os.path.lexists(home):
        raise ValueError("installation exists, select another --prefix to keep it intact")
    if args.wave and (sys.version_info < (3, 10) or sys.implementation.name != "cpython"):
        raise ValueError("--wave requires CPython 3.10 or newer, set DFT_PYTHON before installing")
    if args.wave and args.offline and not args.wheelhouse:
        raise ValueError("--wave --offline requires --wheelhouse DIR")
    if args.wheelhouse and (not args.wave or not args.wheelhouse.is_dir()):
        raise ValueError("--wheelhouse requires --wave and a local directory")
    home.mkdir(parents=True)
    try:
        if release:
            copy_release(ROOT / "console", home)
            lock = home / ("requirements-py310.txt" if sys.version_info[:2] == (3, 10) else "requirements.txt")
        else:
            subprocess.run([sys.executable, "-IB", str(source), "--cli-only",
                            "--out", str(home / "dft.pyz")], check=True)
            for name in ("dft", "LICENSE", "THIRD_PARTY_NOTICES.txt"):
                shutil.copy(ROOT / name, home)
            lock = ROOT / ("requirements-wave-py310.txt" if sys.version_info[:2] == (3, 10) else "requirements-wave.txt")
        env = home / "runtime/env"
        python = env / "bin/python"
        if args.wave:
            subprocess.run([sys.executable, "-IB", "-m", "venv", str(env)], check=True)
            cmd = [str(python), "-IB", "-m", "pip", "--isolated", "--disable-pip-version-check",
                   "install", "--require-hashes", "--only-binary=:all:", "-r", str(lock)]
            if args.wheelhouse:
                cmd.extend(["--no-index", "--find-links", str(args.wheelhouse.resolve())])
            subprocess.run(cmd, check=True)
            subprocess.run([str(python), "-IB", "-c",
                            "import wave_mcp, mcp, pywellen, pyslang"], check=True)
        else:
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
        report = json.loads(subprocess.check_output(
            [str(home / "dft"), "doctor"],
            env={k: v for k, v in os.environ.items() if k != "DFT_PYTHON"}))
        if release and not report["pair_compatible"]:
            raise ValueError("incompatible Linux release, check CPU and file permissions")
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(home / "dft")
    except BaseException:
        shutil.rmtree(home)
        raise
    print("Installed", link)
    if str(link.parent) not in os.get_exec_path():
        import shlex
        print("Add to your shell: export PATH=" + shlex.quote(str(link.parent)) + ':"$PATH"')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local")
    parser.add_argument("--offline", action="store_true", help="never use a package index")
    parser.add_argument("--wave", action="store_true", help="install locked waveform readers (CPython 3.10 or newer)")
    parser.add_argument("--wheelhouse", type=Path, help="use only wheels from this directory")
    args = parser.parse_args()
    if sys.version_info < (3, 9) or not sys.platform.startswith("linux"):
        parser.error("Linux and Python 3.9+ are required")
    os.umask(0o022)
    try:
        install(args)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, "Installation failed: " + str(error) + "\n")
