# Agent guide: AlphaEarth Foundations Satellite Embedding V1, annual

Every claim here is quoted from Google's or the host's documentation or
measured from the data. Read the [README](README.md) for the provenance, the
license and the known issues.

## What an item is

One COG of 8192 x 8192 pixels at 10 m, 64 int8 bands (`A00` to `A63`), in the
UTM projection of its zone (`proj:code`, EPSG:326xx or 327xx). The COG is in
place in Taylor Geospatial's copy on Source Cooperative:
`assets.data.href` is `https://data.source.coop/tge-labs/aef/v1/annual/<year>/<zone>/<name>.tiff`,
also `s3://us-west-2.opendata.source.coop/tge-labs/aef/v1/annual/...` with
anonymous access. Reads need no credentials.

Item fields beyond core STAC:

| Field | Meaning |
|---|---|
| `year` | The calendar year the embedding summarizes. `datetime` is 1 January |
| `aef:utm_zone` | UTM zone and hemisphere, like `10N` |
| `aef:ee_image` | The Earth Engine image the COG was cut from |
| `aef:ee_offset` | The COG's pixel offset [row, column] in that image |
| `aef:footprint` | `index` (the publisher's footprint) or `pixel-array` (rebuilt, see the README) |
| `proj:transform` | Bottom-up: the fifth term is +10 and the origin is the south-west corner. The `vrt` asset overrides it with the north-up grid (fifth term -10, north-west origin) |

## Rules

- **Start from `items.parquet`**, not the JSON tree:
  `https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet`.
  Filter on `year` and `bbox` first; the file has one row per COG.
- **De-quantize before any math**: `((v / 127.5) ** 2) * np.sign(v)`. -128 is
  nodata in all 64 bands at once. The result is a unit vector per pixel.
- **Use all 64 bands together.** Google: the bands "are not independently
  interpretable". Compare vectors with a dot product.
- **Do not average raw integers** to downsample. Use the internal overviews,
  or de-quantize, sum and renormalize.
- **Point reads work on the COG**, because GDAL follows its bottom-up
  geotransform. For warping or mosaicking, open the `vrt` asset instead, with
  `AWS_NO_SIGN_REQUEST=YES` set. At the 2024 point used below (-123.26,
  44.56), band 1 reads -40 through both the VRT and the COG.
- **Items overlap** at zone edges, and footprints are pixel-array bounds, so a
  point can match two items in a year, one per zone. Either is valid where it
  has data; a -128 result means that file is masked there.
- The overview COGs show three axes for display. Never use them for analysis.

## Find the item at a point (DuckDB)

```sql
INSTALL spatial; LOAD spatial;
SELECT id, "aef:utm_zone", assets.data.href AS cog
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
WHERE year = 2024
  AND bbox.xmin <= -123.26 AND bbox.xmax >= -123.26
  AND bbox.ymin <= 44.56 AND bbox.ymax >= 44.56
  AND ST_Intersects(geometry, ST_Point(-123.26, 44.56));
```

## Read the embedding at that point (rasterio)

```python
import numpy as np
import rasterio
from rasterio.warp import transform

lon, lat = -123.26, 44.56
cog = "https://data.source.coop/tge-labs/aef/v1/annual/2024/10N/x086q72fv2f9q1x4a-0000000000-0000008192.tiff"  # from the query
with rasterio.open(cog) as src:
    xs, ys = transform("EPSG:4326", src.crs, [lon], [lat])
    raw = next(src.sample([(xs[0], ys[0])]))           # 64 int8 values
vec = ((raw / 127.5) ** 2) * np.sign(raw)             # de-quantized
print(len(raw), np.linalg.norm(vec))                   # 64, about 1.0
```

## Count the COGs per year

```sql
SELECT year, count(*) AS cogs, round(sum(assets.data."file:size") / 1e12, 1) AS tb
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
GROUP BY year ORDER BY year;
```

## Footprints without the full items

`coverage.parquet` (GeoParquet, beside this file) holds id, year, utm_zone,
href, footprint (`index` or `pixel-array`), has_vrt and a simplified
footprint per item; `coverage.pmtiles` holds the same as
vector tiles in layer `footprints`.
