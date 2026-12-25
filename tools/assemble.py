#!/usr/bin/env python3
"""Write the generated part of the catalog from the item index.

Input, one of:
  work/items.ndjson        made by tools/build_items.py (the default)
  --from-published         the published items.parquet, for CI

Output, all under catalog/aef-annual/:
  items.parquet                                   stac-geoparquet mirror of every item
  <YYYY>/catalog.json, README.md, AGENTS.md       one subcatalog per year
  <YYYY>/<zone>/catalog.json, README.md, AGENTS.md
                                                  one subcatalog per UTM zone
  <YYYY>/<zone>/<block>/catalog.json, README.md, AGENTS.md, <id>.json
                                                  one subcatalog per block of at
                                                  most 4 x 4 COGs, and its items
and, in the tracked files, the fields this script owns:
  collection.json   extent, summaries, updated, aef:source_updated, the year
                    `child` links, the items.parquet, overview and coverage
                    assets' file metadata, the navigation links
  catalog.json      updated
  README.md         the block between the assemble:years markers
  styles/*.json     the overview URL and the year in each style

A UTM zone holds up to several hundred COGs in a year, far over the 20
children a subcatalog may list (PTL-CAT-001). The COGs sit on a regular 81,920 m grid
anchored at the zone's central meridian and the equator (the false northing
in the south), so a block is 4 x 4 grid cells, 327.68 km on a side, and holds
at most 16 items. A block is named by its place in that grid, counted from
the central meridian and the equator: e01n14 is the first block column east
of the meridian and the 14th block row north of the equator, w02s03 the second
column west and the third row south. A name in degrees would mislead near
the poles, where a block's centre can fall outside its zone.

The item JSON is written from the Parquet rows read back, so the mirror and the
items cannot drift (PORTO-FMT-042). The year directories are generated and
ignored by git; the CI gate rebuilds them from the published items.parquet.

An overview or coverage asset is refreshed only when its file is present under
catalog/aef-annual/ (tools/make_overview.py and tools/make_coverage.py write
them). In CI, where they are not downloaded, the tracked entries stay as they
are.

Run: .venv/bin/python tools/assemble.py [--from-published]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import tempfile
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import rustac
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (ATTRIBUTION, CATALOG, COG_TYPE, COLL, COLLECTION_ID, ITEMS,  # noqa: E402
                    PUBLIC_BASE, RGB_BANDS, RGB_RANGE, browser_url, nav_links, nav_markdown)

PARQUET_URL = f"{PUBLIC_BASE}/{COLLECTION_ID}/items.parquet"
OVERVIEWS = COLL / "overviews"
STYLES = COLL / "styles"
NAV_RELS = {"alternate", "vcs", "issues", "about"}
LICENSE_LINE = (f"Licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). {ATTRIBUTION}")
MARK_BEGIN = "<!-- assemble:years:begin -->"
MARK_END = "<!-- assemble:years:end -->"
CELL = 81920
BLOCK = 4 * CELL
FANOUT = 20


def dump(path: Path, doc: dict, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=indent, ensure_ascii=False) + "\n")


def upsert_links(doc: dict, owned_rels: set[str], new: list[dict]) -> None:
    """Replace the links this script owns, keep every other link in place."""
    kept = [link for link in doc.get("links", []) if link.get("rel") not in owned_rels]
    doc["links"] = kept + new


def sha256_multihash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            h.update(block)
    return "1220" + h.hexdigest()


def year_of(item: dict) -> int:
    return int(item["properties"]["year"])


def zone_of(item: dict) -> str:
    return item["properties"]["aef:utm_zone"]


def zone_sort(zone: str) -> tuple[int, str]:
    return int(zone[:-1]), zone[-1]


@lru_cache(maxsize=None)
def to_lonlat(code: str) -> Transformer:
    return Transformer.from_crs(code, "EPSG:4326", always_xy=True)


def block_of(item: dict) -> tuple[int, int]:
    """The 4 x 4 grid block an item's south-west corner falls in."""
    west, south = item["properties"]["proj:bbox"][:2]
    false_northing = 10_000_000 if zone_of(item).endswith("S") else 0
    return math.floor((west - 500_000) / BLOCK), math.floor((south - false_northing) / BLOCK)


def block_name(zone: str, code: str, block: tuple[int, int]) -> tuple[str, float, float]:
    false_northing = 10_000_000 if zone.endswith("S") else 0
    x = 500_000 + (block[0] + 0.5) * BLOCK
    y = false_northing + (block[1] + 0.5) * BLOCK
    lon, lat = to_lonlat(code).transform(x, y)
    col, row = block
    name = (f"{'e' if col >= 0 else 'w'}{col + 1 if col >= 0 else -col:02d}"
            f"{'n' if row >= 0 else 's'}{row + 1 if row >= 0 else -row:02d}")
    return name, lat, lon


def fetch_published() -> None:
    COLL.mkdir(parents=True, exist_ok=True)
    tmp = COLL / "items.part.parquet"
    with urllib.request.urlopen(PARQUET_URL, timeout=600) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh, 1 << 22)
    tmp.replace(COLL / "items.parquet")


def ndjson_years():
    """(year, items) from work/items.ndjson, which build_items.py sorts by year."""
    year, batch = None, []
    with ITEMS.open() as fh:
        for line in fh:
            item = json.loads(line)
            if year is not None and year_of(item) != year:
                if year_of(item) < year:
                    raise SystemExit(f"{ITEMS} is not sorted by year")
                yield year, batch
                batch = []
            year = year_of(item)
            batch.append(item)
    if batch:
        yield year, batch


def merged_geo(metas: list[dict]) -> dict:
    geo = json.loads(json.dumps(metas[0]))
    col = geo["columns"][geo["primary_column"]]
    boxes = [m["columns"][m["primary_column"]].get("bbox") for m in metas]
    boxes = [b for b in boxes if b]
    if boxes:
        col["bbox"] = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                       max(b[2] for b in boxes), max(b[3] for b in boxes)]
    col["geometry_types"] = sorted({t for m in metas
                                    for t in m["columns"][m["primary_column"]].get("geometry_types", [])})
    return geo


def write_parquet() -> None:
    """Write items.parquet from work/items.ndjson, ordered by year, zone and id.

    rustac writes one year at a time (one schema per write; a year without a
    given asset would not fit another's), and pyarrow joins the years under
    one schema with the merged GeoParquet metadata, appending one year at a
    time. Memory stays at one year of items.
    """
    tmpdir = Path(tempfile.mkdtemp(dir=COLL, prefix="parts-"))
    try:
        parts = []
        for year, batch in ndjson_years():
            batch.sort(key=lambda i: (zone_sort(zone_of(i)), i["id"]))
            part = tmpdir / f"{year}.parquet"
            rustac.write_sync(str(part), batch)
            parts.append(part)
            del batch
        metas = [pq.read_metadata(p).metadata for p in parts]
        geo = merged_geo([json.loads(m[b"geo"]) for m in metas])
        schema = pa.unify_schemas([pq.read_schema(p) for p in parts], promote_options="permissive")
        schema = schema.with_metadata({b"geo": json.dumps(geo).encode(),
                                       b"stac-geoparquet": metas[0][b"stac-geoparquet"]})
        empty = schema.empty_table()
        tmp = COLL / "items.part.parquet"
        with pq.ParquetWriter(tmp, schema, compression="zstd") as writer:
            for part in parts:
                # promote one year to the shared schema (a year without a vrt
                # asset gains it as null), then append it
                table = pa.concat_tables([empty, pq.read_table(part)], promote_options="permissive")
                writer.write_table(table.select(schema.names).cast(schema), row_group_size=8192)
                del table
        tmp.replace(COLL / "items.parquet")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def parquet_years():
    """(year, items) read back from items.parquet, one year in memory at a time."""
    path = COLL / "items.parquet"
    meta = pq.read_metadata(path).metadata
    keep = {k: v for k, v in meta.items() if k in (b"geo", b"stac-geoparquet")}
    years = sorted(set(pq.read_table(path, columns=["year"]).column("year").to_pylist()))
    tmpdir = Path(tempfile.mkdtemp(dir=COLL, prefix="read-"))
    try:
        for year in years:
            table = pq.read_table(path, filters=[("year", "=", year)])
            part = tmpdir / f"{year}.parquet"
            pq.write_table(table.replace_schema_metadata(keep), part)
            del table
            rows = rustac.read_sync(str(part))["features"]
            part.unlink()
            yield int(year), [clean_item(r) for r in rows]
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def clean_item(row: dict) -> dict:
    """An item as read back from Parquet, without its links (set when written)."""
    item = {k: v for k, v in row.items() if k != "links"}
    item["collection"] = COLLECTION_ID
    return item


def with_links(item: dict) -> dict:
    out = dict(item)
    out["links"] = [
        {"rel": "root", "href": "../../../../catalog.json", "type": "application/json"},
        {"rel": "parent", "href": "./catalog.json", "type": "application/json"},
        {"rel": "collection", "href": "../../../collection.json", "type": "application/json"},
    ]
    return out


def subcatalog(cid: str, title: str, description: str, rel: str, depth: int,
               updated: str, children: list[dict], nav: bool = True) -> dict:
    up = "../" * depth
    # a year's parent is the collection; a zone's is its year; a block's its zone
    parent = "../collection.json" if depth == 2 else "../catalog.json"
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": ["https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"],
        "id": cid,
        "title": title,
        "description": description,
        "updated": updated,
        "links": [
            {"rel": "root", "href": f"{up}catalog.json", "type": "application/json",
             "title": "AlphaEarth Foundations Satellite Embedding"},
            {"rel": "parent", "href": parent, "type": "application/json"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown",
             "title": "README"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
             "title": "Agent guide"},
            *children,
            *(nav_links(rel) if nav else []),
        ],
    }


def lat_label(lat: float) -> str:
    return f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'}"


def lon_label(lon: float) -> str:
    return f"{abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"


def bbox_label(items: list[dict]) -> str:
    w = min(i["bbox"][0] for i in items)
    s = min(i["bbox"][1] for i in items)
    e = max(i["bbox"][2] for i in items)
    n = max(i["bbox"][3] for i in items)
    return f"{lat_label(s)} to {lat_label(n)}, {lon_label(w)} to {lon_label(e)}"


def block_docs(year: int, zone: str, name: str, items: list[dict]) -> tuple[str, str]:
    rel = f"{COLLECTION_ID}/{year}/{zone}/{name}/catalog.json"
    rows = "\n".join(
        f"| [{i['id']}]({i['id']}.json) | {lat_label((i['bbox'][1] + i['bbox'][3]) / 2)} "
        f"{lon_label((i['bbox'][0] + i['bbox'][2]) / 2)} "
        f"| {i['assets']['data']['file:size'] / 1e9:,.2f} |"
        for i in items)
    readme = "\n".join([
        f"# Satellite embedding {year}, UTM zone {zone}, block {name}",
        "",
        nav_markdown(rel),
        "",
        f"The {len(items)} COGs of {year} in one 327.68 km block of UTM zone {zone}",
        f"({bbox_label(items)}). Each item links its 64-band, 10 m COG in place on",
        f"Source Cooperative. {LICENSE_LINE} See the [collection README](../../../README.md)",
        "for the bands, the de-quantization and the provenance, and its",
        "[agent guide](../../../AGENTS.md) before querying.",
        "",
        "| Item | Centre | COG size (GB) |",
        "|---|---|---:|",
        rows,
        "",
    ])
    agents = "\n".join([
        f"# Agent guide: satellite embedding {year}, zone {zone}, block {name}",
        "",
        "The item JSON in this folder is generated from `items.parquet`. Read the",
        "collection's [agent guide](../../../AGENTS.md) for the bands, the",
        "de-quantization and the recipes. To list these items without walking the folder:",
        "",
        "```sql",
        "SELECT id, assets.data.href",
        f"FROM read_parquet('{PARQUET_URL}')",
        f"WHERE year = {year} AND id IN ({', '.join(repr(i['id']) for i in items)})",
        "ORDER BY id;",
        "```",
        "",
    ])
    return readme, agents


def zone_docs(year: int, zone: str, blocks: list[tuple[str, list[dict]]]) -> tuple[str, str]:
    rel = f"{COLLECTION_ID}/{year}/{zone}/catalog.json"
    n = sum(len(v) for _, v in blocks)
    rows = "\n".join(
        f"| [{name}]({browser_url(f'{COLLECTION_ID}/{year}/{zone}/{name}/catalog.json')}) "
        f"| {bbox_label(v)} | {len(v)} | [README]({name}/README.md) |"
        for name, v in blocks)
    readme = "\n".join([
        f"# Satellite embedding {year}, UTM zone {zone}",
        "",
        nav_markdown(rel),
        "",
        f"The {n} COGs of {year} in UTM zone {zone}, grouped in blocks of at most",
        f"4 x 4 COGs (327.68 km). {LICENSE_LINE} See the",
        "[collection README](../../README.md) for the bands and the provenance, and its",
        "[agent guide](../../AGENTS.md) before querying.",
        "",
        "| Block | Extent | COGs | Docs |",
        "|---|---|---:|---|",
        rows,
        "",
    ])
    agents = "\n".join([
        f"# Agent guide: satellite embedding {year}, UTM zone {zone}",
        "",
        "The block folders and item JSON here are generated from `items.parquet`.",
        "Read the collection's [agent guide](../../AGENTS.md) for the recipes. To list",
        "this zone's items:",
        "",
        "```sql",
        "SELECT id, assets.data.href, bbox",
        f"FROM read_parquet('{PARQUET_URL}')",
        f"WHERE year = {year} AND \"aef:utm_zone\" = '{zone}'",
        "ORDER BY id;",
        "```",
        "",
    ])
    return readme, agents


def year_docs(year: int, zones: list[tuple[str, int]]) -> tuple[str, str]:
    rel = f"{COLLECTION_ID}/{year}/catalog.json"
    n = sum(c for _, c in zones)
    rows = "\n".join(
        f"| [{z}]({browser_url(f'{COLLECTION_ID}/{year}/{z}/catalog.json')}) | {c} "
        f"| [README]({z}/README.md) |" for z, c in zones)
    readme = "\n".join([
        f"# Satellite embedding {year}",
        "",
        nav_markdown(rel),
        "",
        f"The {year} annual embedding: {n} COGs, grouped by UTM zone. {LICENSE_LINE}",
        "See the [collection README](../README.md) for the bands, the de-quantization",
        "and the provenance, and its [agent guide](../AGENTS.md) before querying.",
        "",
        "| UTM zone | COGs | Docs |",
        "|---|---:|---|",
        rows,
        "",
    ])
    agents = "\n".join([
        f"# Agent guide: satellite embedding {year}",
        "",
        "The zone and block folders and the item JSON here are generated from",
        "`items.parquet`. Read the collection's [agent guide](../AGENTS.md) for the",
        "recipes. To count this year's COGs per zone:",
        "",
        "```sql",
        "SELECT \"aef:utm_zone\" AS zone, count(*) AS cogs",
        f"FROM read_parquet('{PARQUET_URL}')",
        f"WHERE year = {year}",
        "GROUP BY zone ORDER BY zone;",
        "```",
        "",
    ])
    return readme, agents


def as_datetime(value) -> datetime:
    """An item time as an aware datetime; Parquet rows hold datetimes, JSON text."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def rfc3339(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def interval(items: list[dict]) -> tuple[str, str]:
    """The earliest start and latest end, compared as times, not as text."""
    return (rfc3339(min(as_datetime(i["properties"]["start_datetime"]) for i in items)),
            rfc3339(max(as_datetime(i["properties"]["end_datetime"]) for i in items)))


def overview_asset(year: int, latest: bool, span: tuple[str, str]) -> dict | None:
    path = OVERVIEWS / f"aef-{year}-overview.tif"
    if not path.exists():
        return None
    import rasterio
    with rasterio.open(path) as src:
        shape = [src.height, src.width]
        transform = list(src.transform)[:6]
        code = f"EPSG:{src.crs.to_epsg()}"
        pixel = round(abs(src.transform.a), 6)
    lo, hi = RGB_RANGE
    bands = [{"name": name, "description": f"Embedding axis {name}, de-quantized and stretched "
              f"from {lo} to {hi} onto 1-255", "data_type": "uint8", "nodata": 0,
              "raster:spatial_resolution": pixel, "raster:sampling": "area"}
             for name in RGB_BANDS]
    return {
        "href": f"./overviews/{path.name}",
        "type": COG_TYPE,
        "title": f"Satellite embedding {year}: global RGB overview of {', '.join(RGB_BANDS)} "
                 "(zoom 7, about 1.2 km)",
        "description": (f"Every {year} COG, read from its 1/64 internal overview (640 m), with bands "
                        f"{', '.join(RGB_BANDS)} as red, green and blue (the Earth Engine catalog's "
                        f"visualization), de-quantized, stretched from {lo} to {hi} and mosaicked "
                        "to Web Mercator by tools/make_overview.py. Three of 64 axes, for maps of "
                        "the whole world; use the item COGs for analysis."),
        "roles": ["visual", "overview"] if latest else ["overview"],
        "start_datetime": span[0],
        "end_datetime": span[1],
        "file:size": path.stat().st_size,
        "file:checksum": sha256_multihash(path),
        "proj:code": code,
        "proj:shape": shape,
        "proj:transform": transform,
        "bands": bands,
    }


def with_year(expr, year: int):
    """EXPR with every ["==", ["get", "year"], N] clause set to YEAR."""
    if isinstance(expr, list):
        if expr[:2] == ["==", ["get", "year"]]:
            return ["==", ["get", "year"], year]
        return [with_year(e, year) for e in expr]
    return expr


def update_styles(latest: int) -> None:
    """Point each overview style at the newest overview. The style files are tracked."""
    for path in sorted(STYLES.glob("*.json")):
        style = json.loads(path.read_text())
        meta = style.setdefault("metadata", {})
        if meta.get("aef:year") != "latest":
            continue
        if "overview" in style["sources"]:
            style["sources"]["overview"]["url"] = (
                f"cog://{PUBLIC_BASE}/{COLLECTION_ID}/overviews/aef-{latest}-overview.tif")
        for layer in style.get("layers", []):
            if layer.get("source") in ("coverage", "flags") and "filter" in layer:
                layer["filter"] = with_year(layer["filter"], latest)
        # each style names itself; "{year}" in aef:name is the newest year
        if "aef:name" in meta:
            style["name"] = meta["aef:name"].format(year=latest)
        dump(path, style)


def update_readme(stats: dict[int, dict]) -> None:
    path = COLL / "README.md"
    text = path.read_text()
    if MARK_BEGIN not in text or MARK_END not in text:
        raise SystemExit(f"{path}: missing the assemble:years markers")
    rows = ["| Year | COGs | COG size (TB) | Subcatalog |", "|---|---:|---:|---|"]
    for year, st in sorted(stats.items()):
        url = browser_url(f"{COLLECTION_ID}/{year}/catalog.json")
        rows.append(f"| {year} | {st['count']:,} | {st['bytes'] / 1e12:,.1f} | [{year}]({url}) |")
    total = sum(st["bytes"] for st in stats.values())
    n = sum(st["count"] for st in stats.values())
    rows.append(f"| **All** | **{n:,}** | **{total / 1e12:,.1f}** | |")
    head, rest = text.split(MARK_BEGIN, 1)
    _, tail = rest.split(MARK_END, 1)
    path.write_text(head + MARK_BEGIN + "\n" + "\n".join(rows) + "\n" + MARK_END + tail)


def year_stats(items: list[dict]) -> dict:
    return {
        "count": len(items),
        "bytes": sum(i["assets"]["data"]["file:size"] for i in items),
        "bbox": [min(i["bbox"][0] for i in items), min(i["bbox"][1] for i in items),
                 max(i["bbox"][2] for i in items), max(i["bbox"][3] for i in items)],
        "interval": interval(items),
        "updated": max(i["properties"]["updated"] for i in items),
        "zones": {zone_of(i) for i in items},
        "codes": {i["properties"]["proj:code"] for i in items},
    }


def write_year(year: int, items: list[dict], updated: str) -> list[tuple[str, int]]:
    zones: dict[str, list[dict]] = defaultdict(list)
    for r in items:
        zones[zone_of(r)].append(r)
    zone_links, zone_counts = [], []
    for zone in sorted(zones, key=zone_sort):
        zitems = zones[zone]
        code = zitems[0]["properties"]["proj:code"]
        grouped: dict[tuple[int, int], list[dict]] = defaultdict(list)
        for r in zitems:
            grouped[block_of(r)].append(r)
        named = {}
        for block, bitems in grouped.items():
            name, lat, lon = block_name(zone, code, block)
            if name in named:
                raise SystemExit(f"{year}/{zone}: blocks {block} and {named[name][0]} are both {name}")
            named[name] = (block, lat, lon, bitems)
        # north to south, then west to east, as a map is read
        order = sorted(named, key=lambda k: (-named[k][1], named[k][2]))
        zdir = COLL / str(year) / zone
        block_links, blocks = [], []
        for name in order:
            _block, _lat, _lon, bitems = named[name]
            bitems = sorted(bitems, key=lambda i: i["id"])
            if len(bitems) >= FANOUT:
                raise SystemExit(f"{year}/{zone}/{name}: {len(bitems)} items, over the fan-out")
            bdir = zdir / name
            item_links = []
            for item in bitems:
                dump(bdir / f"{item['id']}.json", with_links(item), indent=1)
                item_links.append({"rel": "item", "href": f"./{item['id']}.json",
                                   "type": "application/geo+json", "title": item["properties"]["title"]})
            rel = f"{COLLECTION_ID}/{year}/{zone}/{name}/catalog.json"
            doc = subcatalog(
                f"{COLLECTION_ID}-{year}-{zone}-{name}",
                f"Satellite embedding {year}, UTM zone {zone}, block {name}",
                f"The {len(bitems)} COGs of {year} in one 4 x 4 block of UTM zone {zone} "
                f"({bbox_label(bitems)}). Read the [agent guide](AGENTS.md) before querying.",
                rel, 4, updated, item_links)
            dump(bdir / "catalog.json", doc)
            readme, agents = block_docs(year, zone, name, bitems)
            (bdir / "README.md").write_text(readme)
            (bdir / "AGENTS.md").write_text(agents)
            block_links.append({"rel": "child", "href": f"./{name}/catalog.json",
                                "type": "application/json",
                                "title": f"Block {name}, {bbox_label(bitems)} ({len(bitems)} COGs)"})
            blocks.append((name, bitems))
        doc = subcatalog(
            f"{COLLECTION_ID}-{year}-{zone}",
            f"Satellite embedding {year}, UTM zone {zone}",
            f"The {len(zitems)} COGs of {year} in UTM zone {zone}, in {len(blocks)} blocks of up to "
            "4 x 4 COGs. Read the [agent guide](AGENTS.md) before querying.",
            f"{COLLECTION_ID}/{year}/{zone}/catalog.json", 3, updated, block_links)
        dump(zdir / "catalog.json", doc)
        readme, agents = zone_docs(year, zone, blocks)
        (zdir / "README.md").write_text(readme)
        (zdir / "AGENTS.md").write_text(agents)
        zone_links.append({"rel": "child", "href": f"./{zone}/catalog.json",
                           "type": "application/json",
                           "title": f"UTM zone {zone} ({len(zitems)} COGs)"})
        zone_counts.append((zone, len(zitems)))
    ydir = COLL / str(year)
    doc = subcatalog(
        f"{COLLECTION_ID}-{year}",
        f"Satellite embedding {year}",
        f"The {len(items)} COGs of the {year} annual AlphaEarth Foundations Satellite Embedding, "
        "grouped by UTM zone. Read the [agent guide](AGENTS.md) before querying.",
        f"{COLLECTION_ID}/{year}/catalog.json", 2, updated, zone_links)
    dump(ydir / "catalog.json", doc)
    readme, agents = year_docs(year, zone_counts)
    (ydir / "README.md").write_text(readme)
    (ydir / "AGENTS.md").write_text(agents)
    return zone_counts


def file_meta(asset: dict) -> None:
    local = COLL / asset["href"][2:]
    if local.exists():
        asset["file:size"] = local.stat().st_size
        asset["file:checksum"] = sha256_multihash(local)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-published", action="store_true",
                        help="read the published items.parquet instead of work/items.ndjson")
    args = parser.parse_args()

    if args.from_published:
        fetch_published()
    else:
        write_parquet()

    coll_path = COLL / "collection.json"
    coll = json.loads(coll_path.read_text())
    if args.from_published:
        updated = coll["updated"]
    else:
        updated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for old in COLL.glob("[0-9][0-9][0-9][0-9]"):
        shutil.rmtree(old)
    stats: dict[int, dict] = {}
    for year, rows in parquet_years():
        write_year(year, rows, updated)
        stats[year] = year_stats(rows)
        del rows
    if not stats:
        raise SystemExit("no items")
    years = sorted(stats)
    # before the asset file metadata below, which hashes the style files
    update_styles(years[-1])

    # --- the tracked collection
    boxes = [st["bbox"] for st in stats.values()]
    coll["extent"] = {
        "spatial": {"bbox": [[math.floor(min(b[0] for b in boxes) * 1e6) / 1e6,
                              math.floor(min(b[1] for b in boxes) * 1e6) / 1e6,
                              math.ceil(max(b[2] for b in boxes) * 1e6) / 1e6,
                              math.ceil(max(b[3] for b in boxes) * 1e6) / 1e6]]},
        "temporal": {"interval": [[min(st["interval"][0] for st in stats.values()),
                                   max(st["interval"][1] for st in stats.values())]]},
    }
    coll["updated"] = updated
    coll["aef:source_updated"] = max(st["updated"] for st in stats.values())
    coll["summaries"] = {
        "year": years,
        "aef:utm_zone": sorted(set().union(*(st["zones"] for st in stats.values())), key=zone_sort),
        "proj:code": sorted(set().union(*(st["codes"] for st in stats.values())),
                            key=lambda c: int(c.split(":")[1])),
    }
    assets = coll.setdefault("assets", {})
    parquet = COLL / "items.parquet"
    n = sum(st["count"] for st in stats.values())
    assets["items"] = {
        "href": "./items.parquet",
        "type": "application/vnd.apache.parquet",
        "title": "Item index (stac-geoparquet)",
        "description": "STAC GeoParquet copy of every item in this collection, one row per COG, "
                       "ordered by year, UTM zone and id. The item JSON is normative.",
        "roles": ["collection-mirror"],
        "file:size": parquet.stat().st_size,
        "file:checksum": sha256_multihash(parquet),
        "table:row_count": n,
    }
    for key in [k for k in assets if k.startswith("overview-")]:
        if int(key.split("-", 1)[1]) not in stats:
            del assets[key]
    for year in years:
        latest = year == years[-1]
        span = stats[year]["interval"]
        asset = overview_asset(year, latest, span)
        key = f"overview-{year}"
        if asset is not None:
            assets[key] = asset
        elif key in assets:
            assets[key]["roles"] = ["visual", "overview"] if latest else ["overview"]
            assets[key]["start_datetime"], assets[key]["end_datetime"] = span
    for key, asset in assets.items():
        if asset.get("href", "").startswith("./") and not key.startswith("overview-") and key != "items":
            file_meta(asset)
    order = ["items"] + [f"overview-{y}" for y in reversed(years)]
    coll["assets"] = {k: assets[k] for k in order if k in assets} | {
        k: v for k, v in assets.items() if k not in order}
    missing = [y for y in years if f"overview-{y}" not in coll["assets"]]
    if missing:
        raise SystemExit(f"no overview for {missing}; run tools/make_overview.py")
    year_links = [{"rel": "child", "href": f"./{y}/catalog.json", "type": "application/json",
                   "title": f"Satellite embedding {y} ({stats[y]['count']:,} COGs)"} for y in years]
    upsert_links(coll, {"child"} | NAV_RELS, year_links + nav_links(f"{COLLECTION_ID}/collection.json"))
    dump(coll_path, coll)

    root_path = CATALOG / "catalog.json"
    root = json.loads(root_path.read_text())
    root["updated"] = updated
    upsert_links(root, NAV_RELS, nav_links("catalog.json"))
    dump(root_path, root)

    update_readme(stats)
    print(f"{n} items, " + ", ".join(f"{y}: {st['count']}" for y, st in sorted(stats.items())))


if __name__ == "__main__":
    main()
