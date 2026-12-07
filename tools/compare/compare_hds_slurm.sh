#!/usr/bin/env bash
#SBATCH -p genoa
#SBATCH -J compare_hds
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=192
#SBATCH --time=12:00:00
#SBATCH -o /gpfs/work4/0/prjs1222/globgm_port/GLOBGM/run_globgm/compare/compare_hds.%j.out

set -euo pipefail

root=/gpfs/work4/0/prjs1222/globgm_port/GLOBGM
export MPLBACKEND=Agg
pixi run -e dev --manifest-path "$root/pixi.toml" python "$root/run_globgm/compare/compare_hds.py"
