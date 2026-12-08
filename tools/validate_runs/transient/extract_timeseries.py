import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import netCDF4
import numpy as np
import pandas as pd

run_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/transient")
out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/transient")
validation_dir = Path("/gpfs/work4/0/prjs1222/chapter2/output/5_initial_validation")
regions = {"global": (-90.0, 90.0, -180.0, 180.0), "australia": (-44.0, -10.0, 112.0, 154.0)}
region = sys.argv[1] if len(sys.argv) > 1 else "global"
lat_min, lat_max, lon_min, lon_max = regions[region]
model = "globgm_port"

out_dir.mkdir(parents=True, exist_ok=True)

validation = {
    resolution: (
        lambda d: d[d.lat.between(lat_min, lat_max) & d.lon.between(lon_min, lon_max)].reset_index(drop=True)
    )(pd.read_parquet(validation_dir / f"validation_timeseries_{resolution}.parquet"))
    for resolution in ("annual", "monthly")
}
stations = pd.concat([v[["gerbil_id", "lat", "lon", "layer_no"]] for v in validation.values()]).drop_duplicates("gerbil_id").reset_index(drop=True)

files = sorted(run_dir.glob("wtd.tr.*_l1.nc"))
with netCDF4.Dataset(files[0]) as nc:
    lat, lon = nc["lat"][:], nc["lon"][:]
rows = np.rint((stations.lat.to_numpy() - lat[0]) / (lat[1] - lat[0])).astype(np.int64)
cols = np.rint((stations.lon.to_numpy() - lon[0]) / (lon[1] - lon[0])).astype(np.int64)
use_l2 = stations.layer_no.to_numpy() == 2
band = 1024
bands = [
    (b * band, (b + 1) * band, cols[rows // band == b].min(), cols[rows // band == b].max() + 1, rows // band == b)
    for b in np.unique(rows // band)
]


def extract(l1_file):
    values = np.full((2, len(stations)), np.nan)
    for i, layer_file in enumerate((l1_file, l1_file.with_name(l1_file.name.replace("_l1.nc", "_l2.nc")))):
        with netCDF4.Dataset(layer_file) as nc:
            for r0, r1, c0, c1, sel in bands:
                values[i, sel] = np.ma.filled(nc["data"][r0:r1, c0:c1][rows[sel] - r0, cols[sel] - c0].astype(np.float64), np.nan)
    return np.where(use_l2, values[1], values[0])


with ProcessPoolExecutor(max_workers=int(os.environ.get("SLURM_CPUS_PER_TASK", 8)), mp_context=multiprocessing.get_context("fork")) as pool:
    sims = list(pool.map(extract, files))

monthly_sim = pd.DataFrame(
    {
        "gerbil_id": np.tile(stations.gerbil_id.to_numpy(), len(files)),
        "time": np.repeat(pd.to_datetime([f.name.split(".")[2].split("_")[0] for f in files]).to_period("M").to_timestamp(), len(stations)),
        "sim_wtd": np.concatenate(sims),
    }
)
sims_by_resolution = {
    "monthly": monthly_sim,
    "annual": monthly_sim.assign(time=monthly_sim.time.dt.to_period("Y").dt.to_timestamp()).groupby(["gerbil_id", "time"], as_index=False).sim_wtd.mean(),
}

for resolution, obs in validation.items():
    result = (
        obs.drop(columns=["sim_wtd", "artesian_pct"])
        .assign(time=pd.to_datetime(obs.time))
        .merge(sims_by_resolution[resolution], on=["gerbil_id", "time"], how="inner")
        .dropna(subset=["sim_wtd", "obs_wtd"])
        .assign(time=lambda d: d.time.dt.date)
        .sort_values(["gerbil_id", "time"])
        [["gerbil_id", "cell_id", "lat", "lon", "time", "layer_no", "obs_wtd", "sim_wtd", "obs_freq", "mean_obs_wtd", "depthCat", "elevation"]]
    )
    result.to_parquet(out_dir / f"{model}_validation_timeseries_{resolution}_{region}.parquet")
    print(f"{resolution}: {len(result)} rows, {result.gerbil_id.nunique()} wells")
