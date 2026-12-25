# AlphaEarth Foundations Satellite Embedding

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/catalog.json) · [Source repository](https://github.com/portolan-mirrors/alphaearth-embeddings) · [Report a problem](https://github.com/portolan-mirrors/alphaearth-embeddings/issues) · [Hosting repository](https://source.coop/portolan-mirrors/alphaearth-embeddings)

A Portolan mirror of the
[AlphaEarth Foundations Satellite Embedding dataset](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL)
(Earth Engine `GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`) from Google and Google
DeepMind: global, annual, 64-dimension embeddings at 10 m, one layer per year
from 2017. The dataset is licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with this required
attribution:

> The AlphaEarth Foundations Satellite Embedding [dataset](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL) is produced by Google and Google DeepMind.

The COGs stay in [Taylor Geospatial's copy](https://source.coop/tge-labs/aef)
on Source Cooperative of Google's `gs://alphaearth_foundations` bucket. This
catalog adds what that copy lacks: one STAC item per COG with its size and
checksum, a stac-geoparquet index, a coverage map, a global RGB overview per
year and documentation. A scheduled job adds new years and files when they
appear upstream.

Read the [agent guide](AGENTS.md) before querying.

## Contents

| Collection | What it holds | Docs |
|---|---|---|
| [AlphaEarth Foundations Satellite Embedding V1, annual](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/collection.json) | One item per COG, grouped by year, UTM zone and 4 x 4 block, with the item index, the coverage map and the yearly overviews | [README](aef-annual/README.md) · [AGENTS](aef-annual/AGENTS.md) |

## Maintainer

This mirror is maintained by Portolan Mirrors (nissim@radiant.earth). Report a
problem with the mirror in the
[issue tracker](https://github.com/portolan-mirrors/alphaearth-embeddings/issues).
Questions about the data itself go to Google Earth Engine; questions about the
Source Cooperative copy go to [Taylor Geospatial](https://source.coop/tge-labs).
