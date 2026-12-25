#!/usr/bin/env python3
"""Delete published tree objects that the local tree no longer has.

tools/publish.py never deletes. When the tree changes shape (a withdrawn COG,
a withdrawn year, a renamed block) the old item and catalog objects stay in
the bucket, unlinked. This removes them: every object under
<prefix>/aef-annual/<year>/ with no file at the same path under
catalog/aef-annual/<year>/. Nothing outside the year folders is touched (the
collection assets, the styles, the docs and sync/ stay).

It deletes only once the local tree is the published one: every catalog and
collection JSON under catalog/aef-annual/, and the root, must be in the
bucket with the same bytes (its ETag is the MD5 of a single-part upload),
and every other local year-tree file must be there. The local tree must
also be whole: every child and item link from the collection down resolves
to a local file, so a half-written tree cannot pass. Then the published
catalogs are the local ones, so a remote object the local tree lacks is
linked from nowhere. Run it after tools/publish.py has finished.

Dry run by default:

    .venv/bin/python tools/prune.py --via-proxy            # list what would go
    .venv/bin/python tools/prune.py --via-proxy --confirm  # delete it
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish import (  # noqa: E402
    ROOT, Upload, aws_session, collect_uploads, load_config, md5, s3_client, split_s3_uri,
    via_proxy,
)

YEAR_KEY = re.compile(r"^aef-annual/\d{4}/")
NODES = ("catalog.json", "collection.json")
BATCH = 1000


def unpublished(local: list[Upload], remote: dict[str, str]) -> list[str]:
    """Local files the bucket does not hold as they are, catalogs by their bytes."""
    out = []
    for u in local:
        etag = remote.get(u.key)
        if etag is None:
            out.append(u.key)
        elif u.local.name in NODES and etag.strip('"') != md5(u.local):
            out.append(u.key)
    return out


def broken_links(collection: Path) -> list[str]:
    """Child and item links under COLLECTION that resolve to no local file."""
    missing, todo = [], [collection]
    while todo:
        node = todo.pop()
        for link in json.loads(node.read_text()).get("links", []):
            if link.get("rel") not in ("child", "item"):
                continue
            target = (node.parent / link["href"]).resolve()
            if not target.is_file():
                missing.append(str(target))
            elif link["rel"] == "child":
                todo.append(target)
    return missing


def stale_keys(local: set[str], remote: set[str], prefix: str) -> list[str]:
    """Remote year-tree keys with no local file. Keys are full object keys."""
    base = f"{prefix}/" if prefix else ""
    out = []
    for key in remote:
        rel = key[len(base):] if key.startswith(base) else None
        if rel is not None and YEAR_KEY.match(rel) and key not in local:
            out.append(key)
    return sorted(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually delete")
    parser.add_argument("--via-proxy", action="store_true",
                        help="use the data.source.coop gateway with source-coop CLI credentials")
    args = parser.parse_args()

    config = load_config()
    if args.via_proxy:
        config = via_proxy(config)
    bucket, prefix = split_s3_uri(config["write_prefix"])
    base = f"{prefix}/" if prefix else ""
    uploads = collect_uploads(config, ROOT)
    local = {u.key for u in uploads}
    # the root, the collection and every year-tree file
    checked = [u for u in uploads
               if u.key == f"{base}catalog.json" or u.key.startswith(f"{base}aef-annual/")
               and (YEAR_KEY.match(u.key[len(base):]) or u.local.name in NODES)]

    broken = broken_links(ROOT / config["publish_dir"] / "aef-annual" / "collection.json")
    if broken:
        print(f"the local tree is not whole: {len(broken)} link(s) resolve to no file, "
              f"for example {broken[0]}; nothing deleted", file=sys.stderr)
        return 1

    client = s3_client(aws_session(config), config)
    remote: dict[str, str] = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=base):
        remote.update((o["Key"], o["ETag"]) for o in page.get("Contents", []))
    missing = unpublished(checked, remote)
    if missing:
        print(f"{len(missing)} local file(s) are not published as they are, for example:",
              file=sys.stderr)
        for key in missing[:10]:
            print(f"  {key}", file=sys.stderr)
        print("run tools/publish.py --confirm first; nothing deleted", file=sys.stderr)
        return 1
    stale = stale_keys(local, set(remote), prefix)
    print(f"{len(remote)} remote objects under aef-annual/, {len(stale)} not in the local tree")
    if not args.confirm:
        for key in stale[:20]:
            print(f"  would delete  {key}")
        if len(stale) > 20:
            print(f"  ... and {len(stale) - 20} more")
        print("\ndry run. re-run with --confirm to delete.")
        return 0
    failed = 0
    for i in range(0, len(stale), BATCH):
        batch = stale[i:i + BATCH]
        resp = client.delete_objects(Bucket=bucket, Delete={
            "Objects": [{"Key": k} for k in batch], "Quiet": True})
        for err in resp.get("Errors", []):
            failed += 1
            print(f"  FAILED  {err.get('Key')}: {err.get('Code')} {err.get('Message')}", file=sys.stderr)
        print(f"  {min(i + BATCH, len(stale))}/{len(stale)} done", flush=True)
    if failed:
        print(f"{failed} deletions failed", file=sys.stderr)
        return 1
    print(f"deleted {len(stale)} object(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
