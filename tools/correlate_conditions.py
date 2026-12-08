"""Correlate genuine score with capture conditions (face size fraction, brightness, blur)."""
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
cert_img = decode_image(cur.fetchone()[0])
conn.close()

engine = FaceEngine()
cert = engine.largest_face(cert_img).embedding

rows = []
for p in sorted((ROOT / "data" / "admin_frames").glob("*.jpg")):
    img = decode_image(p.read_bytes())
    if img is None:
        continue
    f = engine.largest_face(img)
    if f is None:
        continue
    x, y, w, h = f.bbox
    frac = h / img.shape[0]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.Laplacian(gray, cv2.CV_64F).var()
    bright = float(gray.mean())
    sim = float(cert @ f.embedding)
    rows.append((sim, frac, bright, blur, p.name))

rows.sort(key=lambda r: r[0])
print(f"frames: {len(rows)}")
print("\nbest 5:")
for sim, frac, bright, blur, name in rows[-5:]:
    print(f"  sim={sim:.3f} faceH={frac*100:4.0f}% bright={bright:5.1f} sharp={blur:6.0f} {name}")
print("worst 5:")
for sim, frac, bright, blur, name in rows[:5]:
    print(f"  sim={sim:.3f} faceH={frac*100:4.0f}% bright={bright:5.1f} sharp={blur:6.0f} {name}")

arr = np.array([[r[0], r[1], r[2], r[3]] for r in rows])
labels = ["face height fraction", "brightness", "sharpness"]
print("\ncorrelation with similarity:")
for i, lab in enumerate(labels, start=1):
    print(f"  {lab:22s} r = {np.corrcoef(arr[:,0], arr[:,i])[0,1]:+.3f}")

bins = [(0.0, 0.45), (0.45, 0.6), (0.6, 0.75), (0.75, 1.01)]
print("\nsimilarity by face-size bucket:")
for lo, hi in bins:
    sel = arr[(arr[:, 1] >= lo) & (arr[:, 1] < hi)]
    if len(sel):
        print(f"  faceH {lo*100:3.0f}-{hi*100:3.0f}%: n={len(sel):3d} median sim={np.median(sel[:,0]):.3f}")
