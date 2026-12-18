#!/bin/sh
set -eu
base=$(dirname "$(readlink -f -- "$0")")
python=${DFT_PYTHON:-}
if [ -z "$python" ]; then
  python=$(command -v python3.11 || command -v python3.10 || command -v python3.9 || command -v python3 || true)
fi
if [ -z "$python" ]; then
  echo "Python 3.9+ required. Set DFT_PYTHON to a Python executable." >&2
  exit 1
fi
exec "$python" -IB "$base/packaging/install.py" "$@"
