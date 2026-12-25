#!/usr/bin/env python3
"""Offline tests of tools/publish_state.py with a fake S3 client.

The state is three objects under <write_prefix>/sync/. The checksum table must
be uploaded before the listing and the probe last, a dry run uploads nothing,
and a failed checksum upload must leave the listing and the probe unwritten,
or the next sync would skip files it has no checksum for. --probe-only writes
the probe alone.

Run: python3 tests/test_publish_state.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import publish  # noqa: E402
import publish_state  # noqa: E402

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


class FakeClient:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    def upload_file(self, local, bucket, key, ExtraArgs=None):
        if self.fail_on and key.endswith(self.fail_on):
            raise RuntimeError("upload failed")
        self.calls.append((bucket, key))


def run(argv, client):
    publish.aws_session = lambda config: object()
    publish.s3_client = lambda session, config: client
    sys.argv = ["publish_state.py", *argv]
    try:
        return publish_state.main()
    except RuntimeError:
        return "raised"


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    publish_state.LISTING, publish_state.CHECKSUMS = tmp / "listing.parquet", tmp / "checksums.parquet"
    publish_state.PROBE = tmp / "upstream.json"
    publish_state.PROBE.write_bytes(b"{}")
    publish_state.LISTING.write_bytes(b"l")
    publish_state.CHECKSUMS.write_bytes(b"c")

    client = FakeClient()
    check(run([], client) == 0 and client.calls == [], "a dry run uploads nothing")

    client = FakeClient()
    run(["--confirm"], client)
    keys = [k for _, k in client.calls]
    check(keys == ["portolan-mirrors/alphaearth-embeddings/sync/checksums.parquet",
                   "portolan-mirrors/alphaearth-embeddings/sync/listing.parquet",
                   "portolan-mirrors/alphaearth-embeddings/sync/upstream.json"],
          f"checksums first, then the listing, then the probe, under sync/: {keys}")

    client = FakeClient()
    run(["--confirm", "--probe-only"], client)
    check([k for _, k in client.calls] == ["portolan-mirrors/alphaearth-embeddings/sync/upstream.json"],
          f"--probe-only writes the probe alone: {client.calls}")
    check({b for b, _ in client.calls} == {"us-west-2.opendata.source.coop"},
          "the state goes to the configured bucket")

    client = FakeClient()
    run(["--confirm", "--via-proxy"], client)
    check([b for b, _ in client.calls] == ["portolan-mirrors"] * 3
          and client.calls[0][1] == "alphaearth-embeddings/sync/checksums.parquet",
          f"--via-proxy addresses the gateway bucket: {client.calls}")

    client = FakeClient(fail_on="checksums.parquet")
    check(run(["--confirm"], client) == "raised" and client.calls == [],
          "a failed checksum upload leaves the listing and the probe unwritten")

    publish_state.CHECKSUMS.unlink()
    client = FakeClient()
    try:
        run(["--confirm"], client)
        check(False, "a missing state file stops the upload")
    except SystemExit:
        check(client.calls == [], "nothing uploaded when a state file is missing")

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: publish_state tests passed")
