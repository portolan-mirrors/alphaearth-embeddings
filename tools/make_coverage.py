"""Write the coverage map: coverage.parquet and coverage.pmtiles of every item footprint.

Reads work/items.ndjson (tools/build_items.py) and writes, under
catalog/aef-annual/:

  coverage.parquet  GeoParquet, one row per item: id, year, utm_zone, href,
                    footprint ("index", or "pixel-array" where the publisher's
                    footprint was a line), has_vrt and the footprint simplified to 0.0005 degrees (about 50 m),
                    sorted by year and id, with a bbox covering column
  coverage.pmtiles  vector tiles of the same rows, layer `footprints`, zoom 0
                    to 8, made with tippecanoe (dense tiles drop features)
  coverage-flags.pmtiles
                    the flagged rows only (footprint "pixel-array" or no VRT),
                    layer `flags`, zoom 0 to 8, with no feature dropped, so
                    every flag shows at every zoom

The styles draw one year at a time (styles/coverage.json filters on year).

Usage: python tools/make_coverage.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
import shapely.geometry

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import COLL, ITEMS  # noqa: E402

TOLERANCE = 0.0005


def rows():
    with ITEMS.open() as fh:
        for line in fh:
            item = json.loads(line)
            p = item["properties"]
            geom = shapely.geometry.shape(item["geometry"]).simplify(TOLERANCE, preserve_topology=True)
            yield {"id": item["id"], "year": p["year"], "utm_zone": p["aef:utm_zone"],
                   "href": item["assets"]["data"]["href"], "footprint": p["aef:footprint"],
                   "has_vrt": "vrt" in item["assets"], "geometry": geom}


def geo_metadata(bbox: list[float]) -> bytes:
    return json.dumps({
        "version": "1.1.0", "primary_column": "geometry",
        "columns": {"geometry": {
            "encoding": "WKB", "geometry_types": ["Polygon", "MultiPolygon"],
            "bbox": bbox,  # no crs member: the GeoParquet default, OGC:CRS84
            "covering": {"bbox": {"xmin": ["bbox", "xmin"], "ymin": ["bbox", "ymin"],
                                  "xmax": ["bbox", "xmax"], "ymax": ["bbox", "ymax"]}}}},
    }).encode()


def main() -> int:
    data = sorted(rows(), key=lambda r: (r["year"], r["id"]))
    geoms = [r["geometry"] for r in data]
    bounds = shapely.bounds(geoms)
    table = pa.table({
        "id": [r["id"] for r in data],
        "year": pa.array([r["year"] for r in data], pa.int16()),
        "utm_zone": [r["utm_zone"] for r in data],
        "href": [r["href"] for r in data],
        "footprint": [r["footprint"] for r in data],
        "has_vrt": pa.array([r["has_vrt"] for r in data], pa.bool_()),
        "bbox": pa.StructArray.from_arrays(
            [pa.array(bounds[:, i], pa.float64()) for i in range(4)],
            ["xmin", "ymin", "xmax", "ymax"]),
        "geometry": pa.array(shapely.to_wkb(geoms), pa.binary()),
    })
    total = [float(bounds[:, 0].min()), float(bounds[:, 1].min()),
             float(bounds[:, 2].max()), float(bounds[:, 3].max())]
    table = table.replace_schema_metadata({b"geo": geo_metadata(total)})
    out = COLL / "coverage.parquet"
    tmp = out.with_suffix(".part.parquet")
    pq.write_table(table, tmp, compression="zstd", row_group_size=20000)
    tmp.replace(out)
    print(f"{out}: {len(data)} rows, {out.stat().st_size / 1e6:.1f} MB", flush=True)

    with tempfile.TemporaryDirectory(dir=COLL) as tmpdir:
        seq = Path(tmpdir) / "footprints.geojsonl"
        with seq.open("w") as fh:
            for r in data:
                fh.write(json.dumps({"type": "Feature", "properties": {
                    "id": r["id"], "year": r["year"], "utm_zone": r["utm_zone"], "href": r["href"],
                    "footprint": r["footprint"], "has_vrt": r["has_vrt"]},
                    "geometry": shapely.geometry.mapping(r["geometry"])}) + "\n")
        pm = Path(tmpdir) / "coverage.pmtiles"
        subprocess.run(["tippecanoe", "-q", "-o", str(pm), "-l", "footprints", "-Z", "0", "-z", "8",
                        "--drop-densest-as-needed", "--extend-zooms-if-still-dropping",
                        "--simplification=4", "-P", "--force", str(seq)], check=True)
        shutil.move(str(pm), COLL / "coverage.pmtiles")

        flagged = [r for r in data if r["footprint"] != "index" or not r["has_vrt"]]
        fseq = Path(tmpdir) / "flags.geojsonl"
        with fseq.open("w") as fh:
            for r in flagged:
                fh.write(json.dumps({"type": "Feature", "properties": {
                    "id": r["id"], "year": r["year"], "utm_zone": r["utm_zone"],
                    "footprint": r["footprint"], "has_vrt": r["has_vrt"]},
                    "geometry": shapely.geometry.mapping(r["geometry"])}) + "\n")
        fpm = Path(tmpdir) / "coverage-flags.pmtiles"
        # no dropping, no tile size limits and no tiny-polygon merging: a few
        # thousand features, each kept at every zoom
        subprocess.run(["tippecanoe", "-q", "-o", str(fpm), "-l", "flags", "-Z", "0", "-z", "8",
                        "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction",
                        "--simplification=4",
                        "-P", "--force", str(fseq)], check=True)
        shutil.move(str(fpm), COLL / "coverage-flags.pmtiles")
    print(f"coverage.pmtiles: {(COLL / 'coverage.pmtiles').stat().st_size / 1e6:.1f} MB")
    print(f"coverage-flags.pmtiles: {len(flagged)} flagged footprints, "
          f"{(COLL / 'coverage-flags.pmtiles').stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
