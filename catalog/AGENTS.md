# Agent guide: AlphaEarth Foundations Satellite Embedding

Every claim in a guide in this catalog is quoted from a source or measured from
the data.

This catalog has one collection, [`aef-annual`](aef-annual/AGENTS.md). Read its
agent guide for the fields, quirks and recipes.

- Start from the item index, not from the JSON tree:
  `https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet`.
  The tree holds one JSON file per COG, under year, UTM zone and block
  subcatalogs.
- The pixels are in Taylor Geospatial's copy on Source Cooperative, not here.
  Asset hrefs point at `https://data.source.coop/tge-labs/aef/v1/annual/`.
  Reads need no credentials.
- Values are quantized int8: de-quantize with `((v / 127.5) ** 2) * np.sign(v)`
  and treat -128 as nodata. Use the 64 bands together, as one vector.
- The COGs are bottom-up (positive y pixel size). Point reads through GDAL are
  correct; warp through the `vrt` asset.

Count the items per year:

```sql
SELECT year, count(*) AS cogs
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
GROUP BY year ORDER BY year;
```
