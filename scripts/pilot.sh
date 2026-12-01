#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
uv venv --allow-existing --python 3.11 .venv
uv pip install --python .venv/bin/python -e .
cargo build --locked --release
if [ "$#" -eq 0 ]; then set -- --open-scope nudge; fi
exec .venv/bin/nudge web "$@"
