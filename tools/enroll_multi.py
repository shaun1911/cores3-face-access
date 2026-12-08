"""Enrol several good central frames of the same person (multi-template).

    python tools\\enroll_multi.py --staff-id 17609 --top 4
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default=str(ROOT / "data" / "admin_frames"))
    ap.add_argument("--staff-id", type=int, required=True)
    ap.add_argument("--top", type=int, default=4)
    ap.add_argument("--port", type=int, default=3307)
    ap.add_argument("--db", default="afs2")
    args = ap.parse_args()

    engine = FaceEngine()
    candidates = []
    for path in sorted(Path(args.frames).glob("*.jpg")):
        img = decode_image(path.read_bytes())
        if img is None:
            continue
        face = engine.largest_face(img)
        if face is None:
            continue
        x, y, w, h = face.bbox
        if x < 6 or y < 6 or x + w > img.shape[1] - 6 or y + h > img.shape[0] - 6:
            continue          # 脸被切边，对齐会变形，不要
        if w < 100:
            continue          # 太小
        candidates.append((face.score * w, path.name, face.embedding, face.bbox, face.score))

    candidates.sort(reverse=True, key=lambda c: c[0])
    picked = candidates[: args.top]
    print(f"candidates: {len(candidates)}, picking {len(picked)}")
    for score, name, _vec, bbox, det in picked:
        print(f"  {name} det={det:.3f} bbox={bbox}")

    if not picked:
        print("no usable frame")
        return 2

    conn = pymysql.connect(host="127.0.0.1", port=args.port, user="root", password="",
                           database=args.db, charset="utf8mb4", autocommit=True)
    with conn.cursor() as cur:
        for idx, (_s, _n, vec, _b, _d) in enumerate(picked, start=1):
            raw = vec.astype("float32").tobytes()
            cur.execute("""INSERT INTO face_embedding (StaffID, FaceIndex, Source, Dim, Vec, UpdatedAt)
                           VALUES (%s, %s, 'onsite', %s, %s, NOW())
                           ON DUPLICATE KEY UPDATE Source='onsite', Dim=%s, Vec=%s, UpdatedAt=NOW()""",
                        (args.staff_id, idx, int(vec.shape[0]), raw, int(vec.shape[0]), raw))
        cur.execute("SELECT StaffID, StaffName, StaffNo FROM t_staff WHERE StaffID=%s", (args.staff_id,))
        row = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM face_embedding WHERE StaffID=%s", (args.staff_id,))
        n = cur.fetchone()[0]
    conn.close()

    print(f"enrolled {len(picked)} templates for StaffID={row[0]} {row[1]} ({row[2]}), total={n}")

    # 自检：所有帧对这套模板的最高分
    mat = np.stack([p[2] for p in picked])
    scores = []
    for path in sorted(Path(args.frames).glob("*.jpg")):
        img = decode_image(path.read_bytes())
        if img is None:
            continue
        face = engine.largest_face(img)
        if face is None:
            continue
        scores.append(float(np.max(mat @ face.embedding)))
    scores = np.array(scores)
    print(f"self-match over {len(scores)} frames: "
          f"p5={np.percentile(scores,5):.3f} median={np.median(scores):.3f} max={scores.max():.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
