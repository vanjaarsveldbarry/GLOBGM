import calendar
import datetime
import json
import multiprocessing
import os
import sys
import zlib
from pathlib import Path

import h5py
import netCDF4
import numpy as np

from globgm_raster import CHUNK

f4 = np.float32
FORCED_KEYS = ("RECHARGE", "RIV_STAGE_L1", "RIV_RBOT_L1", "WEL_Q_L1", "WEL_Q_L2")

MINUTES_PER_DEGREE = 60
METRES_PER_MINUTE = 1852
MAX_WORKERS = 48
PROGRESS_EVERY = 50

CONFIG = None
STATIC_INPUTS = {}
OPEN = {}


def main(cfg, out_dir):
    load_config(cfg)
    time_values, time_units, dates, days = read_inputs()
    write_outputs(out_dir, time_values, time_units, dates, days)


def load_config(cfg):
    global CONFIG
    CONFIG = json.loads(cfg)["fields"]
    grid = CONFIG["grid"]
    cellsize = grid["cellsize"]
    r0, r1, c0, c1 = CONFIG["window"]
    CONFIG["rows"], CONFIG["cols"] = slice(r0 - 1, r1), slice(c0 - 1, c1)
    CONFIG["window_rows"], CONFIG["window_cols"] = r1 - r0 + 1, c1 - c0 + 1
    CONFIG["ymax"] = grid["ymin"] + grid["nrow"] * cellsize - (r0 - 1) * cellsize
    CONFIG["xmin"] = grid["xmin"] + (c0 - 1) * cellsize
    CONFIG["bands"] = list(range(0, CONFIG["window_rows"], CHUNK))
    year, month = map(int, CONFIG["start"].split("-"))
    CONFIG["periods"] = [(year + (month - 1 + i) // 12, (month - 1 + i) % 12 + 1)
                         for i in range(CONFIG["nper"])]


def read_inputs():
    forcing = CONFIG["forcing"]
    time_var = open_variable(forcing["discharge"]["file"], "time")
    time_values, time_units = time_var[:].astype("f8"), time_var.units
    dates = [(d.year, d.month) for d in netCDF4.num2date(time_values, time_units)]
    for key in ("recharge", "abstraction"):
        other = open_variable(forcing[key]["file"], "time")
        if [(d.year, d.month) for d in netCDF4.num2date(other[:], other.units)] != dates:
            raise ValueError(f"{forcing[key]['file']}: months differ from {forcing['discharge']['file']}")
    days = np.array([calendar.monthrange(*d)[1] for d in dates], "f8")
    periods = CONFIG["periods"]
    if "transient" in CONFIG["phases"] and not set(periods) <= set(dates):
        raise ValueError(f"[time] months {periods[0]}..{periods[-1]} are not all in the forcing "
                         f"({dates[0]}..{dates[-1]})")

    for name, spec in CONFIG["inputs"].items():
        v = open_variable(spec["file"], spec["variable"])
        window = v[(0,) * (v.ndim - 2) + (CONFIG["rows"], CONFIG["cols"])]
        STATIC_INPUTS[name] = as_f4(window, v._FillValue)
        print(f"loaded {name}", flush=True)
    for ds in OPEN.values():
        ds.close()
    OPEN.clear()
    return time_values, time_units, dates, days


def write_outputs(out_dir, time_values, time_units, dates, days):
    cellsize, ymax, xmin = CONFIG["grid"]["cellsize"], CONFIG["ymax"], CONFIG["xmin"]
    nrow, ncol, bands = CONFIG["window_rows"], CONFIG["window_cols"], CONFIG["bands"]
    out = Path(out_dir)

    phases = [{"name": "steady-state", "keys": list(CONFIG["files"]),
               "band_fn": band_steady_state, "work": [(row0, days) for row0 in bands],
               "time_axis": None}]
    if "transient" in CONFIG["phases"]:
        forcing_months = [dates.index(m) for m in CONFIG["periods"]]
        phases.append({"name": "transient", "keys": FORCED_KEYS, "band_fn": band_transient,
                       "work": [(period, month, row0, days[month])
                                for period, month in enumerate(forcing_months) for row0 in bands],
                       "time_axis": (time_values[forcing_months], time_units)})

    for phase in phases:
        phase_dir = out / phase["name"]
        phase_dir.mkdir(parents=True, exist_ok=True)
        if phase["name"] == "transient":
            for key in CONFIG["files"].keys() - FORCED_KEYS:
                link = phase_dir / f"{CONFIG['files'][key]}.nc"
                link.unlink(missing_ok=True)
                os.link(out / "steady-state" / link.name, link)

        file_names = [CONFIG["files"][key] for key in phase["keys"]]
        time_axis = phase["time_axis"]
        for file_name in file_names:
            with netCDF4.Dataset(phase_dir / f"{file_name}.nc", "w", format="NETCDF4") as ds:
                ds.createDimension("lat", nrow)
                ds.createDimension("lon", ncol)
                lat = ds.createVariable("lat", "f8", ("lat",))
                lon = ds.createVariable("lon", "f8", ("lon",))
                lat.units, lon.units = "degrees_north", "degrees_east"
                lat[:] = ymax - (np.arange(nrow) + 0.5) * cellsize
                lon[:] = xmin + (np.arange(ncol) + 0.5) * cellsize
                dims, chunk_shape = ("lat", "lon"), (CHUNK, CHUNK)
                if time_axis is not None:
                    ds.createDimension("time", len(time_axis[0]))
                    time = ds.createVariable("time", "f8", ("time",))
                    time.units, time.calendar = time_axis[1], "standard"
                    time[:] = time_axis[0]
                    dims, chunk_shape = ("time",) + dims, (1,) + chunk_shape
                ds.createVariable("data", "<f4", dims, zlib=True, complevel=1, shuffle=True,
                                  chunksizes=chunk_shape, fill_value=f4(CONFIG["nodata"]))
                for attr, value in (("xmin", xmin), ("ymin", ymax - nrow * cellsize),
                                    ("xmax", xmin + ncol * cellsize), ("ymax", ymax),
                                    ("dx", cellsize), ("dy", cellsize)):
                    ds.setncattr(attr, np.float64(value))
                ds.setncattr("nrow", np.int32(nrow))
                ds.setncattr("ncol", np.int32(ncol))
                ds.Conventions = "CF-1.8"
                ds.source = "globgm_raster.write_nc"

        files = {name: h5py.File(phase_dir / f"{name}.nc", "r+") for name in file_names}
        datasets = {name: f["data"] for name, f in files.items()}
        work = phase["work"]
        n_workers = min(MAX_WORKERS, len(os.sched_getaffinity(0)), len(work))
        batch_size = 2 * n_workers
        with multiprocessing.get_context("fork").Pool(n_workers) as pool:
            done = 0
            for batch_start in range(0, len(work), batch_size):
                batch = work[batch_start:batch_start + batch_size]
                for result in pool.imap_unordered(phase["band_fn"], batch):
                    for key, field_chunks in result:
                        dataset = datasets[CONFIG["files"][key]]
                        for offset, data in field_chunks:
                            dataset.id.write_direct_chunk(offset, data, filter_mask=0)
                    done += 1
                    if done % PROGRESS_EVERY == 0 or done == len(work):
                        print(f"{datetime.datetime.now():%H:%M:%S} {phase['name']}: "
                              f"{done} out of {len(work)} units", flush=True)
        for f in files.values():
            f.close()


def band_steady_state(args):
    row0, days = args
    row1 = min(row0 + CHUNK, CONFIG["window_rows"])
    derived, fields = static(row0, row1)
    discharge = np.zeros((row1 - row0, CONFIG["window_cols"]), "f8")
    recharge = np.zeros_like(discharge)
    for month in range(len(days)):
        discharge += cover(read_forcing("discharge", month, row0, row1), 0) * days[month]
        recharge += cover(read_forcing("recharge", month, row0, row1), 0)
    discharge, recharge = f4(discharge / days.sum()), f4(recharge / days.sum())
    fields |= forced(derived, discharge, recharge, np.zeros_like(discharge))
    return [(key, compressed_chunks(field, None, row0)) for key, field in fields.items()]


def band_transient(args):
    period, month, row0, month_days = args
    row1 = min(row0 + CHUNK, CONFIG["window_rows"])
    derived, _ = static(row0, row1)
    fields = forced(derived, read_forcing("discharge", month, row0, row1),
                    read_forcing("recharge", month, row0, row1) / f4(month_days),
                    read_forcing("abstraction", month, row0, row1) / f4(month_days))
    return [(key, compressed_chunks(field, period, row0)) for key, field in fields.items()]


def static(row0, row1):
    calib, par = CONFIG["calibration"], CONFIG["parameters"]
    raw = {name: values[row0:row1] for name, values in STATIC_INPUTS.items()}
    land = (raw["ldd"] > 0) & (raw["ldd"] < 10)
    area = cover(raw["cell_area"], 0)
    area_factor = area / f4(CONFIG["grid"]["cellsize"] ** 2)
    dem = cover(raw["dem"], 0)
    ksat = np.maximum(f4(par["min_ksat"]), cover(raw["ksat"], 0))
    specific_yield = np.maximum(f4(par["min_specific_yield"]),
                                np.minimum(f4(par["max_specific_yield"]), cover(raw["specific_yield"], 0)))
    recession = np.maximum(f4(par["min_recession"]), np.minimum(f4(par["max_recession"]), cover(raw["recession"], 0)))
    aquifer_thickness = np.minimum(f4(par["max_aquifer_thickness"]),
                                   np.maximum(f4(par["min_aquifer_thickness"]), cover(raw["thickness"], 0)))
    confining_thickness = cover(raw["confining"], 0)
    confined = confining_thickness > 0
    kh_factor = np.ones_like(area)
    for name, calib_key in (("unconsolidated", "khuncon"), ("consolidated", "khcon"), ("carbonate", "khcar")):
        kh_factor *= np.where(raw[name] > 0, f4(calib[calib_key]), f4(1))

    thick_up = np.maximum(f4(par["min_upper_thickness"]),
                          dem - (dem - confining_thickness))
    thick_lo = np.maximum(f4(par["min_lower_thickness"]),
                          np.maximum(aquifer_thickness, confining_thickness + f4(par["min_aquifer_below_confining"]))
                          - thick_up)
    bot_up = dem - thick_up
    bot_lo = bot_up - thick_lo

    def clamp_t(k, thick):
        k = np.maximum(f4(par["min_transmissivity"]), k * thick) / thick
        return np.minimum(kh_factor * f4(par["max_transmissivity"]), k * thick) / thick
    k_up = clamp_t(kh_factor * np.where(confined, f4(par["k_confining"]), ksat), thick_up)
    k_lo = clamp_t(kh_factor * ksat, thick_lo)

    kv = np.where(confined, f4(par["k_confining"] * calib["kvconf"]), ksat)
    kv = np.minimum(thick_up / f4(par["min_resistance"]), np.maximum(thick_up / f4(par["max_resistance"]), kv))
    with np.errstate(over="ignore"):
        k33_lo = np.where(confined, ksat, f4(1e99)) * area_factor

    def sto(x):
        clamped = np.minimum(f4(par["max_storage"]), np.maximum(f4(par["min_storage"]), x))
        return np.maximum(f4(1e-20), cover(clamped * area_factor, 0))

    lake = cover(raw["water_body_ids"], 0) > 0
    lake_frac = np.minimum(f4(1), np.maximum(f4(0), cover(raw["water_fraction"], 0)))
    width = np.maximum(f4(par["min_river_width"]), cover(raw["bankfull_width"], 0))
    cell_height = f4(CONFIG["grid"]["cellsize"] * MINUTES_PER_DEGREE * METRES_PER_MINUTE)
    with np.errstate(divide="ignore", invalid="ignore"):
        length = np.sqrt((area / cell_height) ** 2 + cell_height ** 2)
        river_frac = cover(width * length / area, 0)
        water_frac = lake_frac + river_frac
        lake_share = np.minimum(f4(1), np.where(water_frac > 0, lake_frac / water_frac, f4(0)))
    river_share = np.maximum(f4(0), f4(1) - lake_share)
    lake_share = np.where(water_frac > 0, lake_share, f4(0))
    river_share = np.where(water_frac > 0, river_share, f4(0))
    riverbed = cover(raw["dem_riverbed"], 0)
    rbot0 = mm(lake_share * np.where(lake, dem, f4(0)) + river_share * riverbed)

    bed_resistance = np.maximum(f4(par["min_bed_resistance"]),
                                f4(par["riverbed_thickness"]) / np.minimum(f4(par["max_riverbed_k"]), ksat))
    lake_cond = cover(lake_frac * area / bed_resistance, 0)
    river_cond = cover(np.maximum(np.maximum(f4(par["min_conductance_width"]), width) * length / bed_resistance,
                                  river_frac * area / bed_resistance), 0)
    c_riv = lake_cond + river_cond
    c_riv = np.where(land, cover(c_riv, 0), f4(0)) * f4(1 / calib["riverres"])

    c_drn = recession * specific_yield * area * np.where(lake, lake_frac, f4(1))
    c_drn = np.where(land, cover(c_drn, 0), f4(0))

    derived = {
        "land": land, "area": area, "area_factor": area_factor, "dem": dem, "ksat": ksat,
        "aquifer_thickness": aquifer_thickness, "T_up": k_up * thick_up, "T_lo": k_lo * thick_lo,
        "width": width, "depth": raw["bankfull_depth"], "gradient": raw["gradient"], "floodplain": raw["dem_floodplain"],
        "riverbed": riverbed, "lake_share": lake_share, "river_share": river_share, "rbot0": rbot0}
    return derived, {
        "TOP": dem, "STRT_L1": dem, "STRT_L2": dem, "BOT_L1": bot_up, "BOT_L2": bot_lo,
        "K_L1": k_up, "K_L2": k_lo, "K_33_L1": f4(0.5) * kv * area_factor, "K_33_L2": k33_lo,
        "PRIM_STO_L1": sto(specific_yield),
        "PRIM_STO_L2": sto(np.where(confined, f4(par["confined_storage"]), specific_yield)),
        "RIV_COND_L1": c_riv, "DRN_COND_L1:2": c_drn,
        "DRN_ELEV_L1": np.maximum(dem, bot_up), "DRN_ELEV_L2": np.maximum(dem, bot_lo)}


def forced(derived, discharge, recharge, abstraction):
    par = CONFIG["parameters"]
    dem, width, area = derived["dem"], derived["width"], derived["area"]
    recharge = np.maximum(f4(0), cover(recharge, 0))
    rch = cover(recharge * derived["area_factor"], 0)
    rch[np.abs(rch) < f4(1e-20)] = 0

    discharge = np.maximum(f4(0), cover(discharge, 0))
    gradient = np.where(derived["land"],
                        np.maximum(f4(par["min_gradient"]), cover(derived["gradient"], par["min_gradient"])), np.nan)
    floodplain, depth = cover(derived["floodplain"], 0), cover(derived["depth"], 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        water_depth = (width ** f4(-0.6) * discharge ** f4(0.6) * gradient ** f4(-0.3)
                       * f4(par["manning_n"]) ** f4(0.6))
        river_level = derived["riverbed"] + water_depth
        overbank = np.maximum(f4(0), river_level - floodplain) * depth * width / area
    river_level = np.where(river_level > floodplain, floodplain + overbank, river_level)
    lake_share, river_share = derived["lake_share"], derived["river_share"]
    rbot = mm(derived["rbot0"])
    stage = np.maximum(mm(dem * lake_share + cover(river_level, dem) * river_share), rbot)
    rbot = (lake_share * rbot
            + river_share * np.where(width >= par["min_infiltrating_width"], rbot, stage))
    rbot = mm(cover(rbot, dem))
    stage = np.maximum(mm(cover(stage, dem)), rbot)
    rbot, stage = np.minimum(rbot, dem), np.minimum(stage, dem)

    abstraction = np.maximum(f4(0), cover(abstraction, 0))
    productive = derived["ksat"] * derived["aquifer_thickness"] > par["productive_transmissivity"]
    abst_lo = np.where(productive, abstraction, f4(0))
    rest = np.maximum(f4(0), abstraction - abst_lo)
    abst_up = np.minimum(recharge, rest)
    rest = np.maximum(f4(0), rest - abst_up)
    total_t = derived["T_lo"] + derived["T_up"]
    with np.errstate(divide="ignore", invalid="ignore"):
        lower_share = cover(np.where(total_t > 0, derived["T_lo"] / total_t, f4(0)), 0)
        abst_lo = abst_lo + rest * lower_share
    abst_up = np.maximum(f4(0), abstraction - abst_lo)

    return {"RECHARGE": rch, "RIV_STAGE_L1": stage, "RIV_RBOT_L1": rbot,
            "WEL_Q_L1": -abst_up * area, "WEL_Q_L2": -abst_lo * area}


def read_forcing(name, month, row0, row1):
    first_row = CONFIG["rows"].start
    spec = CONFIG["forcing"][name]
    v = open_variable(spec["file"], spec["variable"])
    return as_f4(v[month, first_row + row0:first_row + row1, CONFIG["cols"]], v._FillValue)


def compressed_chunks(field, period, row0):
    nodata = f4(CONFIG["nodata"])
    field = np.where(np.isnan(field), nodata, field).astype("<f4")
    out = []
    for col0 in range(0, field.shape[1], CHUNK):
        block = np.full((CHUNK, CHUNK), nodata, "<f4")
        part = field[:, col0:col0 + CHUNK]
        block[:part.shape[0], :part.shape[1]] = part
        offset = (row0, col0) if period is None else (period, row0, col0)
        out.append((offset, zlib.compress(block.view("u1").reshape(-1, 4).T.tobytes(), 1)))
    return out


def open_variable(path, name):
    if path not in OPEN:
        OPEN[path] = netCDF4.Dataset(path)
    v = OPEN[path][name]
    v.set_auto_maskandscale(False)
    return v


def as_f4(a, fill):
    a = a.astype(f4)
    a[(a == fill) | ~np.isfinite(a)] = np.nan
    return a


def cover(a, v):
    return np.where(np.isfinite(a), a, v).astype(f4)


def mm(a):
    return np.floor(a * f4(1000)) / f4(1000)


if __name__ == "__main__":
    main(*sys.argv[1:3])
