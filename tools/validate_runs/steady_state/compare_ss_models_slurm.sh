#!/usr/bin/env bash
#SBATCH -p genoa
#SBATCH -J compare_ss_models
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=192
#SBATCH --exclusive
#SBATCH --time=02:00:00
#SBATCH -o /gpfs/work4/0/prjs1222/globgm_port/GLOBGM/tools/validate_runs/steady_state/compare_ss_models.%j.out

set -euo pipefail

root=/gpfs/work4/0/prjs1222/globgm_port/GLOBGM
here=$root/tools/validate_runs/steady_state
region=${1:-global}
run_dir=${2:-/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/steady-state}
out_dir=${3:-/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/steady_state}
export MPLBACKEND=Agg
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/compare_ss_models.py" "$region" "$run_dir" "$out_dir"
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/plot_ss_bias_cdf.py" "$region" "$out_dir"
pixi run -e dev --manifest-path "$root/pixi.toml" python "$here/plot_ss_maps.py" "$region" "$run_dir" "$out_dir/plots"
