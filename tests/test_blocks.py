#!/usr/bin/env python3
"""Offline tests of the block grid and its names in tools/assemble.py."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import assemble as a  # noqa: E402

failures: list[str] = []
B = a.BLOCK  # 327,680 m


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)
        print(f"FAIL  {msg}")


def item(zone: str, west: float, south: float) -> dict:
    return {"properties": {"aef:utm_zone": zone, "proj:bbox": [west, south, west + 81920, south + 81920]}}


def name(zone: str, code: str, west: float, south: float) -> str:
    return a.block_name(zone, code, a.block_of(item(zone, west, south)))[0]


N, S = ("10N", "EPSG:32610"), ("10S", "EPSG:32710")
check(name(*N, 500_000, 0) == "e01n01", "the first block east of the meridian, north of the equator")
check(name(*N, 500_000 - 81920, 0) == "w01n01", "the first block west of the meridian")
check(name(*N, 500_000 + B, B) == "e02n02", "an exact block boundary starts the next block")
check(name(*N, 500_000 + B - 81920, B - 81920) == "e01n01", "the last cell of a block stays in it")
check(name(*S, 500_000, 10_000_000 - 81920) == "e01s01", "the first row south of the equator")
check(name(*S, 500_000 - 2 * B, 10_000_000 - 3 * B) == "w02s03", "the documented w02s03 example")
check(name(*N, 500_000, 13 * B) == "e01n14", "the documented e01n14 example")
names = {name(*N, 500_000 + dx * B, dy * B) for dx in range(-3, 3) for dy in range(0, 4)}
check(len(names) == 24, "adjacent blocks have distinct names")

if failures:
    raise SystemExit(f"{len(failures)} failure(s)")
print("OK: block naming tests passed")
