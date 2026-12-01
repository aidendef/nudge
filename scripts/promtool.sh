#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
case "$(uname -s)/$(uname -m)" in
 Darwin/arm64) platform=darwin-arm64; sum=c17bc2c992f0b5515eebe2b4ccd626214f8e309a0fe6ec40ed13c42ec13d05fb ;;
 Linux/x86_64) platform=linux-amd64; sum=e811827af26d822afb09a4f28314f61b618b12cff5369835a67f674d8b46f39a ;;
 Linux/aarch64) platform=linux-arm64; sum=173389cc42bf09c4e6e54cb53fa07a5a835d7c261e14775d2183181d6e385d1c ;;
 *) echo "Unsupported promtool platform" >&2; exit 1 ;;
esac
mkdir -p .nudge/bin
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
bundle=prometheus-3.5.0.$platform
curl -fsSL --retry 3 "https://github.com/prometheus/prometheus/releases/download/v3.5.0/$bundle.tar.gz" -o "$tmp/package"
(cd "$tmp" && echo "$sum  package" | shasum -a 256 -c -)
tar -xzf "$tmp/package" -C "$tmp" "$bundle/promtool"
install -m 755 "$tmp/$bundle/promtool" .nudge/bin/promtool
