import sys
from pathlib import Path
import numpy as np
import pandas as pd
import xarray as xr

run_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/steady-state")
out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/steady_state")
reference = Path("/gpfs/work4/0/prjs1222/chapter2/output/11_additional_validation/model_comparison/validation_biases.parquet")
regions = {"global": (-90.0, 90.0, -180.0, 180.0), "australia": (-44.0, -10.0, 112.0, 154.0)}
region = sys.argv[1] if len(sys.argv) > 1 else "global"
lat_min, lat_max, lon_min, lon_max = regions[region]
new_model = "globgm_port"

out_dir.mkdir(parents=True, exist_ok=True)

df = pd.read_parquet(reference)
df = df[df.lat.between(lat_min, lat_max) & df.lon.between(lon_min, lon_max)].reset_index(drop=True)

points = {"lat": xr.DataArray(df.lat.to_numpy(), dims="points"), "lon": xr.DataArray(df.lon.to_numpy(), dims="points")}
l1, l2 = [xr.open_dataset(run_dir / f"wtd.ss_l{layer}.nc")["data"].load().sel(points, method="nearest").to_numpy() for layer in (1, 2)]
df[f"wtd_{new_model}"] = np.where(np.isnan(l1), l2, l1)
df[f"bias_{new_model}"] = (df[f"wtd_{new_model}"] - df.mean_obs_wtd).abs()

models = [c.removeprefix("wtd_") for c in df.columns if c.startswith("wtd_")]
common = df.dropna(subset=[f"wtd_{m}" for m in models] + ["mean_obs_wtd"])

summary = pd.DataFrame(
    {
        m: {
            "n_stations": common[f"bias_{m}"].size,
            "mae": common[f"bias_{m}"].mean(),
            "median_ae": common[f"bias_{m}"].median(),
            "mean_signed_bias": (common[f"wtd_{m}"] - common.mean_obs_wtd).mean(),
            "rmse": np.sqrt(((common[f"wtd_{m}"] - common.mean_obs_wtd) ** 2).mean()),
            "spearman_r": common[f"wtd_{m}"].corr(common.mean_obs_wtd, method="spearman"),
            "frac_better_than_new": (common[f"bias_{m}"] < common[f"bias_{new_model}"]).mean(),
        }
        for m in models
    }
).T.sort_values("median_ae")

df.to_parquet(out_dir / f"validation_biases_{region}.parquet")
summary.to_csv(out_dir / f"summary_{region}.csv")
print(f"{len(df)} stations in {region}, {len(common)} with all models valid")
print(summary.to_string(float_format=lambda x: f"{x:.3f}"))
