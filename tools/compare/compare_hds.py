import os
from dataclasses import dataclass
from multiprocessing import Pool
from pathlib import Path

import dask
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import xarray as xr
from matplotlib.colors import LogNorm

OLD = "/gpfs/work4/0/prjs1222/globgm_output/historical_reference/monthly/gswp3-w5e5.zarr"
NEW = Path("/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/transient")
OUT = Path(__file__).parent
JOBS = [(var, layer) for var in ["hds", "wtd"] for layer in [1, 2]]
COARSEN = 10
BINS = 300


@dataclass
class Result:
    times: pd.DatetimeIndex
    series: dict
    only_old: int
    only_new: int
    bias: float
    mae: float
    rmse: float
    corr: float
    maps: dict
    vmin: float
    vmax: float
    dlim: float
    hist: np.ndarray
    edges: np.ndarray


def block_sum(a):
    ny, nx = a.shape
    return a.reshape(ny // COARSEN, COARSEN, nx // COARSEN, COARSEN).sum(axis=(1, 3), dtype=np.float64)


def ratio(num, den):
    return np.divide(num, den, out=np.full(num.shape, np.nan), where=den > 0)


def compare(var, layer):
    dask.config.set(scheduler="threads", num_workers=max(1, len(os.sched_getaffinity(0)) // len(JOBS)))
    files = sorted(NEW.glob(f"{var}.tr.*_l{layer}.nc"))
    times = pd.to_datetime([f.name.split(".")[2].split("_")[0] for f in files])

    old_all = xr.open_zarr(OLD)[var].sel(model="gswp3-w5e5", layer=layer)
    lat, lon = old_all.latitude.values, old_all.longitude.values
    with xr.open_dataset(files[0]) as ds:
        i0 = int(np.abs(ds.lat.values - lat[0]).argmin())
        rows = slice(i0, i0 + lat.size)
        assert np.allclose(ds.lat.values[rows], lat, atol=1e-4)
        assert np.allclose(ds.lon.values, lon, atol=1e-4)

    sum_old = np.zeros((lat.size, lon.size))
    sum_new = np.zeros((lat.size, lon.size))
    count = np.zeros((lat.size, lon.size), dtype=np.uint16)
    tot = dict.fromkeys(["n", "o", "nw", "oo", "nn", "on", "ad", "dd"], 0.0)
    series = {k: np.empty(len(files)) for k in ["old", "new", "diff", "rmse", "p95"]}

    for t, (time, f) in enumerate(zip(times, files)):
        with xr.open_dataset(f) as ds:
            new = ds.data[rows].values
        old = old_all.sel(time=time).values
        ok = np.isfinite(old) & np.isfinite(new)
        if t == 0:
            only_old = int((np.isfinite(old) & ~np.isfinite(new)).sum())
            only_new = int((np.isfinite(new) & ~np.isfinite(old)).sum())

        np.add(sum_old, old, out=sum_old, where=ok)
        np.add(sum_new, new, out=sum_new, where=ok)
        count += ok

        o, nw = old[ok].astype(np.float64), new[ok].astype(np.float64)
        d = nw - o
        ad = np.abs(d)
        n = o.size
        step = {"o": o.sum(), "nw": nw.sum(), "ad": ad.sum(), "dd": (d * d).sum()}
        tot["n"] += n
        tot["oo"] += (o * o).sum()
        tot["nn"] += (nw * nw).sum()
        tot["on"] += (o * nw).sum()
        for k, v in step.items():
            tot[k] += v

        series["old"][t] = step["o"] / n
        series["new"][t] = step["nw"] / n
        series["diff"][t] = (step["nw"] - step["o"]) / n
        series["rmse"][t] = np.sqrt(step["dd"] / n)
        series["p95"][t] = np.percentile(ad, 95)
        print(f"{var} l{layer} {time:%Y-%m}", flush=True)

    n = tot["n"]
    corr = (n * tot["on"] - tot["o"] * tot["nw"]) / np.sqrt(
        (n * tot["oo"] - tot["o"] ** 2) * (n * tot["nn"] - tot["nw"] ** 2)
    )

    old_tm = ratio(sum_old, count)
    new_tm = ratio(sum_new, count)
    vmin, vmax = np.nanpercentile(old_tm, [2, 98])
    dlim = float(np.nanpercentile(np.abs(new_tm - old_tm), 98))
    ok = count > 0
    lo = min(old_tm[ok].min(), new_tm[ok].min())
    hi = max(old_tm[ok].max(), new_tm[ok].max())
    hist, edges, _ = np.histogram2d(old_tm[ok], new_tm[ok], bins=BINS, range=[[lo, hi], [lo, hi]])
    del old_tm, new_tm

    coords = {
        "lat": lat.reshape(-1, COARSEN).mean(1),
        "lon": lon.reshape(-1, COARSEN).mean(1),
    }
    cnt = block_sum(count)
    maps = {
        "old": xr.DataArray(ratio(block_sum(sum_old), cnt), coords, ("lat", "lon")),
        "new": xr.DataArray(ratio(block_sum(sum_new), cnt), coords, ("lat", "lon")),
    }
    maps["diff"] = maps["new"] - maps["old"]

    return Result(
        times=times,
        series=series,
        only_old=only_old,
        only_new=only_new,
        bias=(tot["nw"] - tot["o"]) / n,
        mae=tot["ad"] / n,
        rmse=np.sqrt(tot["dd"] / n),
        corr=corr,
        maps=maps,
        vmin=vmin,
        vmax=vmax,
        dlim=dlim,
        hist=hist,
        edges=edges,
    )


def plot(var, results):
    fig_ts, ax_ts = plt.subplots(2, 2, figsize=(14, 7), sharex=True)
    fig_map, ax_map = plt.subplots(2, 4, figsize=(20, 9))

    for i, layer in enumerate([1, 2]):
        r = results[var, layer]
        print(
            f"{var} layer {layer}: cells only-old={r.only_old} only-new={r.only_new} "
            f"bias={r.bias:.3f} m  mae={r.mae:.3f} m  rmse={r.rmse:.3f} m  r={r.corr:.4f}"
        )

        ax = ax_ts[i, 0]
        ax.plot(r.times, r.series["old"], label="old")
        ax.plot(r.times, r.series["new"], label="new")
        ax.set_title(f"Layer {layer}: spatial mean {var} (common cells)")
        ax.set_ylabel("m")
        ax.legend()

        ax = ax_ts[i, 1]
        ax.plot(r.times, r.series["diff"], label="mean diff")
        ax.plot(r.times, r.series["rmse"], label="rmse")
        ax.plot(r.times, r.series["p95"], label="95th pct |diff|")
        ax.axhline(0, color="k", lw=0.5)
        ax.set_title(f"Layer {layer}: new - old")
        ax.set_ylabel("m")
        ax.legend()

        r.maps["old"].plot(ax=ax_map[i, 0], vmin=r.vmin, vmax=r.vmax, cmap="viridis")
        ax_map[i, 0].set_title(f"Layer {layer}: old time-mean {var}")
        r.maps["new"].plot(ax=ax_map[i, 1], vmin=r.vmin, vmax=r.vmax, cmap="viridis")
        ax_map[i, 1].set_title(f"Layer {layer}: new time-mean {var}")
        r.maps["diff"].plot(ax=ax_map[i, 2], vmin=-r.dlim, vmax=r.dlim, cmap="RdBu_r")
        ax_map[i, 2].set_title(f"Layer {layer}: new - old")

        ax = ax_map[i, 3]
        ax.pcolormesh(r.edges, r.edges, np.ma.masked_equal(r.hist.T, 0), norm=LogNorm())
        ax.plot(r.edges[[0, -1]], r.edges[[0, -1]], "r", lw=0.8)
        ax.set_xlabel("old (m)")
        ax.set_ylabel("new (m)")
        ax.set_title(f"Layer {layer}: time-mean per cell")

    fig_ts.tight_layout()
    fig_ts.savefig(OUT / f"compare_{var}_timeseries.png", dpi=150)
    fig_map.tight_layout()
    fig_map.savefig(OUT / f"compare_{var}_maps.png", dpi=150)
    plt.close("all")


if __name__ == "__main__":
    with Pool(len(JOBS)) as pool:
        results = dict(zip(JOBS, pool.starmap(compare, JOBS)))
    for var in ["hds", "wtd"]:
        plot(var, results)
