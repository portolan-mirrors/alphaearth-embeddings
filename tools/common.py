"""Paths and constants shared by the tools."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
CATALOG = ROOT / "catalog"
COLLECTION_ID = "aef-annual"
COLL = CATALOG / COLLECTION_ID

LISTING = WORK / "listing.parquet"
CHECKSUMS = WORK / "checksums.parquet"
INDEX = WORK / "aef_index.parquet"
ITEMS = WORK / "items.ndjson"

# Taylor Geospatial's copy of Google's gs://alphaearth_foundations bucket, on
# Source Cooperative. The objects live in the AWS Open Data bucket below;
# data.source.coop serves the same keys over HTTPS without the bucket prefix.
UPSTREAM_BUCKET = "us-west-2.opendata.source.coop"
UPSTREAM_PREFIX = "tge-labs/aef/v1/annual/"
UPSTREAM_HTTPS = "https://data.source.coop/tge-labs/aef/v1/annual"
UPSTREAM_PRODUCT = "https://source.coop/tge-labs/aef"
EE_ID = "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"
EE_PAGE = "https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL"
EE_STAC = "https://storage.googleapis.com/earthengine-stac/catalog/GOOGLE/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL.json"
GCS_README = "https://developers.google.com/earth-engine/guides/aef_on_gcs_readme"

PUBLIC_BASE = "https://data.source.coop/portolan-mirrors/alphaearth-embeddings"
REPO = "https://github.com/portolan-mirrors/alphaearth-embeddings"
ABOUT = "https://source.coop/portolan-mirrors/alphaearth-embeddings"
BROWSER = "https://browser.portolan-sdi.org/#/external/"

# Quoted verbatim from the Terms of Use on the Earth Engine catalog page and
# the GCS README. The link on "dataset" is part of Google's text.
ATTRIBUTION = ("The AlphaEarth Foundations Satellite Embedding "
               f"[dataset]({EE_PAGE}) is produced by Google and Google DeepMind.")
ATTRIBUTION_PLAIN = ("The AlphaEarth Foundations Satellite Embedding dataset is produced by "
                     "Google and Google DeepMind.")

# The EE catalog's own visualization (gee:visualizations): A03, A02, A04 as
# red, green, blue, stretched from -0.25 to 0.25 in de-quantized units.
RGB_BANDS = ("A03", "A02", "A04")
RGB_RANGE = (-0.25, 0.25)

NODATA = -128
DEQUANTIZE = "sign(v) * (v / 127.5)^2"
DEQUANTIZE_NUMPY = "((values / 127.5) ** 2) * np.sign(values)"


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# The descriptions follow the EE catalog's eo:bands ("The 0th axis of the
# embedding vector."). No band means anything alone; all 64 form one vector.
BANDS = [
    {
        "name": f"A{i:02d}",
        "description": f"The {ordinal(i)} axis of the embedding vector.",
        "data_type": "int8",
        "nodata": NODATA,
        "unit": "1",
        "raster:spatial_resolution": 10,
        "raster:sampling": "area",
    }
    for i in range(64)
]

# Items use no raster: field (nodata is core STAC 1.1; the bands are in the
# collection's item_assets), so they do not declare the raster extension.
EXTENSIONS = [
    "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "https://stac-extensions.github.io/file/v2.1.0/schema.json",
]

COG_TYPE = "image/tiff; application=geotiff; profile=cloud-optimized"
VRT_TYPE = "application/xml"


def browser_url(rel: str) -> str:
    """The data browser page for a published JSON document."""
    return BROWSER + f"{PUBLIC_BASE}/{rel}".split("://", 1)[1]


def nav_links(rel: str) -> list[dict]:
    """The four navigation links every catalog and collection carries."""
    return [
        {"rel": "alternate", "href": browser_url(rel), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": REPO + "/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": ABOUT, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_markdown(rel: str) -> str:
    return (f"[Open in data browser]({browser_url(rel)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({ABOUT})")
