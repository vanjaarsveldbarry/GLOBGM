# GLOBGM

GLOBGM is a global, two-layer groundwater model at 30 arc-second resolution (about 1 km) built on MODFLOW 6. 
This repository holds the code specific to the RAWS project.

## Requirements

Environments (`pixi.toml`):
```bash
pixi install            # default
```

## Directory layout

```
pixi.toml, pixi.lock     environment and the `build` task
run_globgm/
  run_globgm_local.sh    build, then run the workflow locally
  run_globgm_slurm.sh    build, then run the workflow with SLURM jobs
  scripts/
    globgm.toml          the run configuration
    main.nf              Nextflow workflow
    stages.nf            Nextflow processes and the per-phase sub-workflow
    nextflow.config      paths, caching, reports and the `slurm` profile
src/
  python/
    globgm_config.py     generates configs from globgm.toml
    make_subbasins.py    sub-basins from the local drain direction map
    make_d_top_2.py      top-of-layer-2 depth from DEM and confining layer
    make_fields.py       all model fields (geometry, K, storage, rivers,
                         drains, recharge, wells) for each phase
    globgm_raster.py     NetCDF raster layout shared with Fortran raster_io
    job_stats.py         SLURM resource summary written after a slurm run
  config_templates/      templates filled in by globgm_config.py
  fortran/
    CMakeLists.txt, CMakePresets.json
    _library/            raster I/O, utilities, METIS bindings
    build_topology/      sub-basin connectivity graph
    write_mf6_input/     METIS partitioning and MODFLOW 6 input writer
    write_mf6_outputs/   heads -> head / water-table-depth NetCDF
    mf6/                 MODFLOW 6 fork build (mf6 serial, mf6_par MPI)
tools/                   analysis scripts, not part of the model run

```

## Building

```bash
pixi run build [out]
```

This configures `src/fortran` with the `release` preset, builds in `<out>/work/build`, and installs METIS (64-bit indices), `build_topology`, `write_mf6_input`, `write_mf6_outputs`, `mf6` and `mf6_par` into `<out>/binaries`.

```bash
cd src/fortran
cmake --preset debug -B <out>/work/build-debug -DCMAKE_INSTALL_PREFIX=<out>/binaries
cmake --build <out>/work/build-debug --target install -j 8
```

## Running

Locally:

```bash
run_globgm/run_globgm_local.sh
```

On SLURM:

```bash
sbatch run_globgm/run_globgm_slurm.sh
```

## Workflow stages

| # | Stage | What it does |
|---|---|---|
| 0 | `globgm_config.py` | Reads `globgm.toml`, writes `config/` (`params.json`, `write_mf6_input_*.inp`, `mf6_model_*.inp`, `write_mf6_outputs_*.inp`) |
| 1 | `preprocess_inputs` | `make_subbasins`, `make_d_top_2`, `make_fields` → `preprocess_inputs/{subbasins.nc, d_top_2.nc, fields/steady-state, fields/transient}` |
| 2 | `build_topology` | Sub-basin graph → `build_topology/` |
| 3 | `write_mf6_input` | Partitions the sub-basins into solutions and sub-models with METIS, writes MODFLOW 6 input |
| 4 | `run_mf6` | One task per solution|
| 5 | `merge_mf6_output` | Hard-links all solutions into `run_mf6/<phase>/` |
| 6 | `write_mf6_outputs` | mf6 eads → NetCDF, one file per year for transient |

## Output (`out=` in the run scripts)

| Path | Contents |
|---|---|
| `binaries/` | Compiled executables |
| `config/` | `params.json` and `.inp` files |
| `preprocess_inputs/` | Sub-basins, `d_top_2` and all model fields read by mf6 |
| `build_topology/` | Sub-basin topology |
| `run_mf6/<phase>/` | MODFLOW 6 input, binary heads, list files |
| `write_mf6_outputs/steady-state/` | `hds.ss_l<layer>.nc`, `wtd.ss_l<layer>.nc` |
| `write_mf6_outputs/transient/` | `hds.tr.<yyyymmdd>_l<layer>.nc`, `wtd.tr.<yyyymmdd>_l<layer>.nc` |
| `logs/` | Logs and Nextflow summary stats|
| `work/` | Nextflow work directory|