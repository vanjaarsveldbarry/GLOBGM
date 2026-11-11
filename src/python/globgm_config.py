import json
import math
import re
import sys
import tomllib
from pathlib import Path
from string import Template

TEMPLATES = Path(__file__).resolve().parent.parent / "config_templates"

RUN = {"steady-state": "ss", "spin-up": "spu", "transient": "tr"}

PERIODIC_FIELDS = ("RECHARGE", "RIV_", "DRN_", "WEL_")


def fill(template, **values):
    lines = []
    for line in (TEMPLATES / template).read_text().splitlines(keepends=True):
        placeholder = re.fullmatch(r"\$\{(\w+)\}", line.strip())
        if placeholder and values[placeholder[1]] == "":
            continue
        lines.append(Template(line).substitute(values))
    return "".join(lines)


def grid_line(grid):
    mantissa, exponent = f"{grid['cellsize']:.12E}".split("E")
    cellsize = f"{mantissa}E{int(exponent):+04d}"
    return f"{grid['ncol']} {grid['nrow']} {grid['nlay']} {grid['xmin']:g} {grid['ymin']:g} {cellsize}"


def month_range(time):
    year, month = int(time["start"][:4]), int(time["start"][5:])
    first = f"{year:04d}{month:02d}"
    n = month - 1 + time["months"] - 1
    last = f"{year + n // 12:04d}{n % 12 + 1:02d}"
    return first, last


def window_cells(grid, window):
    size = grid["cellsize"]
    ymax = grid["ymin"] + grid["nrow"] * size

    def cells(distance):
        return round(distance / size, 6)

    return [math.floor(cells(ymax - window["north"])) + 1,
            math.ceil(cells(ymax - window["south"])),
            math.floor(cells(window["west"] - grid["xmin"])) + 1,
            math.ceil(cells(window["east"] - grid["xmin"]))]


def mf6ggm_inp(cfg, here, phase):
    part = cfg["partition"]

    solutions = []
    for s in part["solutions"]:
        active = int(s.get("active", True))
        if "partition_file" in s:
            solutions.append(f"{active} -1\n{(here / s['partition_file']).resolve()}")
        else:
            solutions.append(f"{active} {s['submodels']} {s['mpi_ranks']} {int(part['write_model_ids'])}")

    nsolutions = len(part["solutions"])
    if part["last_takes_remaining"]:
        nsolutions = -nsolutions

    return fill("mf6ggm.inp",
                grid=grid_line(cfg["grid"]),
                phase=phase,
                run=RUN[phase],
                nsolutions=nsolutions,
                single_model_solutions=part["single_model_solutions"],
                solutions="\n".join(solutions),
                metis_imbalance=part["metis_imbalance"])


def mf6_mod_inp(cfg, phase):
    time, solver, model, packages = cfg["time"], cfg["solver"], cfg["model"], cfg["model"]["packages"]
    run = RUN[phase]
    first_month, _ = month_range(time)
    fields_dir = "fields/steady-state" if run == "ss" else "fields/transient"

    nper = 1 if run == "ss" else time["months"]
    periods = "_P1" if nper == 1 else f"_P1:{nper}"
    fields = []
    for key, name in cfg["fields"]["files"].items():
        if key.startswith(PERIODIC_FIELDS):
            key += periods
        fields.append(f"{key} {fields_dir}/{name}.nc")

    nmonth_spinup = ss_strt_dir = spu_strt_dir = ""
    if run != "ss":
        nmonth_spinup = f"NMONTH_SPINUP {time['spinup_months']}"
        ss_strt_dir = "SS_STRT_DIR ../../../steady-state/models/run_output_bin/"
    if run == "tr" and "spin-up" in cfg["run"]["phases"]:
        spu_strt_dir = "SPU_STRT_DIR ../../../spin-up/models/run_output_bin/"

    return fill("mf6_mod.inp",
                nper=nper,
                startdate=f"{first_month}{time['start_day']:02d}",
                time_units=time["time_units"],
                nmonth_spinup=nmonth_spinup,
                ss_strt_dir=ss_strt_dir,
                spu_strt_dir=spu_strt_dir,
                fields="\n".join(fields),
                outer_maximum=solver["outer_maximum"],
                inner_maximum=solver["inner_maximum"],
                complexity=solver["complexity"],
                print_option=solver["print_option"],
                newton=int(solver["newton"]),
                exchange_newton=int(solver["exchange_newton"]),
                icelltype=model["icelltype"],
                nstp_fac=model["nstp_fac"],
                drain_systems=model["drain_systems"],
                river_systems=model["river_systems"],
                act_sto=int(packages["sto"]),
                act_riv=int(packages["riv"]),
                act_wel=int(packages["wel"]),
                act_chd2=int(packages["chd2"]))


def mf6ggmpost_inp(cfg, phase, beg, end):
    run = RUN[phase]
    first_month, _ = month_range(cfg["time"])
    fields_dir = "fields/steady-state" if run == "ss" else "fields/transient"
    layer_min, layer_max = cfg["post"]["layers"]
    hds = int("hds" in cfg["post"]["outputs"])
    wtd = int("wtd" in cfg["post"]["outputs"])
    nsol = len(cfg["partition"]["solutions"])

    return fill("mf6ggmpost.inp",
                grid=grid_line(cfg["grid"]),
                beg=first_month,
                top=f"{fields_dir}/{cfg['fields']['files']['TOP']}.nc",
                nodata=cfg["globals"]["nodata"],
                nsol=nsol,
                solutions="\n".join(
                    f"{phase}/ s {isol} .{run}.hds {hds} {wtd} {layer_min} {layer_max} "
                    f"{beg} {end} nc ./ {run}"
                    for isol in range(1, nsol + 1)))


def params_json(cfg, here, post_inps):
    phases = cfg["run"]["phases"]
    inputs_dir = (here / cfg["inputs"]["dir"]).resolve()

    field_phases = ["steady-state"]
    if len(phases) > 1:
        field_phases.append("transient")

    mf6ggm_write = cfg["partition"]["mf6ggm_write"]
    if mf6ggm_write == "all":
        mf6ggm_args = ""
    elif mf6ggm_write == "solutions":
        mf6ggm_args = "0"
    else:
        mf6ggm_args = f"{mf6ggm_write[0]} {mf6ggm_write[1]}"

    return json.dumps({
        "binaries": str((here / cfg["run"]["binaries"]).resolve()),
        "phases": phases,
        "post_phases": cfg["post"]["phases"],
        "post_inps": post_inps,
        "sim": {phase: RUN[phase] for phase in phases},
        "subbasins": {"area": cfg["subbasins"]["area"]},
        "map_glob": {
            "layer_threshold": cfg["datamap"]["layer_threshold"],
            "max_neighbours": cfg["datamap"]["max_neighbours"],
        },
        "mf6ggm_args": mf6ggm_args,
        "mf6": {"mode": cfg["run"]["mf6_mode"], "mpirun_args": cfg["run"]["mpirun_args"]},
        "fields": {
            "window": window_cells(cfg["grid"], cfg["window"]),
            "grid": cfg["grid"],
            "phases": field_phases,
            "start": cfg["time"]["start"],
            "nper": cfg["time"]["months"],
            "files": cfg["fields"]["files"],
            "calibration": cfg["fields"]["calibration"],
            "nodata": cfg["globals"]["nodata"],
            "inputs": {key: str(inputs_dir / name) for key, name in cfg["inputs"].items() if key != "dir"},
        },
    }, indent=2) + "\n"


def main(config_file, out):
    cfg = tomllib.loads(config_file.read_text())
    here = config_file.parent

    files = {}
    for phase in cfg["run"]["phases"]:
        files[f"mf6ggm_{RUN[phase]}.inp"] = mf6ggm_inp(cfg, here, phase)
        files[f"mf6_mod_{RUN[phase]}.inp"] = mf6_mod_inp(cfg, phase)
    year, month = int(cfg["time"]["start"][:4]), int(cfg["time"]["start"][5:])
    post_inps = {}
    for phase in cfg["post"]["phases"]:
        run = RUN[phase]
        nmonths = 1 if run == "ss" else cfg["time"]["months"]
        post_inps[phase] = []
        for i, i0 in enumerate(range(0, nmonths, 12), 1):
            n = month - 1 + i0
            beg, end = month_range({"start": f"{year + n // 12:04d}-{n % 12 + 1:02d}",
                                    "months": min(12, nmonths - i0)})
            name = f"mf6ggmpost_{run}.inp" if run == "ss" else f"mf6ggmpost_{run}.{i:03d}.inp"
            files[name] = mf6ggmpost_inp(cfg, phase, beg, end)
            post_inps[phase].append(name)
    files["params.json"] = params_json(cfg, here, post_inps)

    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = out / name
        if not path.exists() or path.read_text() != text:
            path.write_text(text)


if __name__ == "__main__":
    config_file = Path(sys.argv[1]).resolve()
    output_root = Path(sys.argv[2]).resolve()
    main(config_file, output_root / "config")
