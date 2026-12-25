"""List Taylor Geospatial's AlphaEarth Foundations bucket prefix into a Parquet table.

The prefix (s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/) holds
one folder per year, about 66,000 objects each (a COG and a VRT per file),
plus the publisher's index and manifest. One anonymous ListObjectsV2 walk per
year runs in parallel; the whole listing takes about a minute.

The table (key, size, etag, last_modified, checksum_algorithm) is the input to
tools/checksums.py and tools/build_items.py, and the sync's full diff.

Usage: python tools/listing.py OUT.parquet [--years 2024,2025]
With --years, only those year folders are listed (plus the top-level files).
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import sys
from pathlib import Path

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from botocore import UNSIGNED
from botocore.config import Config

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import UPSTREAM_BUCKET, UPSTREAM_PREFIX  # noqa: E402

SCHEMA = pa.schema([("key", pa.string()), ("size", pa.int64()), ("etag", pa.string()),
                    ("last_modified", pa.string()), ("checksum_algorithm", pa.string())])


def client():
    return boto3.client("s3", region_name="us-west-2",
                        config=Config(signature_version=UNSIGNED, max_pool_connections=32,
                                      retries={"max_attempts": 10, "mode": "adaptive"}))


def row(o: dict) -> dict:
    algos = o.get("ChecksumAlgorithm") or [None]
    return {"key": o["Key"][len(UPSTREAM_PREFIX):], "size": o["Size"],
            "etag": o["ETag"].strip('"'),
            "last_modified": o["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "checksum_algorithm": algos[0]}


def top_level(s3) -> tuple[list[str], list[dict]]:
    """The year folders and the files directly under the prefix."""
    resp = s3.list_objects_v2(Bucket=UPSTREAM_BUCKET, Prefix=UPSTREAM_PREFIX, Delimiter="/")
    if resp.get("IsTruncated"):
        raise SystemExit("top-level listing is truncated; expected a handful of entries")
    folders = [p["Prefix"][len(UPSTREAM_PREFIX):].rstrip("/") for p in resp.get("CommonPrefixes", [])]
    return sorted(folders), [row(o) for o in resp.get("Contents", [])]


def list_year(s3, year: str) -> list[dict]:
    rows = []
    for page in s3.get_paginator("list_objects_v2").paginate(
            Bucket=UPSTREAM_BUCKET, Prefix=f"{UPSTREAM_PREFIX}{year}/"):
        rows.extend(row(o) for o in page.get("Contents", []))
    return rows


def list_all(years: list[str] | None = None) -> list[dict]:
    s3 = client()
    folders, rows = top_level(s3)
    wanted = [f for f in folders if f.isdigit() and (years is None or f in years)]
    with cf.ThreadPoolExecutor(10) as ex:
        for part in ex.map(lambda y: list_year(s3, y), wanted):
            rows.extend(part)
    return sorted(rows, key=lambda r: r["key"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--years", help="comma-separated year folders to list")
    args = ap.parse_args(argv)
    rows = list_all(args.years.split(",") if args.years else None)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.parquet")
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), tmp)
    tmp.replace(out)
    print(f"{len(rows)} objects, {sum(r['size'] for r in rows) / 1e12:.1f} TB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
