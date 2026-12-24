#!/bin/sh
# Build the Linux tarball from a locally compiled, locked supervisor.
set -eu
cd "$(dirname "$(readlink -f -- "$0")")/.."
umask 022
test "$(uname -sm)" = "Linux x86_64" || { echo "Linux x86_64 required" >&2; exit 1; }
version=$(sed -n 's/^version = "\([0-9.]*\)"$/\1/p' pyproject.toml)
test -n "$version"
if [ -n "${GITHUB_REF_NAME:-}" ] && [ "${GITHUB_REF_TYPE:-}" = tag ]; then
    test "$GITHUB_REF_NAME" = "v$version" || { echo "Tag differs from pyproject.toml" >&2; exit 1; }
fi
name=dft-harness-$version-linux-x86_64
out=${1:-dist}
engine=${2:-supervisor/target/release/dft-supervisor}
python=${DFT_PYTHON:-python3}
mkdir -p "$out"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
root="$tmp/$name"
mkdir -p "$root/packaging"
cp install.sh dft LICENSE THIRD_PARTY_NOTICES.txt "$root/"
cp packaging/install.py "$root/packaging/"
cp packaging/INSTALL.md "$root/README.md"
"$python" -IB harness/build.py --cli-only --engine "$engine" --out "$root/console"
(cd "$root/console" && sha256sum -c --quiet SHA256SUMS)
"$root/install.sh" --offline --prefix "$tmp/prefix"
"$tmp/prefix/bin/dft" doctor | "$python" -IB -c 'import json,sys;sys.exit(not json.load(sys.stdin)["pair_compatible"])'
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --use-compress-program='gzip -n' \
    -cf "$tmp/bundle.tar.gz" -C "$tmp" "$name"
mv -n "$tmp/bundle.tar.gz" "$out/$name.tar.gz"
test ! -e "$tmp/bundle.tar.gz" || { echo "Choose a fresh output directory" >&2; exit 1; }
(cd "$out" && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
