"""Does preprocessing close the domain gap between device frames and the AFS photo?

Tests: none / CLAHE / CLAHE+sharpen / upscale x2 before alignment.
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
cert_img = decode_image(cur.fetchone()[0])
cur.execute("SELECT StaffID, Vec FROM face_embedding WHERE StaffID<>%s", (STAFF,))
others = [(r[0], np.frombuffer(r[1], dtype="float32")) for r in cur.fetchall()]
conn.close()

engine = FaceEngine()
cert = engine.largest_face(cert_img).embedding
other_mat = np.stack([v for _i, v in others])

clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))


def variants(img):
    yield "none", img
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = clahe.apply(lab[:, :, 0])
    eq = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    yield "clahe", eq
    blur = cv2.GaussianBlur(eq, (0, 0), 1.2)
    sharp = cv2.addWeighted(eq, 1.6, blur, -0.6, 0)
    yield "clahe+sharp", sharp
    yield "x2", cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)


frames = []
for p in sorted((ROOT / "data" / "admin_frames").glob("*.jpg")):
    img = decode_image(p.read_bytes())
    if img is None:
        continue
    f = engine.largest_face(img)
    if f is None:
        continue
    frames.append(img)
print(f"frames with a face: {len(frames)}")

for name, _ in variants(frames[0]):
    genuine, impostor = [], []
    for img in frames:
        for vname, v in variants(img):
            if vname != name:
                continue
            f = engine.largest_face(v)
            if f is None:
                continue
            genuine.append(float(f.embedding @ cert))
            impostor.append(float(np.max(other_mat @ f.embedding)))
    genuine = np.array(genuine)
    impostor = np.array(impostor)
    print(f"{name:12s} genuine median={np.median(genuine):.3f} p90={np.percentile(genuine,90):.3f} "
          f"max={genuine.max():.3f} | impostor median={np.median(impostor):.3f} max={impostor.max():.3f}")
