#!/usr/bin/env python3
"""Validate STAC objects and declared extensions with stac-node-validator.

Only STAC documents are passed to the validator, so style JSON is excluded.
Fails when the validator is absent or any document fails validation.

The generated tree holds about 340,000 documents, too many to validate on
every run. Every hand-written document and every year and zone subcatalog is
validated, and every SAMPLE-th block subcatalog and item in path order (1 in
200 by default). STAC_FULL=1 validates all of them.

Run: python3 tests/test_stac_valid.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from publish import load_config  # noqa: E402

INSTALL = "npm install --global stac-node-validator@2.0.0"
validator = shutil.which("stac-node-validator")
if validator is None:
    raise SystemExit(f"stac-node-validator is not installed; run: {INSTALL}")

import os  # noqa: E402

SAMPLE = 1 if os.environ.get("STAC_FULL") == "1" else 200
config = load_config()
base = ROOT / config["publish_dir"]
paths: list[str] = []
seen = 0
for path in sorted(base.rglob("*.json")):
    rel = path.relative_to(base)
    # <coll>/<year>/<zone>/<block>/...: blocks and items are sampled
    if len(rel.parts) >= 5 and rel.parts[1].isdigit():
        seen += 1
        if seen % SAMPLE:
            continue
    if any(part.startswith(".") for part in rel.parts):
        continue
    if path.name.endswith(".style.json") or "styles" in rel.parts:
        continue
    try:
        doc = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise SystemExit(f"error  {rel}: invalid JSON ({exc})") from exc
    if isinstance(doc, dict) and doc.get("type") in {"Catalog", "Collection", "Feature"}:
        paths.append(str(path))

if not paths:
    raise SystemExit(f"no STAC objects found in {config['publish_dir']}/")

print(f"validating {len(paths)} STAC documents (1 in {SAMPLE} of the blocks and items)", flush=True)
# in chunks, to stay under the argument-length limit; a failing chunk's report
# is printed in full
for i in range(0, len(paths), 500):
    proc = subprocess.run([validator, *paths[i:i + 500]], capture_output=True, text=True)
    if proc.returncode:
        print(proc.stdout, proc.stderr, sep="\n")
        raise SystemExit(proc.returncode)
print("OK: every validated document is valid STAC")
