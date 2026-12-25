#!/usr/bin/env python3
"""Draw the catalog icon: a crop of the newest overview in a rounded square.

The pixels are the embedding RGB of the overview (A03, A02, A04), so the icon
shows the data itself and no third-party logo. stac-js rejects SVG icons,
hence a 64 px PNG.

    .venv/bin/python tools/make_icon.py [YEAR]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import from_bounds
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "catalog" / "_assets" / "icon.png"
# Web Mercator metres, about 4.5° N to 46.8° N: the Gulf of Guinea to the Alps (varied
# embeddings and some sea, so the crop is never a flat colour)
BOUNDS = (-1_400_000, 500_000, 4_000_000, 5_900_000)
S = 256  # drawn at 4x, saved at 64 px


def main() -> int:
    overviews = sorted((ROOT / "catalog" / "aef-annual" / "overviews").glob("aef-*-overview.tif"))
    if len(sys.argv) > 1:
        overviews = [p for p in overviews if p.name == f"aef-{sys.argv[1]}-overview.tif"]
    if not overviews:
        raise SystemExit("no overview: run tools/make_overview.py first")
    with rasterio.open(overviews[-1]) as ds:
        win = from_bounds(*BOUNDS, ds.transform)
        rgba = ds.read(window=win, out_shape=(4, S, S), resampling=rasterio.enums.Resampling.average)
    tile = np.moveaxis(rgba, 0, -1).astype(np.uint8)
    tile[..., 3] = 255
    tile[rgba[3] == 0, :3] = (20, 50, 74)  # no data: the icon's dark ground
    img = Image.fromarray(tile, "RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=48, fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.resize((64, 64), Image.LANCZOS).save(OUT)
    print(f"wrote {OUT} from {overviews[-1].name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
