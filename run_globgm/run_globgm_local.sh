#!/usr/bin/env bash
set -euo pipefail

root="$(dirname "$(readlink -f "$0")")/.."
root="$(readlink -f "$root")"
cd "$root"

out="$root/../output/run_globgm"
mkdir -p "$out"
out="$(readlink -f "$out")"

pixi run build "$out"

cd "$out"
pixi run --manifest-path "$root/pixi.toml" \
  nextflow -log logs/nextflow.log run "$root/run_globgm/scripts/main.nf"
