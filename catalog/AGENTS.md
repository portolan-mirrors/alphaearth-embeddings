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
- The values are quantized and the COGs are bottom-up: read the collection
  guide's rules before any math or warping.

Count the items per year:

```sql
SELECT year, count(*) AS cogs
FROM read_parquet('https://data.source.coop/portolan-mirrors/alphaearth-embeddings/aef-annual/items.parquet')
GROUP BY year ORDER BY year;
```
