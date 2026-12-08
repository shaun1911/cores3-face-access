"""Inspect the AFS MySQL dump: tables, schema, row counts, photo sizes.

    python afs_inspect.py [path.gz]
"""
from __future__ import annotations

import gzip
import re
import sys
from collections import Counter

DEFAULT = r"F:\M5Stack\afs_face_dump_2026-12-08.sql.gz"

CREATE_RE = re.compile(rb"CREATE TABLE `(\w+)` \((.*?)\) ENGINE", re.S)
INSERT_RE = re.compile(rb"INSERT INTO `(\w+)`")


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    tables: dict[str, bytes] = {}
    inserts: Counter = Counter()
    total = 0
    tail = b""

    with gzip.open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 22)
            if not chunk:
                break
            total += len(chunk)
            buf = tail + chunk
            for m in CREATE_RE.finditer(buf):
                name = m.group(1).decode()
                tables.setdefault(name, m.group(2))
            for m in INSERT_RE.finditer(buf):
                inserts[m.group(1).decode()] += 1
            tail = buf[-400_000:]

    print(f"uncompressed: {total/1024/1024:.1f} MB")
    print(f"insert statements: {dict(inserts)}")
    for name, body in tables.items():
        print(f"\n--- {name} ---")
        print(body.decode("utf-8", "replace").strip()[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
