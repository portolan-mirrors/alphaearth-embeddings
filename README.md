# AlphaEarth Foundations Satellite Embedding: Portolan mirror

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/catalog.json) · [Source repository](https://github.com/portolan-mirrors/alphaearth-embeddings) · [Report a problem](https://github.com/portolan-mirrors/alphaearth-embeddings/issues) · [Hosting repository](https://source.coop/portolan-mirrors/alphaearth-embeddings)

The metadata of a git-backed [Portolan](https://www.portolan-sdi.org/) catalog
of the AlphaEarth Foundations Satellite Embedding dataset (Earth Engine
`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`), produced by Google and Google
DeepMind and licensed CC BY 4.0. It is published to Source Cooperative and
served at <https://data.source.coop/portolan-mirrors/alphaearth-embeddings/catalog.json>.
Tracking issue:
[portolan-data#171](https://github.com/portolan-sdi/portolan-data/issues/171).
Contact: nissim@radiant.earth.

Required attribution, verbatim from Google's Terms of Use:

> The AlphaEarth Foundations Satellite Embedding [dataset](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL) is produced by Google and Google DeepMind.

The COGs (hundreds of terabytes; the collection README has the table) are
never copied. Items link them in place in
[Taylor Geospatial's copy](https://source.coop/tge-labs/aef) on Source
Cooperative of Google's `gs://alphaearth_foundations` bucket
(`s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/`). This mirror
publishes the item JSON, a stac-geoparquet index, a coverage map (PMTiles and
GeoParquet), one global RGB overview COG per year (about 70 MB each), two
styles, a thumbnail and the documentation.

The published documentation is in [catalog/README.md](catalog/README.md) and
[catalog/aef-annual/README.md](catalog/aef-annual/README.md).

## Layout

```text
catalog/
├── catalog.json, README.md, AGENTS.md
└── aef-annual/
    ├── collection.json, README.md, AGENTS.md, thumbnail.png, styles/
    ├── items.parquet                          generated
    ├── coverage.parquet, coverage.pmtiles,
    │   coverage-flags.pmtiles                 generated
    ├── overviews/aef-<year>-overview.tif      generated
    └── <year>/<zone>/<block>/<item>.json      generated, with a catalog.json,
                                               README.md and AGENTS.md per level
```

One collection, because every year is the same product on the same grid. Year
subcatalogs, then UTM zone subcatalogs, then blocks of 4 x 4 COGs keep each
list of items under 20 (PORTO-CORE-078). A block holds at most 16.

## Rebuild

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
env -u AWS_PROFILE .venv/bin/python tools/listing.py work/listing.parquet   # anonymous, about a minute
env -u AWS_PROFILE .venv/bin/python tools/checksums.py work/listing.parquet work/checksums.parquet
.venv/bin/python tools/fetch_index.py                                       # the publisher's aef_index.parquet
.venv/bin/python tools/build_items.py                                       # work/items.ndjson
for y in $(seq 2017 2025); do
  .venv/bin/python tools/make_overview.py $y catalog/aef-annual/overviews/aef-$y-overview.tif
done
.venv/bin/python tools/make_coverage.py                                     # coverage.parquet and .pmtiles
.venv/bin/python tools/make_thumbnail.py                                    # before assemble, which hashes it
.venv/bin/python tools/assemble.py                                          # items.parquet, tree, tracked fields
.venv/bin/python tests/run_all.py                                           # the gates
```

`tools/checksums.py` never reads the COGs. A single-part object's checksum is
the MD5 in its ETag; for a multipart COG it asks S3 for the stored
full-object CRC64NVME, one HEAD request each (about 6 minutes for all of them
with 16 workers).
Given an existing table it asks only about new or replaced objects.
`make_overview.py` reads three bands of each COG's 1/64 internal overview
(about 10 minutes a year with 48 workers). GDAL (`gdal_translate`, `gdalwarp`)
and tippecanoe must be on `PATH`. The gates also need `rashid`
(`pip install 'rashid>=0.5.2,<0.6.0'`) and `stac-node-validator`
(`npm install --global stac-node-validator@2.0.0`).

## How this mirror stays current

`.github/workflows/sync.yml` runs weekly (Tuesday 05:23 UTC), monthly with a
full listing (the 1st, 05:47 UTC) and on demand, with `full`, `force` and
`dry_run` inputs. Only a run on `main` publishes; a manual run from any other
branch is a dry run. No agent or person takes part.

1. **Probe.** `tools/sync.py` makes one anonymous listing request for the top
   of the upstream prefix: the year folders and the size and ETag of
   `aef_index.parquet`, `manifest.txt` and the other index forms. It compares
   them with the state of the last sync,
   `https://data.source.coop/portolan-mirrors/alphaearth-embeddings/sync/upstream.json`.
   No difference: the run stops. Google regenerates the index and the manifest
   when it adds files, and a new year is a new folder.
2. **Full diff**, when the probe moved, on the monthly run, or with `full`:
   it lists every object (about a minute) and compares them on (key,
   size, ETag) with `sync/listing.parquet`. The monthly run catches a file
   replaced in place without a new index. No COG or VRT moved and
   `aef_index.parquet` unchanged: only the probe state is written. A changed
   `aef_index.parquet` alone rebuilds the items, the coverage and the tree
   (it supplies every footprint), but no overview.
3. **Rebuild.** It asks for the checksums of the new and replaced files only
   (reusing `sync/checksums.parquet`), downloads the publisher's index,
   rebuilds the items, the overview of each year that changed, the coverage
   map, the tree and `items.parquet`, and re-renders the thumbnail when the
   newest year changed. A new year needs no code change: its subcatalogs,
   overview asset and the styles' year are all derived from the items.
4. **Publish.** It runs `tests/run_all.py`, publishes the catalog (only files
   whose bytes changed are uploaded), runs the documented queries against the
   bucket, and last writes the new sync state.
5. **Commit.** A second job, without cloud credentials, commits the tracked
   files the rebuild rewrites. A third opens or updates one "Scheduled sync
   failed" issue.

Cadence: Google's catalog page says "Google is committed to ongoing
production of annual Satellite Embedding layers", and it regenerated 2017 in
place (DATASET_VERSION 1.1, 2025-11-17). Weekly catches a new year or a new
index within a week, and the monthly full diff a silent replacement within a
month.

Credentials: the job assumes the org-wide role
`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors` through GitHub
OIDC (`id-token: write`) and writes
`s3://us-west-2.opendata.source.coop/portolan-mirrors/alphaearth-embeddings`. No
repository secret is involved.

`check-docs.yml` runs every documented SQL query against the published index
weekly, and opens an issue when one fails.

What to check when the sync fails:

- **The index and the bucket disagree.** `build_items.py` stops when a COG has
  no index row, or the reverse, for example while Taylor Geospatial is part
  way through copying a new year. Nothing is published, and the next run
  retries.
- **Gates failed.** Nothing was published. Fix the tools and run the workflow
  with `force`.
- **Commit job failed after a publish.** The bucket is ahead of git, and CI's
  `--from-published` diff fails. Rerun the commit job from the run page. It
  also runs when only the final state upload failed.
- **"differ from the published catalog: git pull".** A sync in a checkout
  older than the last publication would republish old overview or thumbnail
  metadata, so it stops. Pull and sync again.
- **The schedule stopped.** GitHub disables a schedule after 60 days with no
  repository activity. Re-enable it in the Actions tab.

## Publishing by hand

Run `tools/sync.py` first (with `--force` to rebuild when nothing moved
upstream): it is the step that writes the probe, `work/sync/upstream.json`,
together with the listing and checksums the build used, so the state
`publish_state.py` uploads always matches the catalog. Chain the uploads so
the state advances only after the catalog is published:

```bash
set -e
env -u AWS_PROFILE .venv/bin/python tools/sync.py --force
eval "$(~/.cargo/bin/source-coop creds --format env)"
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy            # dry run
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy --confirm \
  && env -u AWS_PROFILE .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`publish.py` uploads data and documents first, then styles, then item JSON,
then catalogs and collections one depth at a time, deepest first, and stops
at the first failed phase, so a published catalog never links a file that
failed to upload. Re-running it resumes: unchanged files
are skipped by their ETag, multipart ones included.

It uploads `catalog/` 1:1 and never deletes. The item JSON of a
COG withdrawn upstream therefore stays in the bucket, absent from
`items.parquet` and unreachable from the current root catalog. When a whole
block, zone or year is withdrawn, its old subcatalogs and their README and
AGENTS.md stay too, still linking those items. A withdrawn year also leaves
its `overviews/aef-<year>-overview.tif`, which the published collection no
longer lists.

Delete them by hand, and only from a baseline that is the latest
publication: a checkout at the commit the last successful sync made, with
the tree rebuilt from the published index (`tools/assemble.py
--from-published`), and with the sync workflow disabled in the Actions tab
until the deletion is done, so no publication runs between the comparison
and the deletion. The latest publication must have finished: after the
rebuild, `git diff --exit-code -- catalog/` must be clean, as CI requires.
A diff (for example a new `items.parquet` checksum in `collection.json`)
means a publication stopped part way and the bucket still serves older
catalogs; finish it and pull its commit before deleting anything. A fresh
or older checkout is not a baseline: the year folders are not in git. Then delete every object under the year folders
that has no file at the same path under `catalog/` (obsolete subcatalogs,
their documents and their items alike), and the overview of a year the
published collection no longer lists. Keep the overviews of surviving
years, which a checkout may lack locally.

## License

The catalog metadata in this repository is under the [LICENSE](LICENSE) of the
template. The data is CC BY 4.0, produced by Google and Google DeepMind.
