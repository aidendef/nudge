#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
uv venv --allow-existing --python 3.11 .venv
uv pip install --python .venv/bin/python -e . Flask==3.1.2 pytest==8.4.2
cargo build --locked --release
[ -x .nudge/bin/promtool ] || scripts/promtool.sh
if [ ! -d mock/backend/flask/.git ]; then
 git clone --quiet --depth 1 --branch 3.1.2 https://github.com/pallets/flask.git mock/backend/flask
fi
if [ ! -d mock/sre/prometheus/.git ]; then
 git clone --quiet --depth 1 --branch v3.5.0 https://github.com/prometheus/prometheus.git mock/sre/prometheus
fi
for config in targets/*/*/target.toml; do
 .venv/bin/nudge register "$config"
done
if [ "$#" -eq 0 ]; then set -- --open-scope nudge; fi
exec .venv/bin/nudge web "$@"
