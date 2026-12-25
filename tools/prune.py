#!/usr/bin/env python3
"""Delete published tree objects that the local tree no longer has.

tools/publish.py never deletes. When the tree changes shape (a withdrawn COG,
a withdrawn year, a renamed block) the old item and catalog objects stay in
the bucket, unlinked. This removes them: every object under
<prefix>/aef-annual/<year>/ with no file at the same path under
catalog/aef-annual/<year>/. Nothing outside the year folders is touched (the
collection assets, the styles, the docs and sync/ stay), and nothing is
deleted when the local tree is missing or nearly empty.

Dry run by default:

    .venv/bin/python tools/prune.py --via-proxy            # list what would go
    .venv/bin/python tools/prune.py --via-proxy --confirm  # delete it
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish import (  # noqa: E402
    ROOT, aws_session, collect_uploads, load_config, s3_client, split_s3_uri, via_proxy,
)

YEAR_KEY = re.compile(r"^aef-annual/\d{4}/")
# a guard against a broken local build: the tree is about 375,000 files
MIN_LOCAL = 1000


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
    local = {u.key for u in collect_uploads(config, ROOT)}
    local_tree = [k for k in local if YEAR_KEY.match(k[len(prefix) + 1:] if prefix else k)]
    if len(local_tree) < MIN_LOCAL:
        sys.exit(f"only {len(local_tree)} local year-tree files: build the tree before pruning")

    client = s3_client(aws_session(config), config)
    remote = set()
    for page in client.get_paginator("list_objects_v2").paginate(
            Bucket=bucket, Prefix=f"{prefix}/aef-annual/" if prefix else "aef-annual/"):
        remote.update(o["Key"] for o in page.get("Contents", []))
    stale = stale_keys(local, remote, prefix)
    print(f"{len(remote)} remote objects under aef-annual/, {len(stale)} not in the local tree")
    if not args.confirm:
        for key in stale[:20]:
            print(f"  would delete  {key}")
        if len(stale) > 20:
            print(f"  ... and {len(stale) - 20} more")
        print("\ndry run. re-run with --confirm to delete.")
        return 0
    failed = 0
    for i in range(0, len(stale), 1000):
        batch = stale[i:i + 1000]
        resp = client.delete_objects(Bucket=bucket, Delete={
            "Objects": [{"Key": k} for k in batch], "Quiet": True})
        for err in resp.get("Errors", []):
            failed += 1
            print(f"  FAILED  {err.get('Key')}: {err.get('Code')} {err.get('Message')}", file=sys.stderr)
        print(f"  {min(i + 1000, len(stale))}/{len(stale)} done", flush=True)
    if failed:
        print(f"{failed} deletions failed", file=sys.stderr)
        return 1
    print(f"deleted {len(stale)} object(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
