"""Is t_staffface (现场采集) actually better than t_staffphoto (证件照)?

    python afs2_eval.py --db afs2

Answers three questions with numbers:
  1. do the new images pass detection? what resolution?
  2. how consistent are multiple captures of the same person (intra-person cosine)?
  3. on the 161 staff that have both sources, does a probe match better when the
     gallery is built from t_staffface.FaceImage or from t_staffphoto.Photo?
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.face import FaceEngine, decode_image  # noqa: E402


def connect(db: str, port: int):
    return pymysql.connect(host="127.0.0.1", port=port, user="root", password="",
                           database=db, charset="utf8mb4", autocommit=True)


def fetch_faces(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT f.StaffID, f.FaceIndex, f.FaceImage, s.StaffName, s.IsResign
                       FROM t_staffface f LEFT JOIN t_staff s ON s.StaffID=f.StaffID
                       ORDER BY f.StaffID, f.FaceIndex""")
        return [(r[0], r[1], bytes(r[2]) if r[2] else None, r[3], r[4]) for r in cur.fetchall()]


def fetch_photos(conn, ids: set[int]):
    if not ids:
        return {}
    fmt = ",".join(["%s"] * len(ids))
    with conn.cursor() as cur:
        cur.execute(f"SELECT StaffID, Photo, DownloadPhoto FROM t_staffphoto WHERE StaffID IN ({fmt})",
                    tuple(ids))
        return {r[0]: (bytes(r[1]) if r[1] else None, bytes(r[2]) if r[2] else None)
                for r in cur.fetchall()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="afs2")
    ap.add_argument("--port", type=int, default=3307)
    args = ap.parse_args()

    conn = connect(args.db, args.port)
    engine = FaceEngine()

    rows = fetch_faces(conn)
    print(f"t_staffface rows: {len(rows)}")

    # ---- 1. quality ----
    per_staff: dict[int, list[np.ndarray]] = defaultdict(list)
    dims: dict[str, int] = defaultdict(int)
    no_face = 0
    for sid, idx, jpeg, name, resign in rows:
        img = decode_image(jpeg) if jpeg else None
        if img is None:
            no_face += 1
            continue
        dims[f"{img.shape[1]}x{img.shape[0]}"] += 1
        face = engine.largest_face(img)
        if face is None:
            no_face += 1
            continue
        per_staff[sid].append(face.embedding)

    print(f"decoded+detected: {sum(len(v) for v in per_staff.values())}, failures: {no_face}")
    print("top sizes:", dict(sorted(dims.items(), key=lambda kv: -kv[1])[:5]))

    # ---- 2. intra-person consistency ----
    intra = []
    for sid, vecs in per_staff.items():
        for i in range(len(vecs)):
            for j in range(i + 1, len(vecs)):
                intra.append(float(np.dot(vecs[i], vecs[j])))
    if intra:
        a = np.array(intra)
        print(f"\n同一人的多张采集: n={a.size} mean={a.mean():.3f} p5={np.percentile(a,5):.3f} "
              f"min={a.min():.3f}")

    # ---- 3. face-gallery vs photo-gallery on the overlapping staff ----
    gallery_face = {sid: vecs for sid, vecs in per_staff.items() if vecs}
    photos = fetch_photos(conn, set(gallery_face))
    print(f"\nstaff with both sources: {len(photos)}")

    probe_results = {"face": [], "photo": []}

    # Precompute the legacy-photo gallery once (decoding 161 photos per probe is not an option).
    gallery_photo: dict[int, np.ndarray] = {}
    for sid, (photo, _dl) in photos.items():
        if not photo:
            continue
        gimg = decode_image(photo)
        gface = engine.largest_face(gimg) if gimg is not None else None
        if gface is not None:
            gallery_photo[sid] = gface.embedding
    print(f"legacy-photo gallery: {len(gallery_photo)}")

    for sid, (_photo, dl) in photos.items():
        if not dl:
            continue
        pimg = decode_image(dl)
        pface = engine.largest_face(pimg) if pimg is not None else None
        if pface is None:
            continue

        # gallery built from the new face captures (multi-template per person)
        best_face_id, best_face_sim = None, -1.0
        for gid, vecs in gallery_face.items():
            s = max(float(np.dot(v, pface.embedding)) for v in vecs)
            if s > best_face_sim:
                best_face_sim, best_face_id = s, gid
        probe_results["face"].append((sid, best_face_id, best_face_sim))

        # gallery built from the legacy certificate photo (single template)
        if gallery_photo:
            best_photo_id, best_photo_sim = None, -1.0
            for oid, vec in gallery_photo.items():
                s = float(np.dot(vec, pface.embedding))
                if s > best_photo_sim:
                    best_photo_sim, best_photo_id = s, oid
            probe_results["photo"].append((sid, best_photo_id, best_photo_sim))

    for kind in ("face", "photo"):
        rows_k = probe_results[kind]
        if not rows_k:
            continue
        hit = sum(1 for sid, top, _ in rows_k if top == sid)
        sims = np.array([s for _, _, s in rows_k])
        print(f"\n[{kind} gallery] probes={len(rows_k)} top1_correct={hit} "
              f"({100*hit/len(rows_k):.1f}%) mean_sim={sims.mean():.3f}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
