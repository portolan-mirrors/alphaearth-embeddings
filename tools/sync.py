#!/usr/bin/env python3
"""Find new years or files upstream and rebuild the catalog when there are any.

Two levels of change detection, both anonymous and cheap:

1. **Probe** (one ListObjectsV2 request). List the top of
   s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/ with a
   delimiter: the year folders, and the ETag and size of the files beside them
   (aef_index.parquet, manifest.txt and the other index forms). Google
   regenerates the index and the manifest when it adds files, and a new year is
   a new folder. The probe is compared with the state of the last sync,
   <public_base>/sync/upstream.json. No difference: print "unchanged", write
   changed=false to $GITHUB_OUTPUT and stop.
2. **Full diff** (about 605,000 objects in 9 parallel walks, about a minute).
   Run when the probe moved, with --full, or on the scheduled monthly run that
   catches a file replaced in place without a new index. The listing is
   compared on (key, size, ETag) with the one the published catalog was built
   from, <public_base>/sync/listing.parquet. No COG or VRT moved and the
   publisher's aef_index.parquet is unchanged: the probe state is refreshed
   and nothing is rebuilt. A changed index alone rebuilds the items, the
   coverage and the tree, since it supplies every footprint.

When files moved, it fetches CRC64NVME checksums for the new and replaced
multipart objects only (tools/checksums.py, reusing sync/checksums.parquet),
downloads the publisher's index, rebuilds the items, the overview of every
year that changed, the coverage map, the thumbnail when the newest year
changed, and the tree (tools/assemble.py). It writes work/sync/diff.json and
changed=true, years=<changed years>.

Publishing is a separate step (tools/publish.py, then tools/publish_state.py),
so a failed build never reaches the bucket.

Run: .venv/bin/python tools/sync.py [--full] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CHECKSUMS, COLL, LISTING, PUBLIC_BASE, ROOT, WORK  # noqa: E402

STATE = f"{PUBLIC_BASE}/sync"
PREVIOUS = WORK / "sync" / "previous-listing.parquet"
PROBE = WORK / "sync" / "upstream.json"
DIFF = WORK / "sync" / "diff.json"
TOOLS = Path(__file__).resolve().parent
YEAR_RE = re.compile(r"^(\d{4})/.+\.(tiff|vrt)$")
COG_RE = re.compile(r"^(\d{4})/.+\.tiff$")
INDEX = "aef_index.parquet"


def run(script: str, *args: str) -> None:
    print(f"\n--- {script} {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, str(TOOLS / script), *args], check=True, cwd=ROOT)


def download(url: str, dest: Path) -> bool:
    """Fetch URL to DEST. False when it does not exist yet."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=600) as resp:
            dest.write_bytes(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    return True


def probe() -> dict:
    """The year folders and the top-level files' (size, ETag)."""
    import listing
    folders, files = listing.top_level(listing.client())
    return {"folders": folders,
            "files": {r["key"]: [r["size"], r["etag"]] for r in sorted(files, key=lambda r: r["key"])}}


def previous_probe() -> dict | None:
    path = WORK / "sync" / "previous-upstream.json"
    if not download(f"{STATE}/upstream.json", path):
        return None
    return json.loads(path.read_text())


def fetch_previous() -> bool:
    return download(f"{STATE}/listing.parquet", PREVIOUS)


def fetch_checksums() -> bool:
    return download(f"{STATE}/checksums.parquet", CHECKSUMS)


def signature(path: Path) -> dict[str, tuple[int, str]]:
    rows = pq.read_table(path, columns=["key", "size", "etag"]).to_pylist()
    return {r["key"]: (r["size"], r["etag"]) for r in rows if YEAR_RE.match(r["key"])}


def index_entry(path: Path) -> tuple | None:
    """(size, ETag) of the publisher's index in a listing, or None."""
    rows = pq.read_table(path, columns=["key", "size", "etag"]).to_pylist()
    return next(((r["size"], r["etag"]) for r in rows if r["key"] == INDEX), None)


def year_of(key: str) -> int | None:
    m = YEAR_RE.match(key)
    return int(m[1]) if m else None


def cog_years(sig: dict) -> set[int]:
    """The years that have at least one COG; a VRT left behind does not count."""
    return {int(m[1]) for k in sig if (m := COG_RE.match(k))}


def diff(old: dict, new: dict) -> dict:
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    changed = sorted(k for k in new.keys() & old.keys() if new[k] != old[k])
    old_years = cog_years(old)
    new_years = cog_years(new)
    # a moved VRT changes items but not the imagery, so only COGs schedule
    # an overview
    touched = {int(m[1]) for k in added + removed + changed if (m := COG_RE.match(k))}
    return {
        "added": len(added), "removed": len(removed), "changed": len(changed),
        "new_years": sorted(new_years - old_years),
        "removed_years": sorted(old_years - new_years),
        "years": sorted(touched & new_years),
        "sample_added": added[:50], "sample_removed": removed[:50],
        "sample_changed": changed[:50],
    }


def output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as fh:
            for k, v in values.items():
                fh.write(f"{k}={v}\n")


def set_aside_overviews(keep: list[int]) -> None:
    """Move local overviews of the years not rebuilt now out of the tree.

    assemble.py records any overview file it finds, and publish.py uploads it,
    so an old file left in a reused checkout would replace a newer published
    one. Without the file, assemble.py keeps the tracked asset as it is.
    """
    stale = WORK / "sync" / "set-aside-overviews"
    for path in sorted((COLL / "overviews").glob("aef-*-overview.tif")):
        year = int(path.name.split("-")[1])
        if year not in keep:
            stale.mkdir(parents=True, exist_ok=True)
            path.replace(stale / path.name)
            print(f"set aside {path.name} (not rebuilt in this run) in {stale}")


def fetch_published_collection() -> dict | None:
    path = WORK / "sync" / "published-collection.json"
    if not download(f"{PUBLIC_BASE}/{COLL.name}/collection.json", path):
        return None
    return json.loads(path.read_text())


def sha256_multihash(path: Path) -> str:
    import hashlib
    return "1220" + hashlib.sha256(path.read_bytes()).hexdigest()


# the overview fields assemble.py regenerates; every other field is kept
REGENERATED = ("roles", "start_datetime", "end_datetime")


def require_current_checkout(rebuilt: list[int], surviving: list[int],
                             thumbnail: int | None, published: dict | None) -> None:
    """Stop unless the tracked metadata of what is not rebuilt matches the bucket.

    An incremental rebuild keeps collection.json's entries for the overviews
    it does not rebuild, and the local thumbnail when it does not render one.
    In a checkout older than the last CI publication those describe files the
    bucket no longer holds, so the sync stops and asks for a git pull instead
    of publishing them. With nothing published, rebuild() rebuilds everything.
    """
    kept = [y for y in surviving if y not in rebuilt]
    if published is None:
        return

    def kept_fields(asset: dict | None) -> dict | None:
        return None if asset is None else {k: v for k, v in asset.items() if k not in REGENERATED}

    local = json.loads((COLL / "collection.json").read_text())["assets"]
    remote = published.get("assets", {})
    stale = [f"overview-{y}" for y in kept
             if f"overview-{y}" not in remote
             or kept_fields(remote[f"overview-{y}"]) != kept_fields(local.get(f"overview-{y}"))]
    if thumbnail is None:
        png = COLL / "thumbnail.png"
        want = remote.get("thumbnail", {}).get("file:checksum")
        if not png.exists() or want is None or sha256_multihash(png) != want:
            stale.append("thumbnail")
    if stale:
        raise SystemExit(f"this checkout's {', '.join(stale)} differ from the published catalog: "
                         "git pull (CI may have published since), then sync again")


def rebuild(years: list[int], thumbnail: int | None, surviving: list[int]) -> list[int]:
    """Rebuild the tree; returns the years whose overviews were rebuilt."""
    published = fetch_published_collection()
    if published is None and set(surviving) - set(years):
        # nothing published to keep metadata from: build every overview
        print("no published collection.json: rebuilding every overview and the thumbnail")
        years = sorted(surviving)
        thumbnail = years[-1] if years else None
    set_aside_overviews(years)
    require_current_checkout(years, surviving, thumbnail, published)
    if not CHECKSUMS.exists():
        fetch_checksums()
    run("checksums.py", str(LISTING), str(CHECKSUMS))
    run("fetch_index.py")
    run("build_items.py")
    for year in years:
        run("make_overview.py", str(year), str(COLL / "overviews" / f"aef-{year}-overview.tif"))
    run("make_coverage.py")
    # before assemble.py, which records the thumbnail's size and checksum
    if thumbnail is not None:
        run("make_thumbnail.py", str(thumbnail))
    run("assemble.py")
    return years


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--full", action="store_true",
                        help="list every year even when the probe is unchanged")
    parser.add_argument("--force", action="store_true",
                        help="rebuild even when the listing is unchanged")
    args = parser.parse_args()

    PROBE.parent.mkdir(parents=True, exist_ok=True)
    now = probe()
    PROBE.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n")
    before = previous_probe()
    print(f"probe: {len(now['folders'])} folders {now['folders']}, {len(now['files'])} files")
    if before == now and not (args.full or args.force):
        print("unchanged: the year folders and the index files did not move")
        output(changed="false", state="false")
        return 0
    if before is None:
        print("no probe state in the bucket yet")
    elif before != now:
        print(f"probe moved: folders {before.get('folders')} -> {now['folders']}, "
              f"index files {before.get('files')} -> {now['files']}")

    LISTING.parent.mkdir(parents=True, exist_ok=True)
    run("listing.py", str(LISTING))
    new = signature(LISTING)
    have_previous = fetch_previous()
    if have_previous:
        old = signature(PREVIOUS)
        report = diff(old, new)
        old_years = sorted(cog_years(old))
    else:
        report = diff({}, new)
        report["note"] = "no listing state in the bucket yet"
        old_years = []
    DIFF.parent.mkdir(parents=True, exist_ok=True)
    DIFF.write_text(json.dumps(report, indent=1))
    moved = report["added"] + report["removed"] + report["changed"]
    print(f"\nlisting diff: {report['added']} added, {report['removed']} removed, "
          f"{report['changed']} changed; new years: {report['new_years'] or 'none'}")
    # either comparison counts: a probe upload that failed can leave the
    # probe state behind the listing state
    index_moved = (before is not None
                   and before.get("files", {}).get(INDEX) != now["files"].get(INDEX))
    if have_previous and index_entry(PREVIOUS) != index_entry(LISTING):
        index_moved = True
    if not moved and not index_moved and fetch_published_collection() is None:
        # the listing state exists but the catalog does not (a publication
        # that failed before its collection): build it all again
        print("no published collection.json: rebuilding everything")
        index_moved = True
    if not moved and index_moved and not args.force:
        # The publisher's index supplies the footprints and grid of every
        # item: rebuild the items, the coverage and the tree, no overview.
        print("no COG or VRT moved, but the items need rebuilding")
        years = rebuild([], None, sorted(cog_years(new)))
        output(changed="true", state="true", years=",".join(str(y) for y in years))
        print("\nrebuilt; publish with tools/publish.py, then tools/publish_state.py")
        return 0
    if not moved and not args.force:
        # Only the probe state moved (an index regenerated with the same
        # files): record it so the next probe is quiet, rebuild nothing.
        print("no COG or VRT moved: nothing to rebuild")
        output(changed="false", state="true")
        return 0

    years = report["years"]
    new_years = sorted(cog_years(new))
    newest_moved = bool(new_years) and (not old_years or old_years[-1] != new_years[-1])
    thumbnail = new_years[-1] if new_years and (new_years[-1] in years or newest_moved) else None
    years = rebuild(years, thumbnail, new_years)
    output(changed="true", state="true", years=",".join(str(y) for y in years))
    print("\nrebuilt; publish with tools/publish.py, then tools/publish_state.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
