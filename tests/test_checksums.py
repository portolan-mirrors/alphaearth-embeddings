#!/usr/bin/env python3
"""Offline tests of tools/checksums.py with a fake S3 client.

Checks the md5 and crc64-nvme multihashes, that only multipart objects are
asked for, that unchanged entries are reused without a request, that a
same-size object with a new ETag is asked again, and that a HEAD with a
different size or no full-object CRC64NVME fails.

Run: .venv/bin/python tests/test_checksums.py   (needs pyarrow)
"""
from __future__ import annotations

import base64
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import checksums  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from multihash_decode import decode  # noqa: E402

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


CRC = bytes(range(8))


class FakeS3:
    def __init__(self, size=100, ctype="FULL_OBJECT", crc=CRC):
        self.heads, self.size, self.ctype, self.crc = [], size, ctype, crc

    def head_object(self, Bucket, Key, ChecksumMode, IfMatch):
        self.heads.append(Key)
        resp = {"ContentLength": self.size, "ChecksumType": self.ctype}
        if self.crc is not None:
            resp["ChecksumCRC64NVME"] = base64.b64encode(self.crc).decode()
        return resp


def listing(path, rows):
    pq.write_table(pa.Table.from_pylist(
        [{"key": k, "size": s, "etag": e, "last_modified": "2026-01-01T00:00:00Z",
          "checksum_algorithm": "CRC64NVME"} for k, s, e in rows]), path)


MD5 = "0123456789abcdef0123456789abcdef"
ROWS = [("2024/10N/xa-0000000000-0000000000.tiff", 100, "c55469620f5d0f679cb3200175f0c3e8-27"),
        ("2024/10N/xa-0000000000-0000000000.vrt", 7, MD5),
        ("aef_index.parquet", 5, MD5)]

check(checksums.md5_multihash(MD5) == "d50110" + MD5, "md5 multihash is d5 01 10 + digest")
check(decode(checksums.md5_multihash(MD5)) == (0xD5, bytes.fromhex(MD5)), "the md5 multihash decodes")
mh = checksums.crc64nvme_multihash(base64.b64encode(CRC).decode())
check(mh == "e50208" + CRC.hex() and decode(mh) == (0x0165, CRC), f"crc64-nvme multihash: {mh}")
try:
    checksums.md5_multihash("abc-2")
    check(False, "a multipart ETag is not an md5")
except ValueError:
    pass

with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    lp, cp = tmp / "listing.parquet", tmp / "checksums.parquet"
    listing(lp, ROWS)
    fake = FakeS3()
    checksums.client = lambda: fake
    check(checksums.main([str(lp), str(cp)]) == 0, "first run succeeds")
    got = {r["key"]: r["checksum"] for r in pq.read_table(cp).to_pylist()}
    check(fake.heads == ["tge-labs/aef/v1/annual/" + ROWS[0][0]], f"only the multipart COG is asked: {fake.heads}")
    check(set(got) == {ROWS[0][0], ROWS[1][0]}, f"top-level files are skipped: {sorted(got)}")
    check(got[ROWS[1][0]] == "d50110" + MD5 and got[ROWS[0][0]] == "e50208" + CRC.hex(), f"values: {got}")

    fake = FakeS3()
    checksums.client = lambda: fake
    checksums.main([str(lp), str(cp)])
    check(fake.heads == [], "an unchanged listing asks nothing")

    listing(lp, [(ROWS[0][0], 100, "ffff-27")] + ROWS[1:])
    fake = FakeS3()
    checksums.client = lambda: fake
    checksums.main([str(lp), str(cp)])
    check(len(fake.heads) == 1, "a same-size object with a new ETag is asked again")

    for bad, why in ((FakeS3(size=99), "a size mismatch"), (FakeS3(ctype="COMPOSITE"), "a composite checksum"),
                     (FakeS3(crc=None), "a missing CRC64NVME")):
        listing(lp, [(ROWS[0][0], 100, "eeee-27")])
        checksums.client = lambda: bad
        try:
            checksums.main([str(lp), str(cp)])
            check(False, f"{why} fails the run")
        except SystemExit:
            pass

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: checksums tests passed")
