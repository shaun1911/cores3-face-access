"""Population check for the relative rule.

Each person's cert embedding is used as a probe:
  - 'genuine' case: probe vs gallery INCLUDING themselves  (top1 should be self)
  - 'impostor' case: probe vs gallery WITHOUT themselves    (top1 is someone else)
Measures the top1-minus-top2 gap in both cases, i.e. how safe a gap rule is.
"""
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pymysql

ROOT = Path(r"F:\M5Stack\face-access")
sys.path.insert(0, str(ROOT / "server"))
from app.face import FaceEngine, decode_image  # noqa: E402

conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="", database="afs2",
                       charset="utf8mb4")
cur = conn.cursor()

# cert photo per person, embedded fresh (probes are independent of stored templates)
cur.execute("""SELECT p.StaffID, p.Photo FROM t_staffphoto p
               JOIN t_staff s ON s.StaffID = p.StaffID
               WHERE p.Photo IS NOT NULL AND s.StaffType = 0 AND s.IsResign = 0""")
blobs = cur.fetchall()

cur.execute("""SELECT e.StaffID, e.Vec FROM face_embedding e
               JOIN t_staff s ON s.StaffID = e.StaffID""")
per_person = defaultdict(list)
for sid, raw in cur.fetchall():
    per_person[sid].append(np.frombuffer(raw, dtype="float32"))
conn.close()

engine = FaceEngine()
probes = []
for sid, blob in blobs:
    img = decode_image(blob)
    if img is None:
        continue
    f = engine.largest_face(img)
    if f is not None:
        probes.append((sid, f.embedding))
print(f"probes (cert photos with a face): {len(probes)}")

people = list(per_person)
# pre-stack per person (template counts differ, so keep a list of arrays)
person_mat = {p: np.stack(per_person[p]) for p in people}

genuine_gaps, impostor_gaps = [], []
genuine_top1, impostor_top1 = [], []
for sid, probe in probes:
    # per-person best score
    scores = np.array([float(np.max(person_mat[p] @ probe)) for p in people])
    order = np.argsort(-scores)

    # genuine: include self
    if people[order[0]] == sid and scores[order[0]] > 0.3:
        genuine_top1.append(scores[order[0]])
        genuine_gaps.append(scores[order[0]] - scores[order[1]])

    # impostor: exclude self
    mask = np.array([p != sid for p in people])
    sc = scores[mask]
    ok = np.argsort(-sc)
    impostor_top1.append(sc[ok[0]])
    impostor_gaps.append(sc[ok[0]] - sc[ok[1]])

genuine_gaps = np.array(genuine_gaps)
impostor_gaps = np.array(impostor_gaps)
print(f"\ngenuine probes with self at #1: {len(genuine_gaps)}")
print(f"  self score   median={np.median(genuine_top1):.3f}")
print(f"  gap          median={np.median(genuine_gaps):.3f} p10={np.percentile(genuine_gaps,10):.3f}")
print(f"\nimpostor probes: {len(impostor_gaps)}")
print(f"  top1 (wrong) median={np.median(impostor_top1):.3f} p95={np.percentile(impostor_top1,95):.3f}")
print(f"  gap          median={np.median(impostor_gaps):.3f} p95={np.percentile(impostor_gaps,95):.3f} "
      f"max={impostor_gaps.max():.3f}")

print("\nrule: accept if top1 >= A and gap >= G")
for a in (0.45, 0.50, 0.55, 0.60, 0.65):
    for g in (0.05, 0.08, 0.10):
        fa = np.mean((impostor_top1 >= a) & (impostor_gaps >= g))
        print(f"  A={a:.2f} G={g:.2f}: false-accept on {len(impostor_gaps)} probes = {100*fa:.1f}%")
