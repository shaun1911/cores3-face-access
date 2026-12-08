"""Top-1 identity for one saved frame, joined with the employee table."""
import sys
from pathlib import Path

import numpy as np
import pymysql

ROOT = Path(r"F:\M5Stack\face-access")
sys.path.insert(0, str(ROOT / "server"))
from app.face import FaceEngine, decode_image  # noqa: E402

frame = ROOT / "data" / "admin_frames" / "frame_0138.jpg"
eng = FaceEngine()
face = eng.largest_face(decode_image(frame.read_bytes()))

conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="", database="afs2")
cur = conn.cursor()
cur.execute("""SELECT e.StaffID, s.StaffName, s.StaffNo, e.Vec
               FROM face_embedding e LEFT JOIN t_staff s ON s.StaffID = e.StaffID""")
best = {}
for sid, name, no, raw in cur.fetchall():
    sim = float(np.frombuffer(raw, dtype="float32") @ face.embedding)
    if sid not in best or sim > best[sid][0]:
        best[sid] = (sim, name, no)
conn.close()

print(f"frame: {frame.name}")
for sid, (sim, name, no) in sorted(best.items(), key=lambda kv: -kv[1][0])[:3]:
    print(f"  StaffID {sid:6d}  {name}  {no}  sim={sim:.4f}")
