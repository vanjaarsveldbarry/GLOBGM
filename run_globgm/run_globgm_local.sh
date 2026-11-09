#!/usr/bin/env bash
set -euo pipefail

root="$(dirname "$(readlink -f "$0")")/.."
root="$(readlink -f "$root")"
cd "$root"

pixi run build

# out="$root/../output/run_globgm"
# mkdir -p "$out"
# cd "$out"
# pixi run --manifest-path "$root/pixi.toml" \
#   nextflow -log logs/nextflow.log run "$root/run_globgm/scripts/main.nf"
