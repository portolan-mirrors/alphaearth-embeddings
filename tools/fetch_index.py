"""Download the publisher's file index (aef_index.parquet, about 78 MB).

The index has one row per COG: its WGS84 footprint, CRS, year, UTM zone and
UTM bounds. Google publishes it beside the COGs in gs://alphaearth_foundations,
and Taylor Geospatial's copy carries it at
https://data.source.coop/tge-labs/aef/v1/annual/aef_index.parquet.

Usage: python tools/fetch_index.py [OUT.parquet]   (default work/aef_index.parquet)
"""

from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import INDEX, UPSTREAM_HTTPS  # noqa: E402

URL = f"{UPSTREAM_HTTPS}/aef_index.parquet"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out = Path(argv[0]) if argv else INDEX
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.parquet")
    with urllib.request.urlopen(URL, timeout=600) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh, 1 << 22)
    tmp.replace(out)
    print(f"{URL} -> {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
