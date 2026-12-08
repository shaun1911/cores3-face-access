"""Import the AFS MySQL dump (`t_staffphoto` + `t_staff`) into the face-access store.

    python afs_import.py --db data\\afs.db                         # enroll all
    python afs_import.py --eval-only --limit 300 --simulate-device # calibration
    python afs_import.py --eval-only --top-pairs 10                # duplicate hunt

Per staff row:
  * `Photo` (original JPEG)        -> enrolled embedding
  * `DownloadPhoto` (178x2xx JPEG) -> probe embedding, eval only (never enrolled)
  * person code = StaffID, name = StaffName, authorized = (IsResign == 0)

`--simulate-device` degrades the probe the way a CoreS3 capture would look
(face scaled to ~110 px, JPEG q=60), so the genuine distribution is honest about
what the camera will actually deliver.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.face import FaceEngine, cosine, decode_image  # noqa: E402
from app.store import Store  # noqa: E402

DUMP = ROOT / "data" / "afs_dump.sql"

ROW_RE = re.compile(
    rb"\((\d+),(0x[0-9A-Fa-f]+),(\d+),'([^']*)','([^']*)',(0x[0-9A-Fa-f]+),"
    rb"(?:NULL|'(?:[^'\\]|\\.)*'),(?:NULL|'(?:[^'\\]|\\.)*')\)"
)
STAFF_INSERT_RE = re.compile(rb"INSERT INTO `t_staff`[^;]*?VALUES", re.S)
STAFF_ROW_RE = re.compile(rb"\(([^()]*)\)", re.S)


# --------------------------------------------------------------------- t_staff
def _split_tuple(body: bytes) -> list[str | None]:
    out: list[str | None] = []
    buf: list[bytes] = []
    in_str = False
    i, n = 0, len(body)
    while i < n:
        c = body[i : i + 1]
        if in_str:
            if c == b"\\" and i + 1 < n:
                buf.append(body[i : i + 2])
                i += 2
                continue
            if c == b"'":
                in_str = False
                i += 1
                continue
            buf.append(c)
            i += 1
            continue
        if c == b"'":
            in_str = True
            i += 1
            continue
        if c == b",":
            out.append(_clean(b"".join(buf)))
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    out.append(_clean(b"".join(buf)))
    return out


def _clean(raw: bytes) -> str | None:
    s = raw.strip().decode("utf-8", "replace")
    if s.upper() == "NULL":
        return None
    return s.replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\").replace("\\n", " ")


def parse_staff(txt: bytes) -> dict[int, dict]:
    staff: dict[int, dict] = {}
    for ins in STAFF_INSERT_RE.finditer(txt):
        end = txt.find(b";\n", ins.end())
        block = txt[ins.end() : end if end > 0 else len(txt)]
        for m in STAFF_ROW_RE.finditer(block):
            vals = _split_tuple(m.group(1))
            if len(vals) < 11:
                continue
            try:
                sid = int(vals[0] or "")
            except ValueError:
                continue
            staff[sid] = {
                "staff_no": vals[1],
                "name": vals[4],
                "department": vals[6],
                "is_resign": int(vals[10] or 0),
                "position": vals[20] if len(vals) > 20 else None,
            }
    return staff


# --------------------------------------------------------------------- probes
def degrade_to_device(img: np.ndarray, engine: FaceEngine, target_face_px: int = 110, quality: int = 60):
    """Shrink the probe so the face is ~target_face_px tall, then JPEG it - the
    CoreS3/GC0308 capture at 0.8-1.2 m looks roughly like this."""
    faces = engine.detect(img)
    if not faces:
        return None
    bbox = max(faces, key=lambda f: f[0][2] * f[0][3])[0]
    face_h = max(float(bbox[3]), 1.0)
    scale = min(1.0, target_face_px / face_h)
    if scale < 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        return None
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def impostor_stats(mat: np.ndarray, block: int = 2048, top_pairs: int = 10, pairs_above: float = 0.55):
    """Per-row max impostor similarity, computed in blocks (15k^2 would be 900 MB).

    Also collects every cross-person pair at or above `pairs_above` (bounded to
    keep a pathologically dirty database from exhausting memory), which is what
    the duplicate report and the dedup mask need.
    """
    n = mat.shape[0]
    max_per_row = np.empty(n, dtype=np.float32)
    best: list[tuple[float, int, int]] = []
    dupes: list[tuple[float, int, int]] = []
    for start in range(0, n, block):
        stop = min(start + block, n)
        sims = mat[start:stop] @ mat.T
        rows = np.arange(stop - start)
        sims[rows, np.arange(start, stop)] = -1.0  # never count self
        max_per_row[start:stop] = sims.max(axis=1)
        if top_pairs:
            k = min(top_pairs, sims.shape[1] - 1)
            idx = np.argpartition(sims, -k, axis=1)[:, -k:]
            for r in range(stop - start):
                for c in idx[r]:
                    val = float(sims[r, c])
                    if val > 0:
                        best.append((val, int(start + r), int(c)))
        if pairs_above > 0 and len(dupes) < 20000:
            rr, cc = np.where(sims >= pairs_above)
            for r, c in zip(rr.tolist(), cc.tolist()):
                dupes.append((float(sims[r, c]), int(start + r), int(c)))
        del sims
    best.sort(reverse=True)
    dupes.sort(reverse=True)
    return max_per_row, best[:top_pairs], dupes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", default=str(DUMP))
    ap.add_argument("--db", default=str(ROOT / "data" / "afs.db"))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--eval", action="store_true")
    ap.add_argument("--eval-only", action="store_true")
    ap.add_argument("--simulate-device", action="store_true")
    ap.add_argument("--top-pairs", type=int, default=50)
    ap.add_argument("--dup-threshold", type=float, default=0.55)
    ap.add_argument("--report", default=str(ROOT / "data" / "afs_eval.json"))
    args = ap.parse_args()
    if args.eval_only:
        args.eval = True

    dump = Path(args.dump)
    if not dump.exists():
        print(f"dump not found: {dump}", file=sys.stderr)
        return 2

    t0 = time.time()
    txt = dump.read_bytes()
    staff = parse_staff(txt)
    print(f"t_staff: {len(staff)} rows parsed in {time.time()-t0:.1f}s")

    engine = FaceEngine()
    store = None if args.eval_only else Store(args.db)

    rows = 0
    ok = noface = baddecode = 0
    probe_ok = probe_noface = 0
    genuine: list[float] = []
    enrolled: list[tuple[int, np.ndarray]] = []
    probes: list[tuple[int, np.ndarray]] = []
    meta: list[dict] = []
    photo_dims: dict[str, int] = {}
    probe_dims: dict[str, int] = {}

    t0 = time.time()
    nbytes = len(txt)
    for m in ROW_RE.finditer(txt):
        if args.limit and rows >= args.limit:
            break
        rows += 1
        sid = int(m.group(1))
        info = staff.get(sid, {})
        photo = decode_image(bytes.fromhex(m.group(2)[2:].decode()))
        if photo is None:
            baddecode += 1
            continue
        d = f"{photo.shape[1]}x{photo.shape[0]}"
        photo_dims[d] = photo_dims.get(d, 0) + 1
        face = engine.largest_face(photo)
        if face is None:
            noface += 1
            continue
        ok += 1
        enrolled.append((sid, face.embedding))
        meta.append({"staff_id": sid, "name": info.get("name"),
                     "department": info.get("department"),
                     "authorized": 0 if info.get("is_resign") else 1})
        if store is not None:
            pid = store.upsert_person(str(sid), info.get("name"), not info.get("is_resign"))
            store.add_embedding(pid, face.embedding, source=f"afs:{sid}")

        if args.eval:
            probe_img = decode_image(bytes.fromhex(m.group(6)[2:].decode()))
            if probe_img is not None and args.simulate_device:
                probe_img = degrade_to_device(probe_img, engine)
            if probe_img is not None:
                pd = f"{probe_img.shape[1]}x{probe_img.shape[0]}"
                probe_dims[pd] = probe_dims.get(pd, 0) + 1
                pface = engine.largest_face(probe_img)
                if pface is not None:
                    probe_ok += 1
                    genuine.append(cosine(face.embedding, pface.embedding))
                    probes.append((sid, pface.embedding))
                else:
                    probe_noface += 1

        if rows % 500 == 0:
            pct = 100.0 * m.start() / nbytes
            print(f"  {rows} rows ({pct:.0f}%), enrolled={ok}, no_face={noface}, "
                  f"{time.time()-t0:.0f}s", flush=True)

    elapsed = time.time() - t0
    print(f"\nprocessed {rows} rows in {elapsed:.1f}s")
    print(f"  photo   : ok={ok} no_face={noface} decode_fail={baddecode}")
    print(f"  probes  : ok={probe_ok} no_face={probe_noface}")
    print(f"  photo sizes: {dict(sorted(photo_dims.items(), key=lambda kv: -kv[1])[:6])}")
    print(f"  probe sizes: {dict(sorted(probe_dims.items(), key=lambda kv: -kv[1])[:6])}")

    report: dict = {
        "rows": rows, "enrolled": ok, "photo_no_face": noface, "decode_fail": baddecode,
        "probe_ok": probe_ok, "probe_no_face": probe_noface,
        "simulate_device": bool(args.simulate_device),
        "photo_dims": photo_dims, "probe_dims": probe_dims,
    }

    if args.eval and probes:
        mat = np.stack([e for _, e in enrolled])
        index_of = {sid: i for i, (sid, _) in enumerate(enrolled)}

        # ---- step 1: find duplicate records (same face on two StaffIDs) ----
        dup_pairs, best, raw_dups = impostor_stats(mat, top_pairs=args.top_pairs,
                                                  pairs_above=args.dup_threshold)
        # raw_dups carries both directions; keep that for masking (a probe can be
        # either side of the pair) but report each pair once.
        dup_of: dict[int, set[int]] = {}
        for s, i, j in raw_dups:
            dup_of.setdefault(i, set()).add(j)
        seen: set[tuple[int, int]] = set()
        dups = []
        for s, i, j in raw_dups:
            key = (min(i, j), max(i, j))
            if key in seen:
                continue
            seen.add(key)
            dups.append((i, j, s))
        report["duplicate_count"] = len(dups)
        report["duplicate_candidates"] = [
            {"similarity": round(s, 4), "a": meta[i], "b": meta[j]} for i, j, s in dups
        ]
        if dups:
            print(f"\nPossible duplicate records (same face on multiple StaffID, sim >= {args.dup_threshold}):")
            for i, j, s in dups:
                print(f"  {s:.3f}  {meta[i]['staff_id']}({meta[i]['name']}) <-> "
                      f"{meta[j]['staff_id']}({meta[j]['name']})")

        # ---- step 2: each device-size probe vs the whole gallery ----
        pmat = np.stack([e for _, e in probes])
        pidx = np.array([index_of[sid] for sid, _ in probes])
        genuine = np.empty(len(probes), dtype=np.float32)
        imp = np.empty(len(probes), dtype=np.float32)
        imp_dedup = np.empty(len(probes), dtype=np.float32)
        misses: list[dict] = []
        block = 1024
        for start in range(0, len(probes), block):
            stop = min(start + block, len(probes))
            sims = pmat[start:stop] @ mat.T
            for r in range(stop - start):
                i = pidx[start + r]
                row = sims[r].copy()
                g = float(row[i])
                pred = int(np.argmax(row))  # top-1 BEFORE masking self
                pred_sim = float(row[pred])
                row[i] = -1.0
                genuine[start + r] = g
                imp[start + r] = float(row.max())
                for d in dup_of.get(i, ()):
                    row[d] = -1.0
                imp_dedup[start + r] = float(row.max()) if row.size else -1.0
                if pred != i:
                    misses.append(
                        {
                            "true_staff_id": probes[start + r][0],
                            "predicted_staff_id": enrolled[pred][0],
                            "true_name": meta[i].get("name"),
                            "predicted_name": meta[pred].get("name"),
                            "genuine_sim": round(g, 4),
                            "predicted_sim": round(pred_sim, 4),
                        }
                    )
            del sims

        rank1 = float((genuine >= imp).mean())
        report["genuine"] = {
            "n": int(genuine.size), "mean": float(genuine.mean()),
            "p1": float(np.percentile(genuine, 1)), "p5": float(np.percentile(genuine, 5)),
            "min": float(genuine.min()),
        }
        report["impostor"] = {
            "mean": float(imp.mean()), "p50": float(np.percentile(imp, 50)),
            "p99": float(np.percentile(imp, 99)), "p99.9": float(np.percentile(imp, 99.9)),
            "max": float(imp.max()),
        }
        report["impostor_dedup"] = {
            "p99": float(np.percentile(imp_dedup, 99)),
            "p99.9": float(np.percentile(imp_dedup, 99.9)), "max": float(imp_dedup.max()),
        }
        report["rank1"] = rank1
        report["staff_id_accuracy"] = 1.0 - len(misses) / max(len(probes), 1)
        report["staff_id_misses"] = misses
        print(f"\nStaffID 命中率: {(1-len(misses)/max(len(probes),1))*100:.2f}%  "
              f"({len(misses)}/{len(probes)} 认错)")
        if misses:
            print("  认错的样本：")
            for m in misses:
                print(f"    真实 {m['true_staff_id']}[{m['true_name']}] -> 判成 "
                      f"{m['predicted_staff_id']}[{m['predicted_name']}]  "
                      f"本人分={m['genuine_sim']} 误判分={m['predicted_sim']}")
        print(f"\nGenuine (device probe vs own photo) cos: n={genuine.size} mean={genuine.mean():.3f} "
              f"p1={np.percentile(genuine,1):.3f} p5={np.percentile(genuine,5):.3f} "
              f"min={genuine.min():.3f}")
        print(f"Impostor cos (raw)               : p99={np.percentile(imp,99):.3f} "
              f"p99.9={np.percentile(imp,99.9):.3f} max={imp.max():.3f}")
        print(f"Impostor cos (duplicates removed): p99={np.percentile(imp_dedup,99):.3f} "
              f"p99.9={np.percentile(imp_dedup,99.9):.3f} max={imp_dedup.max():.3f}")
        print(f"Rank-1 accuracy: {rank1*100:.2f}%")

        print(f"\n{'thr':>5} {'FAR(raw)':>11} {'FAR(dedup)':>11} {'FRR':>9} {'misID':>9}")
        table = []
        for th in [0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75]:
            far = float((imp >= th).mean())
            far_d = float((imp_dedup >= th).mean())
            frr = float((genuine < th).mean())
            mis = float(((imp >= th) & (imp > genuine)).mean())
            table.append({"threshold": th, "far": far, "far_dedup": far_d, "frr": frr, "misid": mis})
            print(f"  {th:.2f} {far*100:10.3f}% {far_d*100:10.3f}% {frr*100:8.3f}% {mis*100:8.3f}%")
        report["thresholds"] = table

    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nreport -> {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

