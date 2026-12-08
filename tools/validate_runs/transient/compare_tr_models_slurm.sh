#!/usr/bin/env bash
#SBATCH -p genoa
#SBATCH -J compare_tr_models
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=64
#SBATCH --time=06:00:00
#SBATCH -o /gpfs/work4/0/prjs1222/globgm_port/GLOBGM/tools/validate_runs/transient/compare_tr_models.%j.out

set -euo pipefail

root=/gpfs/work4/0/prjs1222/globgm_port/GLOBGM
here=$root/tools/validate_runs/transient
region=${1:-global}
run_dir=${2:-/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/transient}
out_dir=${3:-/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/transient}
export MPLBACKEND=Agg
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/extract_timeseries.py" "$region" "$run_dir" "$out_dir"
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/compare_kge.py" "$region" "$out_dir"
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/plot_tr_comparison.py" "$region" "$out_dir"
