"""Debug: dump landmarks + aligned crops so alignment problems are visible."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
from app.face import FaceEngine  # noqa: E402

OUT = ROOT / "tests" / "out"
OUT.mkdir(parents=True, exist_ok=True)

eng = FaceEngine()
for name in ["obama.jpg", "obama2.jpg", "biden.jpg"]:
    img = cv2.imread(str(ROOT / "samples" / name))
    found = eng.detect(img)
    print(f"\n{name}: {len(found)} face(s)")
    if not found:
        continue
    bbox, score, kps = found[0]
    print("  bbox", bbox, "score", round(score, 3))
    print("  kps ", np.round(kps, 1).tolist())
    vis = img.copy()
    for (x, y) in kps:
        cv2.circle(vis, (int(x), int(y)), 4, (0, 0, 255), -1)
    cv2.imwrite(str(OUT / f"{name}.kps.jpg"), vis)

    aligned = eng.align(img, kps)
    cv2.imwrite(str(OUT / f"{name}.aligned.png"), aligned)

    # Same warp but in the WRONG landmark order, to see if ordering is the bug.
    from app.face import ARCFACE_DST  # noqa: E402
    m, _ = cv2.estimateAffinePartial2D(kps, ARCFACE_DST, method=cv2.LMEDS)
    if m is not None:
        alt = cv2.warpAffine(img, m, (112, 112))
        cv2.imwrite(str(OUT / f"{name}.aligned_noswap.png"), alt)

print("\nwrote", OUT)
