#!/usr/bin/env python3
"""Offline tests of tools/prune.py: only stale year-tree objects are deleted."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from prune import stale_keys  # noqa: E402

P = "alphaearth-embeddings"
local = {f"{P}/aef-annual/2024/10N/w01n16/a.json", f"{P}/aef-annual/2024/10N/w01n16/catalog.json",
         f"{P}/aef-annual/collection.json"}
remote = local | {f"{P}/aef-annual/2024/10N/n45w124/a.json",      # renamed block: stale
                  f"{P}/aef-annual/items.parquet",                 # collection asset: kept
                  f"{P}/aef-annual/overviews/aef-2016-overview.tif",  # not a year folder: kept
                  f"{P}/sync/listing.parquet",                     # sync state: kept
                  "other/aef-annual/2024/x.json"}                  # another prefix: kept
got = stale_keys(local, remote, P)
if got != [f"{P}/aef-annual/2024/10N/n45w124/a.json"]:
    raise SystemExit(f"FAIL: stale keys {got}")
print("OK: prune tests passed")
