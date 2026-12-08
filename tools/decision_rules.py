"""Compare decision rules on the same frames: absolute cosine vs top1/top2 gap vs z-norm."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pymysql

ROOT = Path(r"F:\M5Stack\face-access")
sys.path.insert(0, str(ROOT / "server"))
from app.face import FaceEngine, decode_image  # noqa: E402

STAFF = 10001
conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="", database="afs2",
                       charset="utf8mb4")
cur = conn.cursor()
cur.execute("SELECT Photo FROM t_staffphoto WHERE StaffID=%s AND Photo IS NOT NULL LIMIT 1", (STAFF,))
cert = FaceEngine().largest_face(decode_image(cur.fetchone()[0])).embedding

cur.execute("""SELECT e.StaffID, e.Vec FROM face_embedding e
               JOIN t_staff s ON s.StaffID = e.StaffID""")
ids, vecs = [], []
for sid, raw in cur.fetchall():
    ids.append(sid)
    vecs.append(np.frombuffer(raw, dtype="float32"))
conn.close()

# one vector per person (max over their templates happens at compare time)
from collections import defaultdict
per_person = defaultdict(list)
for sid, v in zip(ids, vecs):
    per_person[sid].append(v)
people = list(per_person)
gal = np.stack([np.max(np.stack(per_person[p]) @ cert) * 0 + np.stack(per_person[p])[0] for p in people])

engine = FaceEngine()
rows = []
for p in sorted((ROOT / "data" / "admin_frames").glob("*.jpg")):
    img = decode_image(p.read_bytes())
    if img is None:
        continue
    f = engine.largest_face(img)
    if f is None:
        continue
    x, y, w, h = f.bbox
    if h / img.shape[0] < 0.55 or float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean()) > 100:
        continue

    best = {}
    for sid in people:
        best[sid] = max(float(t @ f.embedding) for t in per_person[sid])
    ordered = sorted(best.items(), key=lambda kv: -kv[1])
    top1_id, top1 = ordered[0]
    top2 = ordered[1][1]
    allv = np.array([v for _k, v in ordered])
    z = (top1 - allv.mean()) / (allv.std() + 1e-9)
    self_sim = best[STAFF]
    other_max = max(v for k, v in best.items() if k != STAFF)
    rows.append({
        "name": p.name,
        "top1_is_self": top1_id == STAFF,
        "self": self_sim,
        "other_max": other_max,
        "gap": top1 - top2,
        "self_gap": self_sim - other_max,
        "z": z,
    })

self_ok = [r for r in rows if r["self"] >= r["other_max"]]
print(f"clean frames: {len(rows)}, his own template ranked #1 in {len(self_ok)} "
      f"({100*len(self_ok)/max(1,len(rows)):.0f}%)")

def stats(key, sel=None):
    vals = np.array([r[key] for r in (sel if sel is not None else rows)])
    return f"median={np.median(vals):+.3f} p10={np.percentile(vals,10):+.3f} " \
           f"p90={np.percentile(vals,90):+.3f} min={vals.min():+.3f}"

print("\nabsolute self score :", stats("self"))
print("best other score    :", stats("other_max"))
print("top1 - top2 gap     :", stats("gap"))
print("self - other_max gap:", stats("self_gap"))
print("z of top1           :", stats("z"))

print("\nrule sweep (accept if self>=A and self-other_max>=G):")
for a in (0.40, 0.45, 0.50):
    for g in (0.05, 0.10, 0.15, 0.20):
        ok = sum(1 for r in rows if r["self"] >= a and r["self_gap"] >= g)
        print(f"  A={a:.2f} G={g:.2f}: {100*ok/len(rows):5.1f}% of his frames accepted")
