# AlphaEarth Foundations Satellite Embedding V1, annual

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/collection.json) · [Source repository](https://github.com/portolan-mirrors/alphaearth-embeddings) · [Report a problem](https://github.com/portolan-mirrors/alphaearth-embeddings/issues) · [Hosting repository](https://source.coop/portolan-mirrors/alphaearth-embeddings)

The AlphaEarth Foundations Satellite Embedding dataset is a global layer of
learned embeddings at 10 m, one layer per calendar year from 2017. Google's
catalog page describes each pixel as "a 64-dimensional representation, or
embedding vector, that encodes temporal trajectories of surface conditions at
and around that pixel as measured by various Earth observation instruments and
datasets, over a single calendar year". The vectors are unit length and "the
embedding space is also consistent across years", so a dot product compares two
places or two years. Users classify land cover, map change or find similar
places with few labels.

Each item in this collection is one COG of 8192 x 8192 pixels and 64 bands, in
the UTM zone of the Earth Engine image it was cut from. The item links the COG
in place; nothing here copies the pixels.

## Uses

Google's catalog page: "Because representations are learned across many
sensors and images, embedding representations generally overcome common issues
such as clouds, scan lines, sensor artifacts, or missing data, providing
seamless analysis-ready features that can be directly substituted for other
Earth Observation image sources in classification, regression, and change
detection analyses." It adds that the embeddings "are distributed across the
unit sphere, making them well-suited for use with clustering algorithms and
tree-based classifiers", that "embeddings from different years can be used for
condition change detection by considering the dot product or angle between two
embedding vectors", and that they "can be aggregated to produce embeddings at
coarser spatial resolutions".

## Not suited for

- **Reading one band as a variable.** No axis has a physical meaning; Google:
  the bands "are not independently interpretable".
- **Dates within a year.** Each layer summarizes a whole calendar year; it
  cannot place an event in a month.
- **Years before 2017.** The series starts in 2017.
- **Analysis on the overview COGs.** They hold three of 64 axes, stretched to
  bytes, for display.

## Known biases

- Google's catalog page: "Coverage at the poles is limited by satellite orbits
  and instrument coverage." The dataset "covers terrestrial land surfaces and
  shallow waters, including intertidal and reef zones, inland waterways, and
  coastal waterways"; open ocean is masked.
- Google: "While some large scale swath and data availability artifacts
  remain, these typically represent minor vector offsets and generally do not
  significantly affect downstream processing or results."
- Coverage of Antarctica differs between years: fewer COGs lie wholly south
  of 60° S before 2023 than from 2023 on, and the overviews before 2023 show
  less of the continent. Count them per year:

```sql
SELECT year, count(*) FILTER (WHERE bbox.ymax < -60) AS cogs_south_of_60s
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
GROUP BY year ORDER BY year;
```

<!-- claim check: fewer COGs wholly south of 60° S before 2023 than from 2023 on
SELECT 1 FROM (
  SELECT max(n) FILTER (WHERE year < 2023) AS before, min(n) FILTER (WHERE year >= 2023) AS since
  FROM (SELECT year, count(*) FILTER (WHERE bbox.ymax < -60) AS n
        FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
        GROUP BY year))
WHERE before >= since
-->

## License and attribution

The dataset is licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Google's Terms of Use require this attribution text, quoted verbatim:

> The AlphaEarth Foundations Satellite Embedding [dataset](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL) is produced by Google and Google DeepMind.

Cite the model paper: Brown, C. F., Kazmierski, M. R., Pasquarella, V. J., et
al. (2025). AlphaEarth Foundations: An embedding field model for accurate and
efficient global mapping from sparse label data.
[arXiv:2507.22291](https://doi.org/10.48550/arXiv.2507.22291).

## Provenance

| Role | Who | Where |
|---|---|---|
| Producer and licensor | Google DeepMind (the AlphaEarth Foundations model, v2.1) and Google Earth Engine | Earth Engine image collection [`GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL`](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL) |
| Publisher of the COGs | Google | `gs://alphaearth_foundations/satellite_embedding/v1/annual/`, documented in the [GCS README](https://developers.google.com/earth-engine/guides/aef_on_gcs_readme) |
| Host of the copy these items link | [Taylor Geospatial](https://source.coop/tge-labs) (Source Cooperative account `tge-labs`) | [source.coop/tge-labs/aef](https://source.coop/tge-labs/aef), objects in `s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/` |
| This catalog | Portolan Mirrors, nissim@radiant.earth | [source.coop/portolan-mirrors/alphaearth-embeddings](https://source.coop/portolan-mirrors/alphaearth-embeddings) |

Taylor Geospatial's README says its copy holds the COGs "that together contain
the AlphaEarth Foundations annual Satellite Embedding dataset" and that "this
copy is not officially supported by Google". It keeps Google's folder layout,
file names, `aef_index.parquet` and `manifest.txt`, and adds a `.vrt` beside
each COG (below). This catalog links Taylor Geospatial's copy because Source
Cooperative serves it with anonymous HTTPS and S3 reads at no cost to the
reader. Google's catalog page says its own bucket is set up as "provider
pays" as of July 2026; the file names are the same there.

The EE catalog notes that "as of 2025-11-17, embedding layers have
DATASET_VERSION 1.1", which "includes a regenerated 2017 layer that
incorporates additional Sentinel-1 acquisitions". In Taylor Geospatial's copy
the 2017 and 2025 COGs are dated March 2026 and the other years November 2025
(the `updated` field of each item is the object's LastModified).

## Years

<!-- assemble:years:begin -->
| Year | COGs | COG size (TB) | Subcatalog |
|---|---:|---:|---|
| 2017 | 33,148 | 64.3 | [2017](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2017/catalog.json) |
| 2018 | 33,291 | 64.2 | [2018](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2018/catalog.json) |
| 2019 | 33,385 | 64.1 | [2019](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2019/catalog.json) |
| 2020 | 33,206 | 64.0 | [2020](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2020/catalog.json) |
| 2021 | 33,281 | 63.9 | [2021](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2021/catalog.json) |
| 2022 | 33,700 | 63.1 | [2022](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2022/catalog.json) |
| 2023 | 34,151 | 63.8 | [2023](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2023/catalog.json) |
| 2024 | 34,149 | 63.9 | [2024](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2024/catalog.json) |
| 2025 | 34,155 | 65.3 | [2025](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/2025/catalog.json) |
| **All** | **302,466** | **576.6** | |
<!-- assemble:years:end -->

## Layout

`<year>/<UTM zone>/<block>/<item>.json`. The COGs of a zone sit on a regular
81,920 m grid anchored at the zone's central meridian and the equator, so
each zone is split into blocks of 4 x 4 grid cells (327.68 km). A block is
named by its place in that grid: `e01n14` is the first block column east of
the central meridian and the 14th block row north of the equator, `w02s03`
the second column west and the third row south. Each zone's README lists its
blocks with their extent in degrees. A block holds at most 16 items. Use `items.parquet` rather
than walking the tree.

An item id is `<year>-<zone>-<Earth Engine image>-<row offset>-<column offset>`,
from the file name. Google's README explains: "The base filename ... serves to
link this file to the corresponding Earth Engine Satellite Embedding Image
name", and the two numbers are the COG's pixel offset in that 16384 x 16384
image, which was cut in four. The item carries them as `aef:ee_image` and
`aef:ee_offset`.

## Bands and de-quantization

64 bands, `A00` to `A63`, in that order, signed 8-bit integers. The bands are
listed in the collection's `item_assets.data.bands`. Google: "All bands should
be used for downstream analysis as they collectively refer to a 64D coordinate
in the embedding space and are not independently interpretable."

The raw values are quantized. Google's README gives the mapping to the
analysis-ready values in [-1, 1]: "divide by 127.5, square, multiply by the
sign of the original value". In NumPy:

```python
import numpy as np

values = np.array([-127, -64, 0, 64, 127], dtype=np.int8).astype(np.float64)
de_quantized_values = ((values / 127.5) ** 2) * np.sign(values)
print(de_quantized_values.round(4).tolist())
```

```text
[-0.9922, -0.252, 0.0, 0.252, 0.9922]
```

The value -128 is the COG nodata value and "corresponds to a masked pixel. If
it is present in one channel, it will be present in all channels." The mapping
is not linear, so the bands carry no `scale` or `offset`. The collection's
`aef:dequantize` field holds the expression.

The internal overviews (4096 down to 1 pixel) are made so that "each overview
pixel is the mean of the highest-resolution pixels under that overview pixel,
where the mean's magnitude has been normalized to have length 1". Do not build
your own pyramids by averaging raw integers: de-quantize, sum and renormalize,
as the GCS README shows.

## Known issues

- **The COGs are bottom-up.** Taylor Geospatial's README warns: "The COGs in
  this dataset are 'bottom-up' where the origin of the image is the bottom-left
  corner, the y-resolution is positive". `proj:transform` on every item records
  this (a positive fifth term, origin at the south-west corner); the `vrt`
  asset carries its own north-up `proj:transform` (origin at the north-west
  corner), as `gdalinfo` reports on the VRTs this catalog sampled. GDAL and
  rasterio sample points correctly through the geotransform, which this
  catalog checked against the VRT. For warping, mosaicking or tools that assume
  north-up, use the item's `vrt` asset, a warped VRT the host provides. It
  reads the COG through `/vsis3/us-west-2.opendata.source.coop/...`, so set
  `AWS_NO_SIGN_REQUEST=YES`.
- **A few COGs have no VRT** upstream. Their items have no `vrt` asset.
- **Some index footprints are lines.** The publisher's index clips each
  footprint to the zone's hemisphere. For the COGs that lie wholly across the
  equator from their zone (they hold a sliver of valid pixels at the edge), the
  index footprint is a line along the equator. Those items use the pixel
  array's rectangle instead, clipped to the zone's longitudes as the index
  does, and carry `"aef:footprint": "pixel-array"`; the others say `index`.
- **Footprints are pixel-array bounds**, not valid-data outlines. Ocean pixels
  are masked (-128), and neighbouring zones overlap.
- The checksums are not SHA-256. The COGs total hundreds of terabytes (see
  the table above), so this catalog does not read them. A single-part
  object's `file:checksum` is its MD5 from the ETag (multihash code `d5`); a multipart object's is the full-object
  CRC64NVME that S3 stores for it (multihash code `0x0165`, `crc64-nvme`), the
  value `aws s3api head-object --checksum-mode ENABLED` returns in base64.

## Collection assets

| Asset | What it is |
|---|---|
| `items` | `items.parquet`, the stac-geoparquet copy of every item |
| `overview-<year>` | A global RGB overview COG per year, zoom 7 (about 1.2 km), from the COGs' 1/64 overviews. A03, A02 and A04 as red, green and blue, stretched from -0.25 to 0.25: the band choice and stretch of the Earth Engine catalog's own visualization. Three of 64 axes, for maps of the whole world |
| `coverage`, `coverage-data` | The footprint of every item, as PMTiles (layer `footprints`) and GeoParquet, with `id`, `year`, `utm_zone`, `href`, `footprint` (`index` or `pixel-array`) and `has_vrt` |
| `style`, `style-coverage` | MapLibre styles over the newest overview and the newest year's footprints |
| `coverage-flags` | PMTiles (layer `flags`) of only the footprints rebuilt from the pixel array and the COGs without a VRT, none dropped at any zoom |
| `style-footprint-quality` | The newest year's footprints, flagging those rebuilt from the pixel array (orange) and the COGs without a VRT (red) |
| `thumbnail` | The newest overview over Esri World Light Gray |

## Query: find the embedding at a point

This query finds the 2024 item that covers a point near Corvallis, Oregon
(123.26° W, 44.56° N), by bounding box and then by footprint:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, "aef:utm_zone", assets.data.href AS cog
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
WHERE year = 2024
  AND bbox.xmin <= -123.26 AND bbox.xmax >= -123.26
  AND bbox.ymin <= 44.56 AND bbox.ymax >= 44.56
  AND ST_Intersects(geometry, ST_Point(-123.26, 44.56));
```

It returns one row:

| id | aef:utm_zone | cog |
|---|---|---|
| 2024-10N-x086q72fv2f9q1x4a-0000000000-0000008192 | 10N | https://data.source.coop/tge-labs/aef/v1/annual/2024/10N/x086q72fv2f9q1x4a-0000000000-0000008192.tiff |

Then read the 64 values there with rasterio and de-quantize them:

```python
import numpy as np
import rasterio
from rasterio.warp import transform

lon, lat = -123.26, 44.56
cog = "https://data.source.coop/tge-labs/aef/v1/annual/2024/10N/x086q72fv2f9q1x4a-0000000000-0000008192.tiff"
with rasterio.open(cog) as src:
    xs, ys = transform("EPSG:4326", src.crs, [lon], [lat])
    raw = next(src.sample([(xs[0], ys[0])]))
vec = ((raw / 127.5) ** 2) * np.sign(raw)
print(len(raw), raw[:8], round(float(np.linalg.norm(vec)), 4))
```

It printed `64 [-40 -66 -56 -28  21 -28  39  20] 1.0008`: 64 bands, and a
de-quantized vector of length 1 up to the int8 rounding.

Count the items without a VRT and the footprints rebuilt from the pixel array:

```sql
SELECT year,
       count(*) FILTER (WHERE assets.vrt IS NULL) AS without_vrt,
       count(*) FILTER (WHERE "aef:footprint" = 'pixel-array') AS rebuilt_footprints
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
GROUP BY year ORDER BY year;
```
