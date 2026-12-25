#!/usr/bin/env python3
"""Upload the sync state: the probe, the listing and the checksum table the catalog was built from.

Writes work/sync/upstream.json, work/listing.parquet and
work/checksums.parquet to <write_prefix>/sync/, outside the published
catalog. tools/sync.py compares the next probe with the first and the next
listing with the second, and reuses the third, so a sync asks only about new
and replaced files. With --probe-only, only upstream.json is written (a run
whose probe moved but whose files did not). Run it only after tools/publish.py --confirm
succeeded: the state must never get ahead of the published catalog, or a
change would be skipped.

Run: .venv/bin/python tools/publish_state.py [--via-proxy] --confirm
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402
from common import CHECKSUMS, LISTING, WORK  # noqa: E402

PROBE = WORK / "sync" / "upstream.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    parser.add_argument("--via-proxy", action="store_true",
                        help="write through data.source.coop (see publish.py)")
    parser.add_argument("--probe-only", action="store_true",
                        help="write only the probe state (sync/upstream.json)")
    args = parser.parse_args()
    config = publish.load_config()
    if args.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    files = [(PROBE, f"{prefix}/sync/upstream.json")]
    if not args.probe_only:
        files = [(LISTING, f"{prefix}/sync/listing.parquet"),
                 (CHECKSUMS, f"{prefix}/sync/checksums.parquet")] + files
    for local, key in files:
        print(f"target: s3://{bucket}/{key}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    missing = [str(p) for p, _ in files if not p.exists()]
    if missing:
        sys.exit(f"missing {missing}; run tools/sync.py first")
    client = publish.s3_client(publish.aws_session(config), config)
    # checksums first: a listing without its checksums would make the next
    # sync skip files it has no checksum for; the probe last
    order = sorted(files, key=lambda f: {"checksums.parquet": 0, "listing.parquet": 1}.get(
        f[0].name, 2))
    for local, key in order:
        ctype = "application/json" if local.suffix == ".json" else "application/vnd.apache.parquet"
        client.upload_file(str(local), bucket, key, ExtraArgs={"ContentType": ctype})
    print("uploaded the sync state")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
