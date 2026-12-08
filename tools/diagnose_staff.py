"""Why is the recognition rate low for one employee?

Dumps their templates (cert + live), their intra-person consistency, and how the
device frames score against each template.

    python tools\\diagnose_staff.py --staff-id 10001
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

OUT = ROOT / "data" / "staff_templates"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staff-id", type=int, default=10001)
    ap.add_argument("--frames", default=str(ROOT / "data" / "admin_frames"))
    ap.add_argument("--port", type=int, default=3307)
    ap.add_argument("--db", default="afs2")
    args = ap.parse_args()

    conn = pymysql.connect(host="127.0.0.1", port=args.port, user="root", password="",
                           database=args.db, charset="utf8mb4")
    cur = conn.cursor()
    cur.execute("SELECT StaffID, StaffNo, StaffName, DepartmentID, StaffType, IsResign FROM t_staff WHERE StaffID=%s",
                (args.staff_id,))
    staff = cur.fetchone()
    print("staff:", staff)

    cur.execute("""SELECT p.Photo, 'cert' FROM t_staffphoto p WHERE p.StaffID=%s AND p.Photo IS NOT NULL
                   UNION ALL
                   SELECT f.FaceImage, CONCAT('live#', f.FaceIndex) FROM t_staffface f
                   WHERE f.StaffID=%s AND f.FaceImage IS NOT NULL
                   ORDER BY 2""", (args.staff_id, args.staff_id))
    blobs = cur.fetchall()
    print(f"\nstored face images: {len(blobs)}")

    OUT.mkdir(parents=True, exist_ok=True)
    engine = FaceEngine()
    templates = []
    for blob, tag in blobs:
        img = decode_image(blob)
        path = OUT / f"{args.staff_id}_{tag}_{len(blob)}B.jpg"
        path.write_bytes(blob)
        if img is None:
            print(f"  {tag:10s} {len(blob):7d} B  -> cannot decode, saved {path.name}")
            continue
        face = engine.largest_face(img)
        if face is None:
            print(f"  {tag:10s} {len(blob):7d} B  {img.shape[1]}x{img.shape[0]}  -> NO FACE  saved {path.name}")
            continue
        templates.append((tag, face.embedding, img.shape, face.bbox, face.score))
        print(f"  {tag:10s} {len(blob):7d} B  {img.shape[1]}x{img.shape[0]}  "
              f"face={face.bbox} det={face.score:.2f}  saved {path.name}")

    print("\n=== intra-person consistency (template vs template) ===")
    for i in range(len(templates)):
        for j in range(i + 1, len(templates)):
            s = float(templates[i][1] @ templates[j][1])
            print(f"  {templates[i][0]} vs {templates[j][0]}: {s:.4f}")

    frames = []
    for path in sorted(Path(args.frames).glob("*.jpg")):
        img = decode_image(path.read_bytes())
        if img is None:
            continue
        face = engine.largest_face(img)
        if face is not None:
            frames.append((path.name, face.embedding))
    print(f"\n=== device frames: {len(frames)} with a face ===")
    if frames and templates:
        for tag, vec, *_ in templates:
            sims = np.array([float(vec @ f[1]) for f in frames])
            print(f"  {tag:10s}: median={np.median(sims):.3f} p90={np.percentile(sims,90):.3f} "
                  f"max={sims.max():.3f} min={sims.min():.3f}")
        best = np.array([max(float(t[1] @ f[1]) for t in templates) for f in frames])
        print(f"  best-of-templates: median={np.median(best):.3f} "
              f"p90={np.percentile(best,90):.3f} max={best.max():.3f}")
        worst = sorted(zip(best, (f[0] for f in frames)))[:5]
        print("  lowest-scoring frames:", [(f"{s:.3f}", n) for s, n in worst])

    # impostor level for context
    cur.execute("SELECT StaffID, Vec FROM face_embedding WHERE StaffID <> %s", (args.staff_id,))
    rows = cur.fetchall()
    if rows:
        gal = np.stack([np.frombuffer(r[1], dtype="float32") for r in rows])
        if frames:
            imp = np.max(np.stack([f[1] for f in frames]) @ gal.T, axis=1)
            print(f"\n=== same frames vs the other {len(set(r[0] for r in rows))} people ===")
            print(f"  impostor: median={np.median(imp):.3f} p95={np.percentile(imp,95):.3f} max={imp.max():.3f}")

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
