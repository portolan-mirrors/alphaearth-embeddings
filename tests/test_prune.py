#!/usr/bin/env python3
"""Offline tests of tools/prune.py with a fake S3 client.

Only stale year-tree objects are deleted, only after a confirmed run, and
never while the local tree is unpublished or not whole.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import prune  # noqa: E402

P = "alphaearth-embeddings"
NOW = datetime.now(timezone.utc)
OLD = NOW - timedelta(days=1)
failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


# --- stale_keys ----------------------------------------------------------
local = {f"{P}/aef-annual/2024/10N/w01n16/a.json", f"{P}/aef-annual/2024/10N/w01n16/catalog.json",
         f"{P}/aef-annual/collection.json"}
remote = local | {f"{P}/aef-annual/2024/10N/n45w124/a.json",         # renamed block: stale
                  f"{P}/aef-annual/items.parquet",                    # collection asset: kept
                  f"{P}/aef-annual/overviews/aef-2016-overview.tif",  # not a year folder: kept
                  f"{P}/sync/listing.parquet",                        # sync state: kept
                  "other/aef-annual/2024/x.json"}                     # another prefix: kept
check(prune.stale_keys(local, remote, P) == [f"{P}/aef-annual/2024/10N/n45w124/a.json"],
      "only year-tree objects without a local file are stale")


# --- main ----------------------------------------------------------------
def write(path: Path, doc) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc) if not isinstance(doc, str) else doc)
    return path


def tree(root: Path) -> dict[str, Path]:
    cat = root / "catalog"
    files = {
        "catalog.json": write(cat / "catalog.json", {"links": [
            {"rel": "child", "href": "./aef-annual/collection.json"}]}),
        "aef-annual/collection.json": write(cat / "aef-annual" / "collection.json", {"links": [
            {"rel": "child", "href": "./2024/catalog.json"}]}),
        "aef-annual/2024/catalog.json": write(cat / "aef-annual" / "2024" / "catalog.json", {"links": [
            {"rel": "item", "href": "./a.json"}, {"rel": "describedby", "href": "./README.md"},
            {"rel": "root", "href": "../../catalog.json"},
            {"rel": "license", "href": "https://creativecommons.org/licenses/by/4.0/"}]}),
        "aef-annual/2024/README.md": write(cat / "aef-annual" / "2024" / "README.md", "# 2024"),
        "aef-annual/2024/a.json": write(cat / "aef-annual" / "2024" / "a.json", {"links": []}),
    }
    return files


class FakeClient:
    def __init__(self, objects: dict[str, str], page: int = 2, errors=(), recent=()):
        self.objects, self.page, self.errors = objects, page, set(errors)
        self.recent = set(recent)
        self.deleted: list[str] = []
        self.calls = 0

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        client = self

        class Pager:
            def paginate(self, Bucket, Prefix):
                keys = sorted(k for k in client.objects if k.startswith(Prefix))
                for i in range(0, len(keys), client.page):
                    yield {"Contents": [{"Key": k, "ETag": f'"{client.objects[k]}"',
                                         "LastModified": NOW if k in client.recent else OLD}
                                        for k in keys[i:i + client.page]]}
        return Pager()

    def delete_objects(self, Bucket, Delete):
        self.calls += 1
        keys = [o["Key"] for o in Delete["Objects"]]
        self.deleted += [k for k in keys if k not in self.errors]
        return {"Errors": [{"Key": k, "Code": "AccessDenied", "Message": "no"}
                           for k in keys if k in self.errors]}


def published(files: dict[str, Path]) -> dict[str, str]:
    return {f"{P}/{rel}": hashlib.md5(p.read_bytes()).hexdigest() for rel, p in files.items()}  # noqa: S324


def run(root: Path, client: FakeClient, argv: list[str]) -> int:
    prune.ROOT = root
    prune.load_config = lambda: {"write_prefix": f"s3://bucket/{P}", "publish_dir": "catalog"}
    prune.aws_session = lambda config: None
    prune.s3_client = lambda session, config: client
    sys.argv = ["prune.py", *argv]
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return prune.main()


STALE = [f"{P}/aef-annual/2024/old/{i}.json" for i in range(5)]

with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    files = tree(root)
    objects = published(files) | {k: "x" for k in STALE} | {f"{P}/aef-annual/items.parquet": "y"}

    client = FakeClient(dict(objects))
    check(run(root, client, []) == 0 and client.deleted == [] and client.calls == 0,
          "a dry run deletes nothing")

    prune.BATCH = 2
    client = FakeClient(dict(objects))
    check(run(root, client, ["--confirm"]) == 0 and sorted(client.deleted) == sorted(STALE),
          f"a confirmed run deletes exactly the stale keys: {client.deleted}")
    check(client.calls == 3, f"deletions are batched across pages: {client.calls} calls")

    client = FakeClient(dict(objects), recent=[STALE[0]])
    check(run(root, client, ["--confirm"]) == 0 and sorted(client.deleted) == sorted(STALE[1:]),
          f"a stale object written in the last hours is kept: {client.deleted}")

    client = FakeClient(dict(objects), errors=[STALE[1]])
    check(run(root, client, ["--confirm"]) == 1, "a failed deletion is a nonzero result")

    # a local catalog that differs from the published one: nothing is deleted
    behind = dict(objects, **{f"{P}/aef-annual/2024/catalog.json": "0" * 32})
    client = FakeClient(behind)
    check(run(root, client, ["--confirm"]) == 1 and client.calls == 0,
          "an unpublished local catalog stops the prune")

    # a local item that is not in the bucket: nothing is deleted
    client = FakeClient({k: v for k, v in objects.items() if not k.endswith("/2024/a.json")})
    check(run(root, client, ["--confirm"]) == 1 and client.calls == 0,
          "an unpublished local item stops the prune")

    # a missing README linked by a catalog: nothing is deleted
    files["aef-annual/2024/README.md"].unlink()
    client = FakeClient(dict(objects))
    check(run(root, client, ["--confirm"]) == 1 and client.calls == 0,
          "a catalog's missing README stops the prune")
    write(files["aef-annual/2024/README.md"], "# 2024")

    # a half-written tree (a linked year missing locally): nothing is deleted
    files["aef-annual/2024/a.json"].unlink()
    client = FakeClient(dict(objects))
    check(run(root, client, ["--confirm"]) == 1 and client.calls == 0,
          "a local tree with a broken link stops the prune")

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: prune tests passed")
