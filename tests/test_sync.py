#!/usr/bin/env python3
"""Offline tests of the change detection in tools/sync.py.

Small probe and listing fixtures and a stubbed rebuild, no network.
Run: .venv/bin/python tests/test_sync.py   (needs pyarrow)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import sync  # noqa: E402

REAL_CHECK = sync.require_current_checkout
SKIP = object()  # run_main(published=SKIP): the checkout is taken as current

A = "2024/10N/xaaa-0000000000-0000000000"
B = "2024/33S/xbbb-0000008192-0000000000"
BASE = [(A + ".tiff", 10, "e1-3"), (A + ".vrt", 1, "v1"), (B + ".tiff", 20, "e2"),
        ("aef_index.parquet", 5, "i1")]
PROBE = {"folders": ["2024"], "files": {"aef_index.parquet": [5, "i1"]}}
failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


def write_listing(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(
        [{"key": k, "size": s, "etag": e, "last_modified": "2026-01-01T00:00:00Z",
          "checksum_algorithm": "CRC64NVME"} for k, s, e in rows]), path)


def run_main(tmp: Path, old, new, argv=(), probe_old=PROBE, probe_new=PROBE, published=SKIP):
    listing, previous = tmp / "listing.parquet", tmp / "previous.parquet"
    out = tmp / "gh-output"
    out.write_text("")
    steps = []

    def fake_run(script, *args):
        steps.append((script, args))
        if script == "listing.py":
            write_listing(listing, new)

    def fake_previous():
        if old is None:
            return False
        write_listing(previous, old)
        return True

    sync.run, sync.fetch_previous = fake_run, fake_previous
    sync.probe = lambda: json.loads(json.dumps(probe_new))
    sync.previous_probe = lambda: None if probe_old is None else json.loads(json.dumps(probe_old))
    sync.fetch_checksums = lambda: False
    if published is SKIP:
        sync.require_current_checkout = lambda *a: None
        sync.fetch_published_collection = lambda: {"assets": {}}
    else:
        sync.require_current_checkout = REAL_CHECK
        sync.fetch_published_collection = lambda: published
    sync.LISTING, sync.PREVIOUS = listing, previous
    sync.DIFF, sync.PROBE = tmp / "sync" / "diff.json", tmp / "sync" / "upstream.json"
    sync.CHECKSUMS = tmp / "checksums.parquet"
    # never the repository's own tree: rebuild() moves overviews aside
    sync.COLL, sync.WORK = tmp / "coll", tmp / "work"
    os.environ["GITHUB_OUTPUT"] = str(out)
    sys.argv = ["sync.py", *argv]
    rc = sync.main()
    diff = tmp / "sync" / "diff.json"
    report = json.loads(diff.read_text()) if diff.exists() else None
    if diff.exists():
        diff.unlink()
    return rc, [s for s, _ in steps], steps, out.read_text(), report


with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    rc, names, _, out, report = run_main(tmp, BASE, BASE)
    check(rc == 0 and "changed=false" in out and "state=false" in out,
          "an unchanged probe reports changed=false and no state to write")
    check(names == [] and report is None, f"an unchanged probe lists nothing: {names}")
    check(json.loads((tmp / "sync" / "upstream.json").read_text()) == PROBE,
          "the probe is saved for publish_state.py")

    rc, names, _, out, report = run_main(tmp, BASE, BASE, ["--full"])
    check(names == ["listing.py"] and "changed=false" in out and "state=true" in out,
          f"--full lists every year and rebuilds nothing when nothing moved: {names}")

    manifest = {"folders": ["2024"], "files": {"aef_index.parquet": [5, "i1"], "manifest.txt": [1, "m2"]}}
    rc, names, _, out, report = run_main(tmp, BASE, BASE, probe_new=manifest)
    check(names == ["listing.py"] and "changed=false" in out and "state=true" in out,
          f"a regenerated manifest with the same files records the probe only: {names}")

    moved = {"folders": ["2024"], "files": {"aef_index.parquet": [5, "i2"]}}
    rc, names, _, out, report = run_main(tmp, BASE, BASE, probe_new=moved)
    check("changed=true" in out and "build_items.py" in names and "assemble.py" in names
          and "make_overview.py" not in names,
          f"a changed publisher index alone rebuilds the items, no overview: {names}")

    # a VRT left behind by a withdrawn year keeps no year alive
    orphan = [("2023/10N/xddd-0000000000-0000000000.tiff", 9, "d1"), (A + ".vrt", 1, "v1")]
    rc, names, steps, out, report = run_main(tmp, BASE + orphan[:1], orphan, ["--full"])
    check(report["removed_years"] == [2024] and "make_overview.py" not in names,
          f"a year with only a VRT left is withdrawn: {report}")
    check([a for s_, a in steps if s_ == "make_thumbnail.py"] == [("2023",)],
          "the thumbnail moves to the newest year with COGs")

    # a moved VRT rebuilds items but no overview
    vrt_moved = [BASE[0], (A + ".vrt", 1, "v2")] + BASE[2:]
    rc, names, steps, out, report = run_main(tmp, BASE, vrt_moved, ["--full"])
    check(report["changed"] == 1 and "build_items.py" in names and "make_overview.py" not in names,
          f"a replaced VRT rebuilds the items only: {names}")

    # no probe state, but the listings show a changed index: rebuild the items
    rc, names, _, out, report = run_main(tmp, BASE, BASE[:3] + [("aef_index.parquet", 5, "i9")],
                                         probe_old=None)
    check("changed=true" in out and "build_items.py" in names,
          f"an index change seen in the listings alone rebuilds the items: {names}")

    # matching probes but a changed index in the listings (a probe upload
    # that failed): the full diff still rebuilds the items
    rc, names, _, out, report = run_main(tmp, BASE, BASE[:3] + [("aef_index.parquet", 5, "i7")],
                                         ["--full"])
    check("changed=true" in out and "build_items.py" in names,
          f"a stale probe does not mask an index change in the listings: {names}")

    # an incremental rebuild stops when the checkout is behind the bucket
    coll = tmp / "coll"
    coll.mkdir(parents=True, exist_ok=True)
    (coll / "thumbnail.png").write_bytes(b"png")
    thumb = {"file:checksum": sync.sha256_multihash(coll / "thumbnail.png")}
    two = [("2023/10N/xddd-0000000000-0000000000.tiff", 9, "d1")] + BASE

    def local(assets):
        (coll / "collection.json").write_text(json.dumps({"assets": assets}))

    last_steps = []

    def attempt(published, new=None):
        try:
            last_steps[:] = run_main(tmp, two, new or [two[0], (A + ".tiff", 10, "e9-3")] + BASE[1:],
                     ["--full"], published=published)[2]
        except SystemExit as exc:
            return str(exc)
        return None

    local({"overview-2023": {"file:checksum": "a"}, "overview-2024": {"file:checksum": "x"},
           "thumbnail": thumb})
    pub = {"assets": {"overview-2023": {"file:checksum": "a"}, "overview-2024": {"file:checksum": "y"},
                      "thumbnail": thumb}}
    check(attempt(pub) is None, "a current checkout rebuilds 2024 and keeps 2023")
    stale = dict(pub, assets=dict(pub["assets"], **{"overview-2023": {"file:checksum": "b"}}))
    err = attempt(stale)
    check(err is not None and "overview-2023" in err and "git pull" in err,
          f"an untouched overview that differs from the bucket stops the sync: {err}")
    roles = dict(pub, assets=dict(pub["assets"], **{"overview-2023": {
        "file:checksum": "a", "roles": ["overview"], "start_datetime": "x"}}))
    check(attempt(roles) is None, "roles and dates that assemble.py regenerates do not count")
    check(attempt(None) is None, "no published collection: no stop")
    built = [a[0] for s_, a in last_steps if s_ == "make_overview.py"]
    check(sorted(built) == ["2023", "2024"], f"... and every overview is rebuilt: {built}")
    newthumb = dict(pub, assets=dict(pub["assets"], thumbnail={"file:checksum": "1220beef"}))
    err = attempt(newthumb, new=[(two[0][0], 9, "d2")] + BASE)  # 2023 only: no thumbnail render
    check(err is not None and "thumbnail" in err, f"a stale local thumbnail stops the sync: {err}")

    # a full diff with nothing moved still rebuilds when the catalog is not published
    rc, names, steps, out, report = run_main(tmp, two, two, ["--full"], published=None)
    check("changed=true" in out and sorted(a[0] for s_, a in steps if s_ == "make_overview.py")
          == ["2023", "2024"], f"a missing published collection triggers a full rebuild: {names}")

    # an incremental rebuild sets aside overviews of the years it does not rebuild
    ov = tmp / "coll" / "overviews"
    ov.mkdir(parents=True, exist_ok=True)
    (ov / "aef-2023-overview.tif").write_text("old")
    run_main(tmp, BASE, [(A + ".tiff", 10, "e9-3")] + BASE[1:], ["--full"])
    check(not (ov / "aef-2023-overview.tif").exists()
          and (tmp / "work" / "sync" / "set-aside-overviews" / "aef-2023-overview.tif").exists(),
          "a stale overview of a year not rebuilt is moved out of the tree")

    rc, names, _, out, report = run_main(tmp, BASE, BASE, ["--force"])
    check("changed=true" in out and "assemble.py" in names, "--force rebuilds")
    check("make_overview.py" not in names, "--force with nothing changed builds no overview")

    c = "2026/10N/xccc-0000000000-0000000000"
    new_year = BASE + [(c + ".tiff", 11, "f1"), (c + ".vrt", 1, "f2")]
    probe26 = {"folders": ["2024", "2026"], "files": {"aef_index.parquet": [6, "i3"]}}
    rc, names, steps, out, report = run_main(tmp, BASE, new_year, probe_new=probe26)
    check(report["new_years"] == [2026] and report["added"] == 2, f"new year detected: {report}")
    check("changed=true" in out and "years=2026" in out, f"outputs: {out!r}")
    overviews = [a for s, a in steps if s == "make_overview.py"]
    check(len(overviews) == 1 and overviews[0][0] == "2026", f"one overview for 2026: {overviews}")
    check([a for s_, a in steps if s_ == "make_thumbnail.py"] == [("2026",)],
          "a new newest year re-renders the thumbnail from that year")
    order = [n for n in names if n != "make_overview.py"]
    check(order == ["listing.py", "checksums.py", "fetch_index.py", "build_items.py",
                    "make_coverage.py", "make_thumbnail.py", "assemble.py"], f"step order: {order}")
    check(names.index("make_overview.py") < names.index("make_thumbnail.py"),
          "the overview is built before the thumbnail renders it")

    replaced = [(A + ".tiff", 10, "e9-3")] + BASE[1:]
    rc, names, steps, out, report = run_main(tmp, BASE, replaced, ["--full"])
    check(report["changed"] == 1 and report["years"] == [2024], f"replaced COG: {report}")
    check("make_thumbnail.py" in names, "a change in the newest year re-renders the thumbnail")

    rc, names, steps, out, report = run_main(tmp, BASE, BASE + [("manifest.txt", 1, "m")],
                                             ["--full"])
    check(report["added"] == 0 and "changed=false" in out,
          f"top-level files are not items: {report}")

    older = [("2023/10N/xddd-0000000000-0000000000.tiff", 9, "d1")]
    rc, names, steps, out, report = run_main(tmp, older + BASE, older, ["--full"])
    check(report["removed_years"] == [2024] and report["years"] == [],
          f"a withdrawn year is reported: {report}")
    thumbs = [a for s_, a in steps if s_ == "make_thumbnail.py"]
    check(thumbs == [("2023",)] and "make_overview.py" not in names,
          f"a withdrawn newest year re-renders the thumbnail from 2023: {thumbs}")

    rc, names, steps, out, report = run_main(tmp, None, BASE, probe_old=None)
    check("changed=true" in out and report["added"] == 3, f"no state yet: everything is new {report}")

    # a fresh checkout has no work/: it must exist before listing.py writes
    nested = tmp / "fresh" / "work" / "listing.parquet"
    seen = []

    def strict_run(script, *args):
        if script == "listing.py":
            seen.append(nested.parent.is_dir())
            write_listing(nested, BASE)

    sync.run, sync.LISTING = strict_run, nested
    sync.main()
    check(seen == [True], "work/ is created before listing.py runs")

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: sync tests passed")
