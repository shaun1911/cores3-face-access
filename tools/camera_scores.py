"""Measure genuine vs impostor scores for the device camera, using the saved frames.

    python tools/camera_scores.py --frames ..\\data\\admin_frames

For every usable frame: detect+embed, then
  genuine  = max similarity to another frame of the same person (leave-one-out)
  impostor = max similarity to the 610 gallery templates from AFS
Prints both distributions so a threshold can be chosen from data.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from app.face import FaceEngine, decode_image  # noqa: E402


def load_gallery(port: int, db: str):
    conn = pymysql.connect(host="127.0.0.1", port=port, user="root", password="",
                           database=db, charset="utf8mb4")
    ids, vecs = [], []
    with conn.cursor() as cur:
        cur.execute("SELECT StaffID, Vec FROM face_embedding WHERE StaffID <> 17609")
        for sid, raw in cur.fetchall():
            ids.append(sid)
            vecs.append(np.frombuffer(raw, dtype="float32"))
    conn.close()
    return ids, np.stack(vecs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default=str(ROOT / "data" / "admin_frames"))
    ap.add_argument("--port", type=int, default=3307)
    ap.add_argument("--db", default="afs2")
    args = ap.parse_args()

    engine = FaceEngine()
    gal_ids, gal = load_gallery(args.port, args.db)
    print(f"gallery templates: {len(gal_ids)}")

    usable = []
    for path in sorted(Path(args.frames).glob("*.jpg")):
        img = decode_image(path.read_bytes())
        if img is None:
            continue
        face = engine.largest_face(img)
        if face is None:
            continue
        x, y, w, h = face.bbox
        edge = x < 4 or y < 4 or x + w > img.shape[1] - 4 or y + h > img.shape[0] - 4
        usable.append((path.name, face.embedding, face.score, w, h, edge))

    print(f"frames with a face: {len(usable)}")
    central = [u for u in usable if not u[5] and u[3] >= 80]
    print(f"frames with an uncut face >= 80px: {len(central)}")

    for label, group in (("all frames", usable), ("uncut frames", central)):
        if len(group) < 3:
            continue
        mat = np.stack([g[1] for g in group])
        n = len(mat)
        genuine = []
        for i in range(n):
            sims = mat @ mat[i]
            sims[i] = -1
            genuine.append(float(np.max(sims)))
        imp = np.max(mat @ gal.T, axis=1)
        genuine = np.array(genuine)
        print(f"\n[{label}] n={n}")
        print(f"  genuine (frame-to-frame, same person): "
              f"min={genuine.min():.3f} p5={np.percentile(genuine,5):.3f} "
              f"median={np.median(genuine):.3f} max={genuine.max():.3f}")
        print(f"  impostor (vs AFS gallery)          : "
              f"median={np.median(imp):.3f} p95={np.percentile(imp,95):.3f} max={imp.max():.3f}")
        print(f"  separable at threshold 0.70        : genuine>=0.70 {100*np.mean(genuine>=0.70):.0f}% | "
              f"impostor<0.70 {100*np.mean(imp<0.70):.0f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
