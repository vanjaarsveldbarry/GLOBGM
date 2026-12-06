import json
import sys

import netCDF4
import numpy as np

from globgm_raster import Header, write_nc

NODATA = float(np.finfo("<f4").max)


def open_var(path, name):
    d = netCDF4.Dataset(path)
    v = d[name]
    v.set_auto_maskandscale(False)
    flip = bool(d["lat"][0] < d["lat"][-1])       # want row 0 = north
    return v, flip, np.float32(v.getncattr("_FillValue"))


def main(dem, confining, out_nc):
    dem, dem_flip, dem_fill = open_var(dem["file"], dem["variable"])
    conf, conf_flip, conf_fill = open_var(confining["file"], confining["variable"])
    nrow, ncol = conf.shape
    if dem.shape != conf.shape:
        raise ValueError(f"grid mismatch: dem {dem.shape} vs confining {conf.shape}")
    dx = 360.0 / ncol

    hdr = Header(ncol=ncol, nrow=nrow, xmin=-180.0, ymin=-90.0, xmax=180.0,
                 ymax=90.0, dx=dx, dy=dx, nodata=NODATA, dtype="<f4")

    def band(v, flip, fill, r0, r1):
        src = slice(nrow - r1, nrow - r0) if flip else slice(r0, r1)
        blk = np.array(v[src, :], dtype="<f4")
        if flip:
            blk = blk[::-1]
        blk[~np.isfinite(blk) | (blk == fill)] = 0.0     # cover(x, 0.0)
        return blk

    class Bands:
        shape = (nrow, ncol)
        dtype = np.dtype("<f4")

        def __getitem__(self, sl):
            r0, r1 = sl.start, min(sl.stop, nrow)
            a = band(dem, dem_flip, dem_fill, r0, r1)
            c = band(conf, conf_flip, conf_fill, r0, r1)
            t2 = np.maximum(np.float32(0.1), a - (a - c))
            return a - (a - t2)

    write_nc(out_nc, hdr, Bands())
    print(f"wrote {out_nc}")


if __name__ == "__main__":
    p = json.loads(sys.argv[1])
    main(
        dem=p["fields"]["inputs"]["dem"],
        confining=p["fields"]["inputs"]["confining"],
        out_nc=sys.argv[2])
