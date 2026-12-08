"""Inspect a MySQL dump: header comment, tables, row counts (no full import)."""
from __future__ import annotations

import gzip
import re
import sys
from collections import Counter
from pathlib import Path

CREATE_RE = re.compile(rb"CREATE TABLE `(\w+)` \((.*?)\) ENGINE", re.S)
INSERT_RE = re.compile(rb"INSERT INTO `(\w+)`")


def main() -> int:
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_suffix("")
    if not dst.exists():
        with gzip.open(src, "rb") as fi, dst.open("wb") as fo:
            while True:
                chunk = fi.read(1 << 22)
                if not chunk:
                    break
                fo.write(chunk)

    txt = dst.read_bytes()
    print(f"file      : {dst}  ({len(txt)/1024/1024:.1f} MB)")

    head = txt[:2000].decode("utf-8", "replace")
    print("--- header ---")
    for line in head.splitlines()[:14]:
        print(line)

    tables: dict[str, bytes] = {}
    inserts: Counter = Counter()
    for m in CREATE_RE.finditer(txt):
        tables.setdefault(m.group(1).decode(), m.group(2))
    for m in INSERT_RE.finditer(txt):
        inserts[m.group(1).decode()] += 1

    print("\n--- tables / insert statements ---")
    for name, body in tables.items():
        cols = [ln.strip() for ln in body.decode("utf-8", "replace").splitlines()
                if ln.strip().startswith("`")]
        print(f"{name}: {len(cols)} columns, {inserts.get(name, 0)} INSERT statements")
        for c in cols:
            print("    " + c)

    # cheap row count: count "\n(" inside each table's insert region
    print("\n--- row counts (approx, from row starts) ---")
    order = list(tables)
    for idx, name in enumerate(order):
        start = txt.find(f"INSERT INTO `{name}`".encode())
        if start < 0:
            print(f"{name}: 0 rows")
            continue
        end = len(txt)
        for other in order[idx + 1:]:
            nxt = txt.find(f"CREATE TABLE `{other}`".encode(), start)
            if nxt > 0:
                end = min(end, nxt)
        region = txt[start:end]
        rows = len(re.findall(rb"(?:\n|\A)\((\d+),", region))
        print(f"{name}: ~{rows} rows in {(end-start)/1024/1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
