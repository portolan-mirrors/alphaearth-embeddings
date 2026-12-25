#!/usr/bin/env python3
"""Check the generated subtree and the item index against the collection.

* items.parquet exists beside every collection.json and is stac-geoparquet:
  it has the stac_version, assets, bbox and geometry columns, and one row per
  item JSON file in the tree.
* every year, zone and block subcatalog carries the collection's `updated`,
  and none lists 20 or more items (the subcatalog fan-out).
* the generated Markdown holds no code fence except the one SQL block
  assemble.py writes into each AGENTS.md.
* every year in the tree has an overview asset with a datetime interval, no
  overview outlives its year, and the newest one is the only `visual`
  overview and the one the default style draws.
* the file:size and file:checksum of every collection asset on disk match
  the file.

Runs on the full tree, locally and in CI after `assemble.py --from-published`.

Run: python3 tests/test_generated.py   (needs pyarrow)
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

CATALOG = Path(__file__).resolve().parent.parent / "catalog"
REQUIRED = {"stac_version", "assets", "bbox", "geometry", "id"}


def main() -> int:
    errors = []
    colls = sorted(CATALOG.rglob("collection.json"))
    if not colls:
        errors.append("no collection.json under catalog/")
    for coll_path in colls:
        coll_dir = coll_path.parent
        coll = json.loads(coll_path.read_text())
        parquet = coll_dir / "items.parquet"
        if not parquet.exists():
            errors.append(f"{coll_dir.name}: no items.parquet; run tools/assemble.py")
            continue
        schema = pq.read_schema(parquet)
        missing = REQUIRED - set(schema.names)
        if missing:
            errors.append(f"{coll_dir.name}/items.parquet lacks columns {sorted(missing)}")
        rows = pq.read_metadata(parquet).num_rows
        item_files = [p for p in coll_dir.glob("[0-9][0-9][0-9][0-9]/*/*/*.json")
                      if p.name != "catalog.json"]
        if rows != len(item_files):
            errors.append(f"{coll_dir.name}: items.parquet has {rows} rows, tree has {len(item_files)} items")
        declared = coll.get("assets", {}).get("items", {})
        if declared.get("table:row_count") != rows or "collection-mirror" not in declared.get("roles", []):
            errors.append(f"{coll_dir.name}: the items asset does not describe items.parquet")

        updated = coll.get("updated")
        years = sorted(p.parent.name for p in coll_dir.glob("[0-9][0-9][0-9][0-9]/catalog.json"))
        if not years:
            errors.append(f"{coll_dir.name}: no year subcatalogs")
        cats = (sorted(coll_dir.glob("[0-9][0-9][0-9][0-9]/catalog.json"))
                + sorted(coll_dir.glob("[0-9][0-9][0-9][0-9]/*/catalog.json"))
                + sorted(coll_dir.glob("[0-9][0-9][0-9][0-9]/*/*/catalog.json")))
        if not any(len(c.relative_to(coll_dir).parts) == 4 for c in cats):
            errors.append(f"{coll_dir.name}: no block subcatalogs")
        for cat in cats:
            doc = json.loads(cat.read_text())
            rel = cat.parent.relative_to(coll_dir)
            if doc.get("updated") != updated:
                errors.append(f"{rel}: updated is not the collection's {updated}")
            if sum(1 for link in doc["links"] if link["rel"] == "item") >= 20:
                errors.append(f"{rel}: 20 or more items in one subcatalog")
            for name, expected in (("README.md", 0), ("AGENTS.md", 2)):
                fences = [line for line in (cat.parent / name).read_text().splitlines()
                          if line.lstrip().startswith("```")]
                if len(fences) != expected:
                    errors.append(f"{rel}/{name}: {len(fences)} fence lines, expected {expected}")

        assets = coll.get("assets", {})
        # the declared file metadata of every asset present on disk matches it
        for key, asset in assets.items():
            href = asset.get("href", "")
            local = coll_dir / href[2:] if href.startswith("./") else None
            if local is None or not local.exists():
                continue
            digest = "1220" + hashlib.sha256(local.read_bytes()).hexdigest()
            if asset.get("file:size") != local.stat().st_size or asset.get("file:checksum") != digest:
                errors.append(f"{coll_dir.name}: asset {key} file:size or file:checksum is stale")
        visual = [k for k, a in assets.items() if "overview" in a.get("roles", []) and "visual" in a["roles"]]
        if len(visual) != 1:
            errors.append(f"{coll_dir.name}: {len(visual)} visual overviews, expected 1")
        for key in assets:
            if key.startswith("overview-") and key.split("-", 1)[1] not in years:
                errors.append(f"{coll_dir.name}: {key} has no year subcatalog")
        for year in years:
            asset = assets.get(f"overview-{year}")
            if not asset or not asset.get("start_datetime", "").startswith(year):
                errors.append(f"{coll_dir.name}: no dated overview asset for {year}")
        if years:
            newest = assets.get(f"overview-{years[-1]}", {})
            if "visual" not in newest.get("roles", []):
                errors.append(f"{coll_dir.name}: overview-{years[-1]} is not the visual overview")
            style = json.loads((coll_dir / "styles" / "embedding-rgb-latest.json").read_text())
            if not style["sources"]["overview"]["url"].endswith(f"aef-{years[-1]}-overview.tif"):
                errors.append("styles/embedding-rgb-latest.json does not draw the newest overview")
            style = json.loads((coll_dir / "styles" / "coverage.json").read_text())
            filters = [layer["filter"] for layer in style["layers"] if "filter" in layer]
            if not filters or any(f != ["==", ["get", "year"], int(years[-1])] for f in filters):
                errors.append("styles/coverage.json does not draw the newest year")
            style = json.loads((coll_dir / "styles" / "footprint-quality.json").read_text())
            want = ["==", ["get", "year"], int(years[-1])]
            filters = [layer["filter"] for layer in style["layers"] if "filter" in layer]
            if not filters or any(f != want and want not in f for f in filters):
                errors.append("styles/footprint-quality.json does not draw the newest year")
    for e in errors[:30]:
        print(f"error  {e}")
    if errors:
        return 1
    print(f"OK: {len(colls)} collection(s) with items.parquet and a consistent generated tree")
    return 0


if __name__ == "__main__":
    sys.exit(main())
