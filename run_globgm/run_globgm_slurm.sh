#!/usr/bin/env bash
# Builds the binaries (pixi run build), then launches the GLOBGM pipeline
# (run_globgm/scripts) with the slurm profile.
# Nextflow stays in the foreground for the whole run and submits each stage
# as its own job, so start this inside tmux/screen or with nohup.
set -euo pipefail

root="$(dirname "$(readlink -f "$0")")/.."
root="$(readlink -f "$root")"
cd "$root"

pixi run build

# launched from the run's output root, so .nextflow/ and logs/ land there
out="$root/../output/run_globgm"
mkdir -p "$out"
cd "$out"
pixi run --manifest-path "$root/pixi.toml" \
  nextflow -log logs/nextflow.log run "$root/run_globgm/scripts/main.nf" -profile slurm
