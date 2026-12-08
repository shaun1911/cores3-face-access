"""Correct experiment for "which source should we enrol?"

Probe = one live face capture (t_staffface.FaceImage) - that is what the CoreS3 will send.
Two galleries are compared on the same probes:
  A. live captures of everyone else   (leave-one-out inside t_staffface)
  B. legacy certificate photos        (t_staffphoto.Photo, downsized like a device frame)
Plus the old baseline: probe = DownloadPhoto (certificate at device size) vs certificate gallery.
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


def conn(db: str, port: int):
    return pymysql.connect(host="127.0.0.1", port=port, user="root", password="",
                           database=db, charset="utf8mb4", autocommit=True)


def embed(engine, blob):
    img = decode_image(blob) if blob else None
    if img is None:
        return None
    face = engine.largest_face(img)
    return face.embedding if face is not None else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="afs2")
    ap.add_argument("--port", type=int, default=3307)
    args = ap.parse_args()
    c = conn(args.db, args.port)
    engine = FaceEngine()

    # ---- load live captures ----
    with c.cursor() as cur:
        cur.execute("""SELECT f.StaffID, f.FaceIndex, f.FaceImage FROM t_staffface f
                       ORDER BY f.StaffID, f.FaceIndex""")
        raw = [(r[0], int(r[1]), bytes(r[2]) if r[2] else None) for r in cur.fetchall()]

    live = []  # (staff, index, embedding)
    for sid, idx, blob in raw:
        img = decode_image(blob)
        if img is None:
            continue
        face = engine.largest_face(img)
        if face is None:
            continue
        live.append((sid, idx, face.embedding))
    print(f"live captures usable: {len(live)} over {len({s for s, _, _ in live})} people")

    # ---- load certificate photos + device-size versions ----
    ids = tuple({s for s, _, _ in live})
    with c.cursor() as cur:
        fmt = ",".join(["%s"] * len(ids))
        cur.execute(f"SELECT StaffID, Photo, DownloadPhoto FROM t_staffphoto WHERE StaffID IN ({fmt})", ids)
        photos = {r[0]: (bytes(r[1]) if r[1] else None, bytes(r[2]) if r[2] else None) for r in cur.fetchall()}
    cert = {}
    for sid, (photo, _dl) in photos.items():
        v = embed(engine, photo)
        if v is not None:
            cert[sid] = v
    device_size = {}
    for sid, (_p, dl) in photos.items():
        v = embed(engine, dl)
        if v is not None:
            device_size[sid] = v
    print(f"certificate gallery: {len(cert)}, device-size probes: {len(device_size)}")

    def rank1(probes, gallery):
        hit = 0
        sims = []
        for sid, vec in probes:
            best_id, best = None, -1.0
            for gid, gvec in gallery.items():
                s = float(np.dot(gvec, vec))
                if s > best:
                    best, best_id = s, gid
            sims.append(best)
            if best_id == sid:
                hit += 1
        return hit, len(probes), float(np.mean(sims)) if sims else 0.0

    # A. live-vs-live, leave-one-out: each capture is a probe against everyone else's captures
    by_person = defaultdict(list)
    for sid, idx, vec in live:
        by_person[sid].append(vec)
    loo_hit = loo_total = 0
    loo_sims = []
    for sid, vecs in by_person.items():
        if len(vecs) < 2:
            continue
        for k, probe in enumerate(vecs):
            others = defaultdict(list)
            for s2, vecs2 in by_person.items():
                for j, v2 in enumerate(vecs2):
                    if s2 == sid and j == k:
                        continue
                    others[s2].append(v2)
            g = {s2: np.array(vs) for s2, vs in others.items()}
            best_id, best = None, -1.0
            for gid, mat in g.items():
                s = float(np.max(mat @ probe))
                if s > best:
                    best, best_id = s, gid
            loo_total += 1
            loo_sims.append(best)
            if best_id == sid:
                loo_hit += 1
    if loo_total:
        print(f"\n[A] 现场采集 probe vs 现场采集 gallery（留一法）: "
              f"{loo_hit}/{loo_total} = {100*loo_hit/loo_total:.1f}%  mean_sim={np.mean(loo_sims):.3f}")

    # B. live capture as probe vs certificate gallery
    probes_b = [(sid, vec) for sid, _, vec in live if sid in cert]
    hit, total, mean_sim = rank1(probes_b, cert)
    if total:
        print(f"[B] 现场采集 probe vs 证件照 gallery        : "
              f"{hit}/{total} = {100*hit/total:.1f}%  mean_sim={mean_sim:.3f}")

    # C. baseline: device-size certificate vs certificate gallery (the old flow)
    probes_c = [(sid, vec) for sid, vec in device_size.items() if sid in cert]
    hit, total, mean_sim = rank1(probes_c, cert)
    if total:
        print(f"[C] 证件照降采样 probe vs 证件照 gallery    : "
              f"{hit}/{total} = {100*hit/total:.1f}%  mean_sim={mean_sim:.3f}")

    # D. device-size certificate vs live-capture gallery
    live_gallery = {sid: np.array(vs) for sid, vs in by_person.items()}
    hit = total = 0
    sims = []
    for sid, vec in device_size.items():
        if sid not in live_gallery:
            continue
        best_id, best = None, -1.0
        for gid, mat in live_gallery.items():
            s = float(np.max(mat @ vec))
            if s > best:
                best, best_id = s, gid
        total += 1
        sims.append(best)
        if best_id == sid:
            hit += 1
    if total:
        print(f"[D] 证件照降采样 probe vs 现场采集 gallery  : "
              f"{hit}/{total} = {100*hit/total:.1f}%  mean_sim={np.mean(sims):.3f}")

    # ---- E. union gallery (certificate photo + live captures, multi-template) ----
    live_by = defaultdict(list)
    for sid, idx, vec in live:
        live_by[sid].append((idx, vec))
    all_ids = set(cert) | set(live_by)

    hit = total = 0
    sims = []
    for sid, idx, probe in live:            # live probe, leave-one-out on own templates
        best_id, best = None, -1.0
        for gid in all_ids:
            cands = []
            if gid in cert:
                cands.append(cert[gid])
            for j, v in live_by.get(gid, ()):
                if gid == sid and j == idx:
                    continue
                cands.append(v)
            if not cands:
                continue
            s = max(float(np.dot(v, probe)) for v in cands)
            if s > best:
                best, best_id = s, gid
        total += 1
        sims.append(best)
        if best_id == sid:
            hit += 1
    print(f"[E1] 现场采集 probe vs 合并 gallery(证件照+采集): "
          f"{hit}/{total} = {100*hit/total:.1f}%  mean_sim={np.mean(sims):.3f}")

    hit = total = 0
    sims = []
    for sid, vec in device_size.items():
        if sid not in all_ids:
            continue
        best_id, best = None, -1.0
        for gid in all_ids:
            cands = []
            if gid in cert:
                cands.append(cert[gid])
            cands.extend(v for _, v in live_by.get(gid, ()))
            if not cands:
                continue
            s = max(float(np.dot(v, vec)) for v in cands)
            if s > best:
                best, best_id = s, gid
        total += 1
        sims.append(best)
        if best_id == sid:
            hit += 1
    print(f"[E2] 证件照降采样 probe vs 合并 gallery        : "
          f"{hit}/{total} = {100*hit/total:.1f}%  mean_sim={np.mean(sims):.3f}")

    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
