import sys
from pathlib import Path
import cartopy.crs as ccrs
import cmcrameri.cm as cmc
import matplotlib
matplotlib.use("Agg")
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
import xarray as xr

run_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/run_globgm/write_mf6_outputs/steady-state")
out_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("/gpfs/work4/0/prjs1222/globgm_port/output/validate_runs/steady_state/plots")
reference = Path("/gpfs/work4/0/prjs1222/chapter2/output/11_additional_validation/model_comparison/ss_model_comparison.zarr")
regions = {
    "global": dict(bounds=(-90.0, 90.0, -180.0, 180.0), coarsen=4, central_longitude=18, figsize=(13.46, 9.3)),
    "australia": dict(bounds=(-44.0, -10.0, 112.0, 154.0), coarsen=4, central_longitude=133, figsize=(6, 9.6)),
}
region = sys.argv[1] if len(sys.argv) > 1 else "global"
config = regions[region]
lat_min, lat_max, lon_min, lon_max = config["bounds"]

out_dir.mkdir(parents=True, exist_ok=True)

native_5arcmin = ["reinecke_etal_2020", "deGraaf_2017"]
labels = {
    "globgm_port": "GLOBGM port",
    "globgm_v1.1": "GLOBGM v1.1",
    "ml_globgm_v1.1": "ML-GLOBGM v1.1",
    "globgm_v1.0": "GLOBGM v1.0",
    "fan_etal_2017": "Fan et al. (2017)",
    "reinecke_etal_2020": "Reinecke et al. (2020)",
    "deGraaf_2017": "De Graaf et al. (2017)",
}

ref = xr.open_zarr(reference)["wtd"].sel(latitude=slice(lat_max, lat_min), longitude=slice(lon_min, lon_max)).astype(np.float32).load()
layers = [
    xr.open_dataset(run_dir / f"wtd.ss_l{layer}.nc", chunks={"lat": 2048, "lon": 4096})["data"]
    .rename({"lat": "latitude", "lon": "longitude"})
    .sel(latitude=slice(lat_max, lat_min), longitude=slice(lon_min, lon_max))
    .load()
    for layer in (1, 2)
]
port = xr.where(layers[0].isnull(), layers[1], layers[0])
i0 = int(np.abs(port.latitude.values - ref.latitude.values[0]).argmin())
j0 = int(np.abs(port.longitude.values - ref.longitude.values[0]).argmin())
port = port.isel(latitude=slice(i0, i0 + ref.sizes["latitude"]), longitude=slice(j0, j0 + ref.sizes["longitude"])).assign_coords(latitude=ref.latitude, longitude=ref.longitude)
wtd = xr.concat([port.expand_dims(model=["globgm_port"]), ref], dim="model")
del ref, layers, port
c = config["coarsen"]
fine = wtd.drop_sel(model=native_5arcmin).coarsen(latitude=c, longitude=c, boundary="trim").mean()
coarse = (
    wtd.sel(model=native_5arcmin)
    .isel(latitude=slice(c // 2, fine.sizes["latitude"] * c, c), longitude=slice(c // 2, fine.sizes["longitude"] * c, c))
    .assign_coords(latitude=fine.latitude, longitude=fine.longitude)
)
wtd = xr.concat([fine, coarse], dim="model")
del fine, coarse

ref_values = np.clip(wtd.sel(model="globgm_v1.1").values.ravel(), 0, 600)
levels = np.quantile(ref_values[~np.isnan(ref_values)], np.linspace(0, 1, 22))
levels[0], levels[-1] = 0, 600
levels = np.unique(np.round(levels).astype(int))
cmap = cmc.lapaz
norm = mcolors.BoundaryNorm(boundaries=levels, ncolors=cmap.N)

models = [m for m in labels if m in wtd.model.values]
projection = ccrs.EqualEarth(central_longitude=config["central_longitude"])
fig, axes = plt.subplots(4, 2, figsize=config["figsize"], subplot_kw={"projection": projection})
fig.subplots_adjust(hspace=0.1, wspace=0.02)
for ax in axes.flat:
    ax.set_axis_off()
for ax in axes.flat[:len(models)]:
    ax.set_global() if region == "global" else ax.set_extent([lon_min, lon_max, lat_min, lat_max], crs=ccrs.PlateCarree())

x0, x1, y0, y1 = axes.flat[0].get_extent(crs=projection)
ny, nx = wtd.shape[1:]
gx, gy = np.meshgrid(np.linspace(x0, x1, nx), np.linspace(y1, y0, ny))
lonlat = ccrs.PlateCarree().transform_points(projection, gx.ravel(), gy.ravel())
del gx, gy
lat_values, lon_values = wtd.latitude.values, wtd.longitude.values
rows = np.rint((lonlat[:, 1] - lat_values[0]) / (lat_values[1] - lat_values[0]))
cols = np.rint((lonlat[:, 0] - lon_values[0]) / (lon_values[1] - lon_values[0]))
del lonlat
inside = np.isfinite(rows) & np.isfinite(cols) & (rows >= 0) & (rows < ny) & (cols >= 0) & (cols < nx)
rows, cols = rows[inside].astype(np.int64), cols[inside].astype(np.int64)

for ax, model in zip(axes.flat, models):
    ax.set_axis_on()
    image = np.full(ny * nx, np.nan, dtype=np.float32)
    image[inside] = wtd.sel(model=model).values[rows, cols]
    mesh = ax.imshow(image.reshape(ny, nx), extent=(x0, x1, y0, y1), origin="upper", transform=projection, interpolation="nearest", cmap=cmap, norm=norm)
    ax.spines["geo"].set_visible(False)
    ax.set_title(labels[model], fontsize=9, pad=3, fontweight="bold" if model == "globgm_port" else "normal")

box = axes.flat[-1].get_position()
cax = fig.add_axes([box.x0 + 0.1 * box.width, box.y0 + 0.45 * box.height, 0.8 * box.width, 0.06 * box.height])
cbar = fig.colorbar(mesh, cax=cax, orientation="horizontal", ticks=levels[::2])
cbar.set_label("Water table depth (m)", fontsize=8)
cbar.ax.tick_params(labelsize=7)
fig.savefig(out_dir / f"ss_model_maps_wtd_{region}.png", dpi=300, bbox_inches="tight")
plt.close(fig)
