#!/bin/bash
#SBATCH -J merge_forcing
#SBATCH -p fat_genoa
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=192
#SBATCH --exclusive
#SBATCH -t 3-00:00:00
#SBATCH -o /gpfs/work4/0/prjs1222/globgm_port/GLOBGM/tools/temp_processing/merge_forcing.%j.out
# Merge the downloaded clone tiles of all periods into global 30" forcing, one file per variable.
# sbatch run_merge_forcing.sh
set -euo pipefail
inp=/gpfs/work4/0/prjs1222/globgm_port/input

cd /gpfs/work4/0/prjs1222/globgm_port/GLOBGM
pixi run python tools/temp_processing/merge_forcing.py \
  "$inp/forcing_30sec" "$inp/forcing_30sec_global/1979_2019" 1979_1994 1995_2009 2010_2019
