"""Enrol one saved frontal frame into MySQL so the device can recognise that person.

    python tools\\enroll_frame.py --frame ..\\data\\admin_frames\\frame_0078.jpg --name 本人 --staff-no LOCAL-DEMO
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from app.face import FaceEngine, decode_image  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frame", required=True)
    ap.add_argument("--name", default="本人")
    ap.add_argument("--staff-no", default="LOCAL-DEMO")
    ap.add_argument("--port", type=int, default=3307)
    ap.add_argument("--db", default="afs2")
    args = ap.parse_args()

    img = decode_image(Path(args.frame).read_bytes())
    if img is None:
        print("cannot decode frame")
        return 2

    engine = FaceEngine()
    face = engine.largest_face(img)
    if face is None:
        print("no face in frame")
        return 2
    print(f"face: box={face.bbox} score={face.score:.3f}")

    conn = pymysql.connect(host="127.0.0.1", port=args.port, user="root", password="",
                           database=args.db, charset="utf8mb4", autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SELECT StaffID FROM t_staff WHERE StaffNo=%s", (args.staff_no,))
        row = cur.fetchone()
        if row:
            staff_id = row[0]
            cur.execute("UPDATE t_staff SET StaffName=%s, IsResign=0, StaffType=0 WHERE StaffID=%s",
                        (args.name, staff_id))
            print(f"reuse existing staff {staff_id}")
        else:
            cur.execute("""INSERT INTO t_staff
                (StaffNo, StaffName, DepartmentID, InDate, BirthDate, ResignDate, UserID, StaffType, IsResign)
                VALUES (%s, %s, '1.1.', NOW(), NOW(), NOW(), 1, 0, 0)""",
                        (args.staff_no, args.name))
            staff_id = cur.lastrowid
            print(f"created staff {staff_id}")

        vec = face.embedding.astype("float32").tobytes()
        cur.execute("""INSERT INTO face_embedding (StaffID, FaceIndex, Source, Dim, Vec, UpdatedAt)
                       VALUES (%s, 1, 'onsite', %s, %s, NOW())
                       ON DUPLICATE KEY UPDATE Source='onsite', Dim=%s, Vec=%s, UpdatedAt=NOW()""",
                    (staff_id, int(face.embedding.shape[0]), vec,
                     int(face.embedding.shape[0]), vec))

    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM face_embedding")
        total = cur.fetchone()[0]
    conn.close()
    print(f"enrolled StaffID={staff_id} name={args.name}; face_embedding rows now {total}")
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
