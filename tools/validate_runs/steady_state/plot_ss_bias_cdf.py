import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

region = sys.argv[1] if len(sys.argv) > 1 else "global"
in_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/steady_state")
out_dir = in_dir / "plots"
out_dir.mkdir(parents=True, exist_ok=True)

df = pd.read_parquet(in_dir / f"validation_biases_{region}.parquet")
models = [c.removeprefix("bias_") for c in df.columns if c.startswith("bias_")]

labels = {
    "globgm_port": "GLOBGM port",
    "globgm_v1.1": "GLOBGM v1.1",
    "ml_globgm_v1.1": "ML-GLOBGM v1.1",
    "globgm_v1.0": "GLOBGM v1.0",
    "fan_etal_2017": "Fan et al. (2017)",
    "reinecke_etal_2020": "Reinecke et al. (2020)",
    "deGraaf_2017": "De Graaf et al. (2017)",
}
other_colors = iter(["#E69F00", "#56B4E9", "#009E73", "#CC79A7", "#0072B2", "#F0E442"])
styles = {
    m: {
        "globgm_port": dict(color="#D55E00", lw=1.3, zorder=9, ls="solid"),
        "globgm_v1.1": dict(color="black", lw=0.9, zorder=8, ls="solid"),
        "ml_globgm_v1.1": dict(color="black", lw=0.9, zorder=7, ls="dashed"),
    }.get(m) or dict(color=next(other_colors), lw=0.9, zorder=4, ls="solid")
    for m in models
}

mean_bias = {m: df[f"bias_{m}"].mean() for m in models}
sorted_models = sorted(models, key=mean_bias.get, reverse=True)

fig, (ax_cdf, ax_mean) = plt.subplots(1, 2, figsize=(7.25, 3))

for ypos, m in enumerate(sorted_models):
    sty = styles[m]
    ax_mean.hlines(ypos, 0, mean_bias[m], color=sty["color"], linewidth=0.6, linestyle=sty["ls"], alpha=0.6)
    ax_mean.plot(mean_bias[m], ypos, marker="o", markersize=8, color=sty["color"], zorder=sty["zorder"], linestyle="none")
    ax_mean.annotate(f"{mean_bias[m]:.2f} m", xy=(mean_bias[m], ypos), xytext=(5, 0), textcoords="offset points", va="center", ha="left", fontsize=7, color=sty["color"])
    ax_mean.annotate(labels.get(m, m), xy=(0, ypos), xytext=(2, 5), textcoords="offset points", va="bottom", ha="left", fontsize=7, color=sty["color"], zorder=sty["zorder"] + 1)
ax_mean.set_yticks([])
ax_mean.set_ylim(-0.6, len(models) - 0.2)
ax_mean.set_xlabel("Mean absolute bias (m)", fontsize=7)
ax_mean.set_xlim(0, 50)
ax_mean.tick_params(axis="x", labelsize=7, tickdir="in")
ax_mean.grid(True, axis="x", linestyle="--", linewidth=0.5, alpha=0.5)

for m in models:
    sty = styles[m]
    bias = np.sort(df[f"bias_{m}"].dropna().to_numpy())
    ax_cdf.plot(bias, np.arange(1, len(bias) + 1) / len(bias), linewidth=sty["lw"], color=sty["color"], label=labels.get(m, m), zorder=sty["zorder"], linestyle=sty["ls"])
ax_cdf.set_xlabel("Absolute bias (m)", fontsize=7)
ax_cdf.set_ylabel("CDF", fontsize=7)
ax_cdf.set_xlim(0, 100)
ax_cdf.set_ylim(0, 1)
ax_cdf.tick_params(axis="both", labelsize=7, tickdir="in")
ax_cdf.legend(frameon=False, fontsize=7, loc="lower right")
ax_cdf.grid(True, linestyle="--", linewidth=0.5, alpha=0.5)
ax_cdf.text(0.03, 0.97, region.capitalize(), transform=ax_cdf.transAxes, fontsize=9, ha="left", va="top")

plt.subplots_adjust(left=0.09, right=0.97, top=0.97, bottom=0.13, wspace=0.1)
plt.savefig(out_dir / f"ss_model_bias_cdf_{region}.svg", dpi=300)
plt.close(fig)

pd.DataFrame(
    {
        "model": [labels.get(m, m) for m in models],
        "n_valid": [df[f"bias_{m}"].notna().sum() for m in models],
        "mae_m": [mean_bias[m] for m in models],
        "rmse_m": [np.sqrt(((df[f"wtd_{m}"] - df.mean_obs_wtd) ** 2).mean()) for m in models],
    }
).sort_values("mae_m").to_csv(out_dir / f"ss_model_bias_summary_{region}.csv", index=False)
