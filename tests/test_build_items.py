#!/usr/bin/env python3
"""Offline tests of tools/build_items.py on hand-made index, listing and checksum rows.

Run: .venv/bin/python tests/test_build_items.py   (needs shapely and pyproj)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import shapely  # noqa: E402

import build_items as b  # noqa: E402

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


KEY = "2024/10N/x086q72fv2f9q1x4a-0000008192-0000000000"
W, S = 336160.0, 4997120.0


def index_row(key=KEY, geom=None, south=S, zone="10N", crs="EPSG:32610", year=2024):
    if geom is None:
        geom = shapely.box(-125.08, 45.1, -124.03, 45.86)
    return {"path": f"s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/{key}.tiff",
            "crs": crs, "year": year, "utm_zone": zone, "utm_west": W, "utm_south": south,
            "utm_east": W + 81920, "utm_north": south + 81920, "geom": shapely.to_wkb(geom)}


def objs(key=KEY, vrt=True):
    rows = [{"key": f"{key}.tiff", "size": 100, "etag": "abc-3", "last_modified": "2025-11-06T02:26:10Z"}]
    if vrt:
        rows.append({"key": f"{key}.vrt", "size": 7, "etag": "d" * 32, "last_modified": "2025-11-17T11:44:38Z"})
    return rows


def sums(rows):
    return {r["key"]: {"key": r["key"], "size": r["size"], "etag": r["etag"],
                       "checksum": "e50208" + "00" * 8 if "-" in r["etag"] else "d50110" + r["etag"]}
            for r in rows}


listing = objs()
items = b.build([index_row()], listing, sums(listing))
it = items[0]
p = it["properties"]
check(it["id"] == "2024-10N-x086q72fv2f9q1x4a-0000008192-0000000000", f"id: {it['id']}")
check(p["datetime"] == "2024-01-01T00:00:00Z" and p["end_datetime"] == "2024-12-31T23:59:59Z", "year in datetime")
check(p["proj:transform"] == [10.0, 0.0, W, 0.0, 10.0, S], f"bottom-up transform: {p['proj:transform']}")
check(p["proj:code"] == "EPSG:32610" and p["proj:shape"] == [8192, 8192], "projection")
check(p["aef:ee_image"] == "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL/x086q72fv2f9q1x4a"
      and p["aef:ee_offset"] == [8192, 0], "Earth Engine image and offset")
check(it["assets"]["data"]["href"] == f"https://data.source.coop/tge-labs/aef/v1/annual/{KEY}.tiff", "COG href")
check(it["assets"]["vrt"]["proj:transform"] == [10.0, 0.0, W, 0.0, -10.0, S + 81920.0],
      f"the VRT is north-up: {it['assets']['vrt']['proj:transform']}")
check("proj:transform" not in it["assets"]["data"], "the COG uses the item's bottom-up transform")
check(it["assets"]["vrt"]["file:checksum"] == "d50110" + "d" * 32, "VRT md5 checksum")
check(p["updated"] == "2025-11-06T02:26:10Z" and p["aef:footprint"] == "index", "updated and footprint source")
check(it["bbox"][0] <= -125.08 and it["bbox"][3] >= 45.86, f"bbox covers the footprint: {it['bbox']}")

listing = objs(vrt=False)
check("vrt" not in b.build([index_row()], listing, sums(listing))[0]["assets"], "no VRT, no vrt asset")

# a COG wholly south of the equator in a northern zone: the index has a line
line = shapely.MultiLineString([[(173.94, 0), (173.90, 0)], [(173.90, 0), (173.20, 0)]])
key59 = "2025/59N/x8r3tvkfekxxqfmsm-0000008192-0000008192"
row = index_row(key59, geom=line, south=-81920.0, zone="59N", crs="EPSG:32659", year=2025)
row["utm_west"], row["utm_east"] = 663840.0, 745760.0
listing = objs(key59)
it = b.build([row], listing, sums(listing))[0]
check(it["properties"]["aef:footprint"] == "pixel-array" and it["geometry"]["type"] == "Polygon",
      "a line footprint is replaced by the pixel array's")
check(it["bbox"][1] < -0.7 and it["bbox"][3] <= 1e-6 and it["bbox"][2] <= 174.0 + 1e-9,
      f"the pixel-array footprint is south of the equator, within the zone: {it['bbox']}")

for name, rows, idx in (
        ("an index row without a COG", [], [index_row()]),
        ("a COG without an index row", objs(), []),
        ("a wrong CRS", objs(), [index_row(crs="EPSG:32611")]),
        ("a wrong size", objs(), [dict(index_row(), utm_east=W + 1000)])):
    try:
        b.build(idx, rows, sums(rows))
        check(False, f"{name} stops the build")
    except b.BuildError:
        pass
stale = objs()
s = sums(stale)
s[f"{KEY}.tiff"]["etag"] = "old-3"
try:
    b.build([index_row()], stale, s)
    check(False, "a stale checksum stops the build")
except b.BuildError:
    pass

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: build_items tests passed")
