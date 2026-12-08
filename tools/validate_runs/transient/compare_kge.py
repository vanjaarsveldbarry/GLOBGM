import sys
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

region = sys.argv[1] if len(sys.argv) > 1 else "global"
out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/transient")
reference = Path("/gpfs/work4/0/prjs1222/chapter2/output/11_additional_validation/tr_comparison/combined_validation_kge.parquet")
model = "globgm_port"
min_samples = {"annual": 8, "monthly": 96}
eps = 1e-6


def kge_np_skill(station, n_min):
    valid = station[["obs_wtd", "sim_wtd"]].notna().all(axis=1) & (station.obs_wtd >= 0) & (station.sim_wtd >= 0)
    obs = (station.elevation - station.obs_wtd)[valid].to_numpy(np.float64)
    sim = (station.elevation - station.sim_wtd)[valid].to_numpy(np.float64)
    if len(obs) < n_min or np.std(obs) < eps or np.std(sim) < eps:
        return np.nan
    mean_obs, mean_sim = obs.mean(), sim.mean()
    if abs(mean_obs) < eps:
        return np.nan
    obs_abs, sim_abs = np.abs(np.sort(obs)), np.abs(np.sort(sim))
    obs_sum, sim_sum = obs_abs.sum(), sim_abs.sum()
    alpha_fdc = 0.0 if obs_sum < eps or sim_sum < eps else 1 - 0.5 * np.abs(sim_abs / sim_sum - obs_abs / obs_sum).sum()
    kge = 1 - np.sqrt((spearmanr(obs, sim)[0] - 1) ** 2 + (alpha_fdc - 1) ** 2 + (mean_sim / mean_obs - 1) ** 2)
    alpha_bench = 0.0 if obs_sum < eps or len(obs) * abs(mean_obs) < eps else 1 - 0.5 * np.abs(1 / len(obs) - obs_abs / obs_sum).sum()
    bench = 1 - np.sqrt(1 + (alpha_bench - 1) ** 2)
    return (kge - bench) / (1 - bench)


stored = pd.read_parquet(reference).astype({"gerbil_id": np.int64})
results = []
for resolution, n_min in min_samples.items():
    ts = pd.read_parquet(out_dir / f"{model}_validation_timeseries_{resolution}_{region}.parquet")
    skill = ts.groupby("gerbil_id").apply(kge_np_skill, n_min, include_groups=False).dropna().rename("KGE_NP_skill").reset_index()
    region_stations = ts.gerbil_id.unique()
    results.append(skill.assign(model=model, resolution=resolution))
    results.append(stored[(stored.resolution == resolution) & stored.gerbil_id.isin(region_stations)])
combined = pd.concat(results, ignore_index=True)
combined.to_parquet(out_dir / f"combined_validation_kge_{region}.parquet")

wide = combined.pivot_table(index=["resolution", "gerbil_id"], columns="model", values="KGE_NP_skill")
summaries = []
for resolution, table in wide.groupby(level="resolution"):
    common = table.dropna()
    summaries.append(
        pd.DataFrame(
            {
                "n_stations_all": table.notna().sum(),
                "median_skill_all": table.median(),
                "n_stations_common": common.notna().sum(),
                "median_skill_common": common.median(),
                "mean_skill_common": common.mean(),
                "frac_skill_gt_0_common": (common > 0).mean(),
                "frac_better_than_new_common": common.gt(common[model], axis=0).mean(),
            }
        ).assign(resolution=resolution).sort_values("median_skill_common", ascending=False)
    )
summary = pd.concat(summaries).reset_index().set_index(["resolution", "model"])
summary.to_csv(out_dir / f"summary_{region}.csv")
print(summary.to_string(float_format=lambda x: f"{x:.3f}"))
