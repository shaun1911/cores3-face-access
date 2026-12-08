"""Smoke test: prove detect->align->embed actually separates identities.

Run:  python -m server.tests.face_smoke
(there is no server package __init__ requirement; this is a plain script)
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from app.face import FaceEngine, cosine  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def embed_file(engine: FaceEngine, path: Path):
    img = cv2.imread(str(path))
    if img is None:
        raise SystemExit(f"cannot read {path}")
    face = engine.largest_face(img)
    if face is None:
        raise SystemExit(f"no face detected in {path}")
    return face


def main() -> int:
    engine = FaceEngine()
    files = ["obama.jpg", "obama2.jpg", "biden.jpg"]
    embs = {}
    for name in files:
        f = embed_file(engine, SAMPLES / name)
        embs[name] = f.embedding
        print(f"{name:12s} bbox={f.bbox} det_score={f.score:.3f} dim={f.embedding.shape[0]}")

    pairs = [
        ("obama.jpg", "obama2.jpg", "same person (expect high)"),
        ("obama.jpg", "biden.jpg", "different people (expect low)"),
        ("obama2.jpg", "biden.jpg", "different people (expect low)"),
    ]
    ok = True
    for a, b, label in pairs:
        s = cosine(embs[a], embs[b])
        print(f"{a:12s} vs {b:12s}  cos={s:+.3f}   {label}")
        if "same" in label and s < 0.35:
            ok = False
        if "different" in label and s > 0.30:
            ok = False
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

