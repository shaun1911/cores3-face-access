"""Genuine vs impostor on clean frames only (drop overexposed/glare false detections),
then compute what threshold would actually work.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import pymysql

ROOT = Path(r"F:\M5Stack\face-access")
sys.path.insert(0, str(ROOT / "server"))
from app.face import FaceEngine, decode_image  # noqa: E402

STAFF = 10001
conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="", database="afs2")
cur = conn.cursor()
cur.execute("SELECT Photo FROM t_staffphoto WHERE StaffID=%s AND Photo IS NOT NULL LIMIT 1", (STAFF,))
cert = FaceEngine().largest_face(decode_image(cur.fetchone()[0])).embedding
cur.execute("SELECT StaffID, Vec FROM face_embedding WHERE StaffID<>%s", (STAFF,))
others = np.stack([np.frombuffer(r[1], dtype="float32") for r in cur.fetchall()])
conn.close()

engine = FaceEngine()
genuine, impostor = [], []
kept = 0
for p in sorted((ROOT / "data" / "admin_frames").glob("*.jpg")):
    img = decode_image(p.read_bytes())
    if img is None:
        continue
    f = engine.largest_face(img)
    if f is None:
        continue
    x, y, w, h = f.bbox
    frac = h / img.shape[0]
    bright = float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean())
    # a real close-up face: big and not blown out
    if frac < 0.55 or bright > 100:
        continue
    kept += 1
    genuine.append(float(cert @ f.embedding))
    impostor.append(float(np.max(others @ f.embedding)))

genuine = np.array(genuine)
impostor = np.array(impostor)
print(f"clean frames: {kept}")
print(f"genuine  (same person, vs AFS photo): median={np.median(genuine):.3f} "
      f"p10={np.percentile(genuine,10):.3f} p90={np.percentile(genuine,90):.3f} max={genuine.max():.3f}")
print(f"impostor (vs other 401 people)      : median={np.median(impostor):.3f} "
      f"p90={np.percentile(impostor,90):.3f} max={impostor.max():.3f}")

print("\nthreshold sweep on these frames:")
print("  thr   genuine accepted   impostor rejected")
for thr in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
    print(f"  {thr:.2f}  {100*np.mean(genuine>=thr):6.0f}%            {100*np.mean(impostor<thr):6.0f}%")


# two-frame confirmation: does requiring two consecutive frames above thr help?
print("\nTWO consecutive frames above thr (per-frame rates squared):")
for thr in (0.50, 0.55, 0.60):
    g = np.mean(genuine >= thr) ** 2
    i = np.mean(impostor >= thr) ** 2
    print(f"  {thr:.2f}  accept={100*g:5.1f}%  false-accept={100*i:5.1f}%")
