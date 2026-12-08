import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

region = sys.argv[1] if len(sys.argv) > 1 else "global"
in_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/transient")
out_dir = in_dir / "plots"
out_dir.mkdir(parents=True, exist_ok=True)

labels = {
    "globgm_port": "GLOBGM port",
    "ml_globgm_v1.1": "ML-GLOBGM v1.1",
    "globgm_v1.1": "GLOBGM v1.1",
    "globgm_v1.0": "GLOBGM v1.0",
    "deGraaf_2017": "De Graaf et al. (2017)",
}
styles = {
    "globgm_port": dict(color="#D55E00", lw=1.3, zorder=9, ls="solid"),
    "globgm_v1.1": dict(color="black", lw=0.9, zorder=7, ls="solid"),
    "ml_globgm_v1.1": dict(color="black", lw=0.9, zorder=7, ls="dashed"),
    "globgm_v1.0": dict(color="#E69F00", lw=0.9, zorder=5, ls="solid"),
    "deGraaf_2017": dict(color="#CC79A7", lw=0.9, zorder=5, ls="solid"),
}

df = pd.read_parquet(in_dir / f"combined_validation_kge_{region}.parquet").dropna(subset=["KGE_NP_skill"])
common = df.groupby(["resolution", "gerbil_id"]).model.transform("nunique") == df.groupby("resolution").model.transform("nunique")
print(pd.DataFrame({"all": df.groupby("resolution").gerbil_id.nunique(), "common": df[common].groupby("resolution").gerbil_id.nunique()}))
df = df[common]

(
    df.groupby(["model", "resolution"])
    .agg(
        median_KGE_NP_skill=("KGE_NP_skill", "median"),
        n_valid=("gerbil_id", "nunique"),
        prop_skill_gt0=("KGE_NP_skill", lambda s: (s > 0).mean()),
    )
    .reset_index()
    .sort_values(["resolution", "model"])
    .to_csv(out_dir / f"median_kge_np_skill_{region}.csv", index=False)
)

fig, axes = plt.subplots(1, 2, figsize=(7.25, 3), sharey=True)
for i, (ax, res) in enumerate(zip(axes, ["monthly", "annual"])):
    df_res = df[df.resolution == res]
    for model in [m for m in labels if m in df_res.model.unique()]:
        sty = styles[model]
        vals = np.sort(df_res.loc[df_res.model == model, "KGE_NP_skill"].to_numpy())
        ax.plot(vals, np.arange(1, len(vals) + 1) / len(vals), linewidth=sty["lw"], color=sty["color"], label=labels[model], zorder=sty["zorder"], linestyle=sty["ls"])
    ax.set_xticks([-1, -0.5, 0, 0.5, 1])
    ax.set_xlabel(r"KGE-NP$_{skill}$", fontsize=7)
    ax.set_ylabel("CDF" if i == 0 else "", fontsize=7)
    ax.tick_params(axis="both", labelsize=7, tickdir="in")
    ax.axvline(0, color="grey", linestyle="--", linewidth=1)
    ax.set_xlim(-1, 1)
    ax.set_ylim(0, 1)
    ax.text(0.97, 0.03, f"{res.capitalize()} ({region.capitalize()}, n={df_res.gerbil_id.nunique()})", transform=ax.transAxes, fontsize=8, ha="right", va="bottom")
    if i == 0:
        ax.legend(frameon=False, fontsize=7, loc="upper left")
plt.subplots_adjust(left=0.09, right=0.97, top=0.97, bottom=0.13, wspace=0.1)
plt.savefig(out_dir / f"tr_model_comparison_cdfs_skill_{region}.svg", dpi=300)
plt.close(fig)
