# AlphaEarth Foundations Satellite Embedding: git-backed Portolan mirror

Read [README.md](README.md) first: it holds the layout, the rebuild, the sync
and the publishing steps. This file lists the rules for changing the repository.

## What is tracked and what is generated

| Path | Tracked | Published | Made by |
|---|---|---|---|
| `catalog/catalog.json` | yes | yes | hand-written; `tools/assemble.py` owns `updated` and the navigation links |
| `catalog/README.md`, `catalog/AGENTS.md`, `catalog/aef-annual/AGENTS.md` | yes | yes | hand-written |
| `catalog/aef-annual/collection.json` | yes | yes | hand-written; `tools/assemble.py` owns `extent`, `summaries`, `updated`, `aef:source_updated`, the year `child` links, the `items` and `overview-<year>` assets, the file metadata of the other local assets and the navigation links |
| `catalog/aef-annual/README.md` | yes | yes | hand-written, except the table between the `assemble:years` markers |
| `catalog/aef-annual/styles/*.json` | yes | yes | hand-written; `tools/assemble.py` owns the overview URL and the name |
| `catalog/aef-annual/thumbnail.png` | yes | yes | `tools/make_thumbnail.py` |
| `catalog/_assets/icon.png` | yes | yes | `tools/make_icon.py` |
| `catalog/aef-annual/<year>/...` | no (ignored) | yes | `tools/assemble.py` |
| `catalog/aef-annual/items.parquet` | no | yes | `tools/assemble.py` |
| `catalog/aef-annual/overviews/*.tif` | no | yes | `tools/make_overview.py` |
| `catalog/aef-annual/coverage.parquet`, `coverage.pmtiles` | no | yes | `tools/make_coverage.py` |
| `work/` | no | no | `tools/listing.py`, `checksums.py`, `fetch_index.py`, `build_items.py`, `sync.py` |

Never commit item JSON, Parquet or COG files. Edit the tools, not their output.

## Rules

- **The publish boundary.** `catalog/` is the published catalog, and nothing
  outside it is published. `tools/publish_state.py` writes only the three sync
  state files under `sync/`. `tools/prune.py` deletes only objects under the
  year folders that the local tree no longer has.
- **Imagery stays upstream.** Do not copy the COGs. The overviews are derived
  from their internal overviews, and the checksums come from S3 metadata.
- **Every claim in a `catalog/**/AGENTS.md` or README is quoted from a source
  or measured from the data.** Counts that change at each sync live in the
  generated table or in a query, not in prose.
- **The conformance allow-list** (`ACCEPTED` in `tests/test_conformance.py`)
  stays empty unless `docs/conformance.md` has a row for the entry.
- **Gates.** Run `python3 tests/run_all.py` before each commit. CI runs it with
  `CI_LIGHT=1` after rebuilding the tree from the published `items.parquet`.
- **Publishing** is by CI on each sync, or by hand with `--via-proxy` (README).
  `tools/publish.py` is the only upload path for the catalog; do not use
  `portolan push`.
- Use conventional commits.
