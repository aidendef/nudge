#!/bin/sh
set -eu
exec nudge web --listen 0.0.0.0 --port 8765 --https-proxy
