#!/bin/sh
set -eu
mkdir -p .nudge/bin
ln -sf /usr/local/bin/promtool .nudge/bin/promtool
for config in targets/*/*/target.toml; do nudge register "$config"; done
exec nudge web --listen 0.0.0.0 --port 8765 --https-proxy
