"""Build one global RGB overview COG per year from the COGs' internal overviews.

Each upstream COG is 8192 x 8192 pixels at 10 m and carries internal overviews
down to 1 x 1, each pixel the renormalized mean of the 10 m vectors under it
(GCS README, "Create downsampled pyramids"). For each COG of YEAR this script
reads three bands from the overview at 1/64 resolution (128 x 128 pixels,
640 m): A03, A02 and A04, the bands of the Earth Engine catalog's own
visualization. It de-quantizes them (sign(v) * (v / 127.5)^2), stretches -0.25
to 0.25 to 1-255 as the EE visualization does, and warps them to Web Mercator
at the pixel size of zoom 7 (about 1.2 km at the equator). The result is
written as a GoogleMapsCompatible COG of red, green, blue and alpha, WebP
compressed at quality 85 (about 75 MB a year). Nothing
is read at 10 m: a year reads about 34,000 x 3 small tiles.

The COGs are "bottom-up" (positive y pixel size, see the publisher README);
the warp uses each file's own geotransform, so the mosaic is north-up.

It is a picture of three of 64 axes, for maps of the whole world. It is not
an analysis product: use the item COGs for that.

Usage: python tools/make_overview.py YEAR OUT.tif [--workers 48] [--limit N]
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import Affine
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import from_bounds

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LISTING, RGB_BANDS, RGB_RANGE, UPSTREAM_HTTPS  # noqa: E402

ZOOM = 7
FACTOR = 64
HALF = 20037508.342789244
GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MAX_RETRY": "8",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tiff",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_INGESTED_BYTES_AT_OPEN": "65536",
}
BAND_INDEX = [int(b[1:]) + 1 for b in RGB_BANDS]


def to_rgb(raw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """De-quantize and stretch (3, h, w) int8 to bytes 1-255; also the valid mask."""
    valid = (raw != -128).all(axis=0)
    v = raw.astype(np.float32)
    deq = np.sign(v) * (v / 127.5) ** 2
    lo, hi = RGB_RANGE
    rgb = np.clip(np.rint(1 + (deq - lo) / (hi - lo) * 254), 1, 255).astype(np.uint8)
    rgb[:, ~valid] = 0
    return rgb, valid


def read_coarse(key: str):
    """Three bands of KEY's 1/64 overview, with that level's geotransform."""
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(f"{UPSTREAM_HTTPS}/{key}") as src:
            levels = src.overviews(1)
            if FACTOR not in levels:
                raise SystemExit(f"{key}: no 1/{FACTOR} overview (has {levels})")
            crs = src.crs
            base = src.transform
            h, w = src.height // FACTOR, src.width // FACTOR
        with rasterio.open(f"{UPSTREAM_HTTPS}/{key}",
                           overview_level=levels.index(FACTOR)) as ovr:
            raw = ovr.read(BAND_INDEX)
            if raw.shape[1:] != (h, w):
                raise SystemExit(f"{key}: overview is {raw.shape[1:]}, expected {(h, w)}")
    transform = base * Affine.scale(FACTOR, FACTOR)
    return key, raw, transform, crs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("year", type=int)
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--limit", type=int, help="only the first N COGs (for a test)")
    args = ap.parse_args(argv)

    keys = sorted(r["key"] for r in pq.read_table(LISTING, columns=["key"]).to_pylist()
                  if r["key"].startswith(f"{args.year}/") and r["key"].endswith(".tiff"))
    if args.limit:
        keys = keys[:args.limit]
    if not keys:
        raise SystemExit(f"no COGs for {args.year}")
    n = 256 * 2 ** ZOOM
    res = 2 * HALF / n
    dst_transform = Affine(res, 0, -HALF, 0, -res, HALF)
    rgb = np.zeros((3, n, n), dtype=np.uint8)
    t0 = time.time()
    with cf.ThreadPoolExecutor(args.workers) as ex:
        for i, (key, raw, transform, crs) in enumerate(ex.map(read_coarse, keys), 1):
            src_rgb, valid = to_rgb(raw)
            if not valid.any():
                continue
            h, w = raw.shape[1:]
            xs = [transform.c, transform.c + w * transform.a]
            ys = [transform.f, transform.f + h * transform.e]
            west, south, east, north = transform_bounds(crs, "EPSG:3857", min(xs), min(ys),
                                                        max(xs), max(ys), densify_pts=21)
            north, south = min(north, HALF), max(south, -HALF)
            if north <= south:
                continue
            win = from_bounds(west, south, east, north, dst_transform)
            r0, c0 = max(math.floor(win.row_off) - 1, 0), max(math.floor(win.col_off) - 1, 0)
            r1 = min(math.ceil(win.row_off + win.height) + 1, n)
            c1 = min(math.ceil(win.col_off + win.width) + 1, n)
            if r1 <= r0 or c1 <= c0:
                continue
            part = rgb[:, r0:r1, c0:c1]
            part_transform = dst_transform * Affine.translation(c0, r0)
            reproject(src_rgb, part, src_transform=transform, src_crs=crs, src_nodata=0,
                      dst_transform=part_transform, dst_crs="EPSG:3857", dst_nodata=0,
                      init_dest_nodata=False, resampling=Resampling.bilinear)
            if i % 2000 == 0 or i == len(keys):
                print(f"  {i}/{len(keys)} in {time.time() - t0:.0f} s", flush=True)
    # nodata is 0 in all three bands; data bytes are 1-255
    alpha = np.bitwise_or(np.bitwise_or(rgb[0], rgb[1]), rgb[2])
    np.minimum(alpha, 1, out=alpha)
    alpha *= 255
    share = alpha.mean() / 255
    print(f"{args.year}: {len(keys)} COGs read, {share:.1%} of the frame has data", flush=True)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        raw_tif = Path(tmp) / "mosaic.tif"
        profile = {"driver": "GTiff", "width": n, "height": n, "count": 4, "dtype": "uint8",
                   "crs": "EPSG:3857", "transform": dst_transform, "tiled": True,
                   "blockxsize": 512, "blockysize": 512, "compress": "deflate",
                   "BIGTIFF": "YES", "photometric": "RGB"}
        with rasterio.open(raw_tif, "w", **profile) as dst:
            dst.write(rgb, [1, 2, 3])
            dst.write(alpha, 4)
            dst.colorinterp = [rasterio.enums.ColorInterp.red, rasterio.enums.ColorInterp.green,
                               rasterio.enums.ColorInterp.blue, rasterio.enums.ColorInterp.alpha]
        del rgb, alpha
        part = out.with_suffix(".part.tif")
        subprocess.run(["gdal_translate", "-q", "-of", "COG",
                        "-co", "TILING_SCHEME=GoogleMapsCompatible", "-co", f"ZOOM_LEVEL={ZOOM}",
                        "-colorinterp", "red,green,blue,alpha",
                        "-co", "COMPRESS=WEBP", "-co", "QUALITY=85",
                        "-co", "NUM_THREADS=ALL_CPUS", "-co", "BLOCKSIZE=256",
                        "-co", "RESAMPLING=BILINEAR", "-co", "OVERVIEW_RESAMPLING=AVERAGE",
                        "-co", "STATISTICS=NO", str(raw_tif), str(part)],
                       check=True, env={**os.environ, **GDAL_ENV})
        part.replace(out)
    print(f"{args.year}: wrote {out} ({out.stat().st_size / 1e6:.1f} MB) in "
          f"{(time.time() - t0) / 60:.1f} min")
    return 0


if __name__ == "__main__":
    sys.exit(main())
