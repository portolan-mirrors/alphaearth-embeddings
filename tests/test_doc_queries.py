#!/usr/bin/env python3
"""Run every SQL block in the published docs against the published data.

The catalog's documents promise that each query was run before it was written
down. This gate keeps that promise true after publication: it extracts every
fenced ```sql block from the hand-written documents under catalog/ and from
the generated guides of one year, zone and block, runs the blocks of
each document in order in one DuckDB session, and fails on the first error.

One session per document matters: a document states its INSTALL/LOAD and SET
statements once, in its first block, and the later blocks assume them, the
same way a reader's session would.

A query must succeed and, when it reads data, return at least one row: an
empty result means the documents promise something the data no longer holds.
Exact values are not pinned, because the index grows with each new year.
A block that starts with "-- claim check", or an HTML comment that starts
with "claim check" and holds a query, is a contradiction query and must
return no rows.

The queries read the published index over HTTPS, so this gate
runs on a schedule (.github/workflows/check-docs.yml), not on pull requests.

Run: python3 tests/test_doc_queries.py
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent


def documents() -> list[Path]:
    """The hand-written docs, and the generated docs of one year, zone and block.

    The generated tree holds an AGENTS.md per subcatalog, about 37,000, each
    with the same query shape. One of each level stands for the rest.
    """
    coll = ROOT / "catalog" / "aef-annual"
    docs = sorted(ROOT.glob("catalog/*.md")) + sorted(coll.glob("*.md"))
    years = sorted(coll.glob("[0-9][0-9][0-9][0-9]"))
    if years:
        zone = sorted(p for p in years[-1].iterdir() if p.is_dir())[0]
        block = sorted(p for p in zone.iterdir() if p.is_dir())[0]
        docs += [d / "AGENTS.md" for d in (years[-1], zone, block)]
    return docs


DOCS = documents()
BLOCK = re.compile(r"^```sql\s*$(.*?)^```\s*$", re.M | re.S)
# A claim check can also sit in an HTML comment beside the claim: a first
# line "claim check: <the claim>", then the query on lines of its own.
COMMENT = re.compile(r"<!--(.*?)-->", re.S)
COMMENT_SQL = re.compile(r"^\s*(SELECT|WITH)\b", re.I | re.M)
EITHER = re.compile(r"^```sql\s*$(.*?)^```\s*$|<!--(.*?)-->", re.M | re.S)


def comment_check(body: str) -> str | None:
    """The SQL of a claim-check comment, from the first line that starts a query."""
    if not body.strip().lower().startswith("claim check"):
        return None
    m = COMMENT_SQL.search(body, body.find("\n") + 1 if "\n" in body else len(body))
    return "-- claim check\n" + body[m.start():] if m else None


def blocks_of(text: str) -> list[str]:
    """Fenced SQL blocks and claim-check comments, in document order."""
    out = []
    for m in EITHER.finditer(text):
        sql = m.group(1) if m.group(1) is not None else comment_check(m.group(2))
        if sql is not None:
            out.append(sql)
    return out


def check_block(con, sql: str) -> int:
    """Run each statement of a block; return the rows of the last one.

    DuckDB's parser splits the statements, so comments and quoted
    semicolons cannot hide a query. Every SELECT must return a row, except
    in a block that starts with "-- claim check", where every SELECT is a
    contradiction query and must return none.
    """
    claim = sql.lstrip().lower().startswith("-- claim check")
    rows: list = []
    for stmt in con.extract_statements(sql):
        rows = con.execute(stmt).fetchall()
        if stmt.type != duckdb.StatementType.SELECT:
            continue
        if claim and rows:
            raise ValueError(f"claim check returned {len(rows)} row(s): {rows[:3]}")
        if not claim and not rows:
            raise ValueError("a query returned no rows; the documents promise a result")
    return len(rows)


def self_test() -> None:
    con = duckdb.connect()
    check_block(con, "SET threads = 1; SELECT ';' AS a")
    check_block(con, "-- claim check: expect no rows\nSELECT 1 WHERE FALSE")
    for bad in ("-- a note\nSELECT 1 WHERE FALSE", "SELECT 1; SELECT 2 WHERE FALSE",
                "-- claim check\nSELECT 1"):
        try:
            check_block(con, bad)
        except ValueError:
            continue
        raise SystemExit(f"error  self-test accepted {bad!r}")
    doc = ("```sql\nCREATE TABLE t AS SELECT 1 AS x\n```\n"
           "<!-- claim check: tiles with missing years\nSELECT x FROM t WHERE x <> 1 -->\n"
           "<!-- a note, with no query -->\n"
           "```sql\nDROP TABLE t\n```\n")
    got = blocks_of(doc)
    if len(got) != 3 or not got[1].startswith("-- claim check\nSELECT x FROM t"):
        raise SystemExit(f"error  self-test parsed {got!r}")
    for sql in got:
        check_block(con, sql)
    try:
        check_block(con, comment_check("claim check: with a row\nSELECT 1"))
    except ValueError:
        pass
    else:
        raise SystemExit("error  self-test accepted a claim-check comment that returns a row")


def main() -> int:
    self_test()
    failures = 0
    total = 0
    for doc in DOCS:
        text = doc.read_text()
        blocks = blocks_of(text)
        if not blocks:
            continue
        rel = doc.relative_to(ROOT)
        con = duckdb.connect()
        con.execute("SET enable_progress_bar = false")
        for i, sql in enumerate(blocks, 1):
            total += 1
            started = time.time()
            try:
                check_block(con, sql)
                print(f"ok    {rel} block {i} ({time.time() - started:.0f}s)")
            except Exception as exc:  # noqa: BLE001 - report and continue
                failures += 1
                first = str(exc).splitlines()[0]
                print(f"FAIL  {rel} block {i}: {first}")
        con.close()
    if total == 0:
        print("error  no ```sql blocks found under catalog/")
        return 1
    print(f"\n{total - failures} of {total} documented quer"
          f"{'y' if total == 1 else 'ies'} ran clean")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
