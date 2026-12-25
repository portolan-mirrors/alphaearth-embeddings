"""Record file:checksum for every upstream COG and VRT without reading the bytes.

The COGs total about 577 TB, so streaming them to hash is out of the question.
Two checksums are available for free instead:

* An object uploaded in one part has an ETag that is the MD5 of its bytes. Its
  multihash is md5 (code 0xd5): "d50110" + the ETag.
* An object uploaded in parts has a compound ETag ("<hex>-<parts>"), which is
  not a digest of the bytes. These objects were all uploaded with S3's
  full-object CRC64NVME checksum, which a HEAD request with checksum mode on
  returns. Its multihash is crc64-nvme (code 0x0165 in the multiformats
  table): "e50208" + the 8 checksum bytes in hex. `aws s3api head-object
  --checksum-mode ENABLED` shows the same value, base64-encoded.

Only multipart objects need a request, and only when the listing shows a new
key, ETag or size. A sync therefore asks only about new or replaced files.

Usage: python tools/checksums.py LISTING.parquet CHECKSUMS.parquet [--workers 16]
CHECKSUMS.parquet is read if present and rewritten in place.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import os
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import UPSTREAM_BUCKET, UPSTREAM_PREFIX  # noqa: E402
from listing import client  # noqa: E402

SCHEMA = pa.schema([("key", pa.string()), ("etag", pa.string()), ("size", pa.int64()),
                    ("checksum", pa.string())])
MD5_PREFIX = "d50110"
CRC64NVME_PREFIX = "e50208"


def is_multipart(etag: str) -> bool:
    return "-" in etag


def md5_multihash(etag: str) -> str:
    if is_multipart(etag) or len(etag) != 32:
        raise ValueError(f"not a single-part MD5 ETag: {etag}")
    return MD5_PREFIX + etag.lower()


def crc64nvme_multihash(b64: str) -> str:
    raw = base64.b64decode(b64)
    if len(raw) != 8:
        raise ValueError(f"CRC64NVME is {len(raw)} bytes, expected 8")
    return CRC64NVME_PREFIX + raw.hex()


def head_checksum(s3, key: str, etag: str, size: int) -> str:
    resp = s3.head_object(Bucket=UPSTREAM_BUCKET, Key=UPSTREAM_PREFIX + key,
                          ChecksumMode="ENABLED", IfMatch=etag)
    if resp["ContentLength"] != size:
        raise SystemExit(f"{key}: HEAD says {resp['ContentLength']} bytes, listing says {size}")
    crc = resp.get("ChecksumCRC64NVME")
    if not crc or resp.get("ChecksumType") != "FULL_OBJECT":
        raise SystemExit(f"{key}: no full-object CRC64NVME checksum ({resp.get('ChecksumType')})")
    return crc64nvme_multihash(crc)


def wanted(key: str) -> bool:
    return key.endswith((".tiff", ".vrt")) and key[:4].isdigit()


def load_table(path: str) -> dict[str, dict]:
    if not os.path.exists(path):
        return {}
    return {r["key"]: r for r in pq.read_table(path).to_pylist()}


def write_table(rows: dict[str, dict], path: str) -> None:
    table = pa.Table.from_pylist(sorted(rows.values(), key=lambda r: r["key"]), schema=SCHEMA)
    tmp = path + ".tmp"
    pq.write_table(table, tmp)
    os.replace(tmp, path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("listing")
    ap.add_argument("checksums")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args(argv)

    listing = [r for r in pq.read_table(args.listing).to_pylist() if wanted(r["key"])]
    known = load_table(args.checksums)
    keep = {r["key"] for r in listing}
    out = {k: v for k, v in known.items() if k in keep}
    todo = []
    for r in listing:
        old = known.get(r["key"])
        if old and old["etag"] == r["etag"] and old["size"] == r["size"]:
            continue
        if is_multipart(r["etag"]):
            todo.append(r)
        else:
            out[r["key"]] = {"key": r["key"], "etag": r["etag"], "size": r["size"],
                             "checksum": md5_multihash(r["etag"])}
    print(f"{len(listing)} files listed, {len(todo)} multipart files to ask for CRC64NVME",
          flush=True)
    s3 = client()
    t0 = time.time()
    with cf.ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(head_checksum, s3, r["key"], r["etag"], r["size"]): r for r in todo}
        for i, fut in enumerate(cf.as_completed(futs), 1):
            r = futs[fut]
            out[r["key"]] = {"key": r["key"], "etag": r["etag"], "size": r["size"],
                             "checksum": fut.result()}
            if i % 5000 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} in {time.time() - t0:.0f} s", flush=True)
                if i % 50000 == 0:
                    write_table(out, args.checksums)
    write_table(out, args.checksums)
    missing = keep - set(out)
    if missing:
        print(f"missing checksums: {sorted(missing)[:5]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
