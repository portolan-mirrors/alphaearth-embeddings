"""Build one STAC item per upstream COG from the publisher's index and the bucket listing.

Inputs (all under work/):
  aef_index.parquet   the publisher's index, one row per COG (tools/fetch_index.py)
  listing.parquet     the bucket listing (tools/listing.py)
  checksums.parquet   file:checksum of every COG and VRT (tools/checksums.py)

Output: work/items.ndjson, one item per line, sorted by year and id.

The index gives the footprint (a densified WGS84 polygon, clipped to the UTM
zone), the CRS and the UTM bounds of the pixel array. The file name gives the
Earth Engine image and the pixel offset in it. The listing gives file:size and
LastModified, which becomes the item's `updated`. The checksum table gives
file:checksum. The build stops if they disagree: an index row without an
object, a COG without an index row, a file that is not 8192 x 8192 pixels of
10 m, or a size that differs from the checksummed size.

Usage: python tools/build_items.py
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq
import shapely
import shapely.geometry
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (CHECKSUMS, COG_TYPE, COLLECTION_ID, EE_ID, EXTENSIONS, INDEX, ITEMS,  # noqa: E402
                    LISTING, NODATA, UPSTREAM_BUCKET, UPSTREAM_HTTPS, UPSTREAM_PREFIX, VRT_TYPE)

KEY_RE = re.compile(r"(?P<year>\d{4})/(?P<zone>\d{1,2}[NS])/"
                    r"(?P<image>[a-z0-9]+)-(?P<yoff>\d{10})-(?P<xoff>\d{10})\.tiff")
SIZE = 8192
PIXEL = 10
S3_PREFIX = f"s3://{UPSTREAM_BUCKET}/{UPSTREAM_PREFIX}"


class BuildError(RuntimeError):
    pass


def outward(west: float, south: float, east: float, north: float, digits: int = 7) -> list[float]:
    """Round a bbox to DIGITS decimals without shrinking it inside its geometry."""
    f = 10 ** digits
    return [math.floor(west * f) / f, math.floor(south * f) / f,
            math.ceil(east * f) / f, math.ceil(north * f) / f]


def pixel_footprint(idx: dict) -> shapely.Geometry:
    """The pixel array's UTM rectangle in WGS84, clipped to the zone's longitudes.

    The publisher's index computes footprints the same way, then also clips
    them to the zone's hemisphere. A COG that lies wholly across the equator
    from its zone (it holds a sliver of valid pixels at the edge) is left with
    a line along the equator, which is not a footprint. Those get this one.
    """
    zone = idx["utm_zone"]
    tr = Transformer.from_crs(idx["crs"], "EPSG:4326", always_xy=True)
    w, s, e, n = idx["utm_west"], idx["utm_south"], idx["utm_east"], idx["utm_north"]
    steps = [k / 20 for k in range(20)]
    ring = ([(w + (e - w) * t, s) for t in steps] + [(e, s + (n - s) * t) for t in steps]
            + [(e - (e - w) * t, n) for t in steps] + [(w, n - (n - s) * t) for t in steps])
    xs, ys = tr.transform([p[0] for p in ring], [p[1] for p in ring])
    west = -180 + (int(zone[:-1]) - 1) * 6
    poly = shapely.Polygon(list(zip(xs, ys)))
    return poly.intersection(shapely.box(west, -90, west + 6, 90))


def geometry(idx: dict) -> tuple[dict, bool]:
    """The item footprint, and whether it came from the publisher's index."""
    shape = shapely.from_wkb(idx["geom"])
    from_index = shape.geom_type in ("Polygon", "MultiPolygon") and not shape.is_empty
    if not from_index:
        if shape.geom_type not in ("LineString", "MultiLineString") or max(
                abs(shape.bounds[1]), abs(shape.bounds[3])) > 1e-9:
            raise BuildError(f"{idx['path']}: unexpected footprint {shape.geom_type}")
        shape = pixel_footprint(idx)
    shape = shapely.set_precision(shape, 1e-7)
    if shape.geom_type not in ("Polygon", "MultiPolygon") or shape.is_empty:
        raise BuildError(f"{idx['path']}: unexpected footprint {shape.geom_type}")
    return json.loads(json.dumps(shapely.geometry.mapping(shape))), from_index


def zone_epsg(zone: str) -> int:
    return (32600 if zone.endswith("N") else 32700) + int(zone[:-1])


def build_item(idx: dict, tiff: dict, vrt: dict | None, sums: dict[str, dict]) -> dict:
    key = tiff["key"]
    m = KEY_RE.fullmatch(key)
    if not m:
        raise BuildError(f"unexpected key {key}")
    year, zone = int(m["year"]), m["zone"]
    if idx["year"] != year or idx["utm_zone"] != zone:
        raise BuildError(f"{key}: index says {idx['year']} {idx['utm_zone']}")
    if idx["crs"] != f"EPSG:{zone_epsg(zone)}":
        raise BuildError(f"{key}: index CRS {idx['crs']} is not zone {zone}")
    west, south, east, north = (idx["utm_west"], idx["utm_south"], idx["utm_east"], idx["utm_north"])
    if (east - west, north - south) != (SIZE * PIXEL, SIZE * PIXEL):
        raise BuildError(f"{key}: UTM bounds are not {SIZE} x {SIZE} pixels of {PIXEL} m")
    for k, obj in (("tiff", tiff), ("vrt", vrt)):
        if obj is None:
            continue
        s = sums.get(obj["key"])
        if s is None or s["size"] != obj["size"] or s["etag"] != obj["etag"]:
            raise BuildError(f"{obj['key']}: checksum table is stale; run tools/checksums.py")
    geom, from_index = geometry(idx)
    bbox = outward(*shapely.geometry.shape(geom).bounds)
    item_id = f"{year}-{zone}-{m['image']}-{m['yoff']}-{m['xoff']}"
    base = key[:-len(".tiff")]
    assets = {
        "data": {
            "href": f"{UPSTREAM_HTTPS}/{key}",
            "type": COG_TYPE,
            "title": f"Embedding {year}, UTM zone {zone} (64 bands, int8, 10 m COG in place)",
            "description": (f"Also readable as {S3_PREFIX}{key} with anonymous access. The file is "
                            "bottom-up (positive y pixel size); see the collection README."),
            "roles": ["data"],
            "file:size": tiff["size"],
            "file:checksum": sums[key]["checksum"],
            "nodata": NODATA,
        },
    }
    if vrt is not None:
        assets["vrt"] = {
            "href": f"{UPSTREAM_HTTPS}/{base}.vrt",
            "type": VRT_TYPE,
            "title": "GDAL VRT: a north-up view of the COG, from the host",
            "description": ("A warped VRT the host provides beside each COG. It reads the COG "
                            f"through /vsis3/{UPSTREAM_BUCKET}/..., so set AWS_NO_SIGN_REQUEST=YES."),
            "roles": ["data", "virtual"],
            # north-up, unlike the COG: overrides the item's proj:transform
            "proj:transform": [float(PIXEL), 0.0, west, 0.0, -float(PIXEL), north],
            "file:size": vrt["size"],
            "file:checksum": sums[vrt["key"]]["checksum"],
        }
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": EXTENSIONS,
        "id": item_id,
        "collection": COLLECTION_ID,
        "geometry": geom,
        "bbox": bbox,
        "properties": {
            "title": f"Satellite embedding {year}, UTM zone {zone}, image {m['image']} "
                     f"rows {int(m['yoff'])}+ cols {int(m['xoff'])}+",
            "datetime": f"{year}-01-01T00:00:00Z",
            "start_datetime": f"{year}-01-01T00:00:00Z",
            "end_datetime": f"{year}-12-31T23:59:59Z",
            "year": year,
            "aef:utm_zone": zone,
            "aef:ee_image": f"{EE_ID}/{m['image']}",
            "aef:ee_offset": [int(m["yoff"]), int(m["xoff"])],
            "proj:code": idx["crs"],
            "proj:bbox": [west, south, east, north],
            "proj:shape": [SIZE, SIZE],
            # bottom-up: the origin is the south-west corner, y grows north
            "proj:transform": [float(PIXEL), 0.0, west, 0.0, float(PIXEL), south],
            "updated": tiff["last_modified"],
            "aef:footprint": "index" if from_index else "pixel-array",
        },
        "assets": assets,
        "links": [],
    }


def build(index: list[dict], listing: list[dict], sums: dict[str, dict]) -> list[dict]:
    objects = {r["key"]: r for r in listing}
    tiffs = {k for k in objects if k.endswith(".tiff") and k[:4].isdigit()}
    by_key = {}
    for row in index:
        path = row["path"]
        if not path.startswith(S3_PREFIX):
            raise BuildError(f"index path outside the prefix: {path}")
        key = path[len(S3_PREFIX):]
        if key in by_key:
            raise BuildError(f"index lists {key} twice")
        by_key[key] = row
    no_obj = sorted(set(by_key) - tiffs)
    no_idx = sorted(tiffs - set(by_key))
    if no_obj or no_idx:
        raise BuildError(f"index rows without a COG: {len(no_obj)} {no_obj[:3]}; "
                         f"COGs without an index row: {len(no_idx)} {no_idx[:3]}")
    items = []
    for key in sorted(tiffs):
        vrt = objects.get(key[:-len(".tiff")] + ".vrt")
        items.append(build_item(by_key[key], objects[key], vrt, sums))
    ids = Counter(i["id"] for i in items)
    dup = [k for k, n in ids.items() if n > 1]
    if dup:
        raise BuildError(f"duplicate item ids {dup[:3]}")
    return sorted(items, key=lambda i: (i["properties"]["year"], i["id"]))


def main() -> int:
    cols = ["path", "crs", "year", "utm_zone", "utm_west", "utm_south", "utm_east", "utm_north", "geom"]
    index = pq.read_table(INDEX, columns=cols).to_pylist()
    listing = pq.read_table(LISTING).to_pylist()
    sums = {r["key"]: r for r in pq.read_table(CHECKSUMS).to_pylist()}
    items = build(index, listing, sums)
    ITEMS.parent.mkdir(parents=True, exist_ok=True)
    tmp = ITEMS.with_suffix(".tmp")
    with tmp.open("w") as fh:
        for item in items:
            fh.write(json.dumps(item, separators=(",", ":")) + "\n")
    tmp.replace(ITEMS)
    years = Counter(i["properties"]["year"] for i in items)
    no_vrt = sum(1 for i in items if "vrt" not in i["assets"])
    redone = sum(1 for i in items if i["properties"]["aef:footprint"] != "index")
    print(f"{len(items)} items ({no_vrt} without a VRT, {redone} footprints from the pixel array): "
          + ", ".join(f"{y} {n}" for y, n in sorted(years.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
