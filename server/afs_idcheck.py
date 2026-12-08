"""Per-staff top-1 dump from the Python implementation, for diffing against C#.

    python afs_idcheck.py --out ..\\data\\py_idcheck.csv

Enrolls the Photo embeddings (same as afs_import), then probes each staff's
DownloadPhoto against the whole gallery and records the top-1 StaffID.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.face import FaceEngine, decode_image  # noqa: E402

DUMP = ROOT / "data" / "afs_dump.sql"
ROW_RE = re.compile(
    rb"\((\d+),(0x[0-9A-Fa-f]+),(\d+),'([^']*)','([^']*)',(0x[0-9A-Fa-f]+),"
    rb"(?:NULL|'(?:[^'\\]|\\.)*'),(?:NULL|'(?:[^'\\]|\\.)*')\)"
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "py_idcheck.csv"))
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    engine = FaceEngine()
    txt = DUMP.read_bytes()
    rows = []
    for m in ROW_RE.finditer(txt):
        rows.append((int(m.group(1)), bytes.fromhex(m.group(2)[2:].decode()),
                     bytes.fromhex(m.group(6)[2:].decode())))
        if args.limit and len(rows) >= args.limit:
            break
    print(f"rows: {len(rows)}")

    t0 = time.time()
    gallery_ids: list[int] = []
    gallery_vecs: list[np.ndarray] = []
    for sid, photo, _ in rows:
        img = decode_image(photo)
        face = engine.largest_face(img) if img is not None else None
        if face is None:
            continue
        gallery_ids.append(sid)
        gallery_vecs.append(face.embedding)
    mat = np.stack(gallery_vecs)
    idx_of = {sid: i for i, sid in enumerate(gallery_ids)}
    print(f"gallery: {len(gallery_ids)} in {time.time()-t0:.1f}s")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ok = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["staff_id", "top1_id", "similarity", "ok"])
        for sid, _, dl in rows:
            img = decode_image(dl)
            face = engine.largest_face(img) if img is not None else None
            if face is None:
                continue
            sims = mat @ face.embedding
            best = int(np.argmax(sims))
            top1 = gallery_ids[best]
            hit = top1 == sid
            ok += 1 if hit else 0
            w.writerow([sid, top1, f"{float(sims[best]):.4f}", 1 if hit else 0])
    print(f"written {out}; id_ok={ok}/{len(rows)} ({100*ok/len(rows):.2f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
