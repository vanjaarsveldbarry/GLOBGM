#!/usr/bin/env bash
#SBATCH -p genoa
#SBATCH -J globgm_driver
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=24
#SBATCH --time=72:00:00
#SBATCH -o /gpfs/work4/0/prjs1222/globgm_port/GLOBGM/run_globgm/globgm_driver.%j.out

set -euo pipefail

script="$(readlink -f "$0")"
[[ -n "${SLURM_JOB_ID:-}" ]] && script="$(scontrol show job "$SLURM_JOB_ID" | grep -oP 'Command=\K\S+')"
root="$(dirname "$script")/.."
root="$(readlink -f "$root")"
cd "$root"

out="$root/../output/run_globgm"
mkdir -p "$out"
out="$(readlink -f "$out")"

pixi run build "$out"

# launched from the run's output root, so .nextflow/ and logs/ land there
cd "$out"
unset $(compgen -v SLURM_)
pixi run --manifest-path "$root/pixi.toml" \
  nextflow -log logs/nextflow.log run "$root/run_globgm/scripts/main.nf" -profile slurm
