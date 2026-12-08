"""Grid-search the two things that are easy to get wrong: keypoint order and RGB/BGR."""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
from app.face import ARCFACE_DST, FaceEngine  # noqa: E402

MODELS = ROOT / "models"
sess = ort.InferenceSession(str(MODELS / "w600k_mbf.onnx"), providers=["CPUExecutionProvider"])
inp = sess.get_inputs()[0].name
eng = FaceEngine()

imgs = {n: cv2.imread(str(ROOT / "samples" / n)) for n in ["obama.jpg", "obama2.jpg", "biden.jpg"]}
kps = {n: eng.detect(img)[0][2] for n, img in imgs.items()}


def embed(aligned: np.ndarray, swap_rb: bool) -> np.ndarray:
    x = cv2.cvtColor(aligned, cv2.COLOR_BGR2RGB) if swap_rb else aligned
    b = (x.astype(np.float32) - 127.5) / 127.5
    b = np.transpose(b, (2, 0, 1))[None, ...]
    v = sess.run(None, {inp: b})[0].reshape(-1)
    return v / (np.linalg.norm(v) or 1.0)


for order_name, order in [("raw", [0, 1, 2, 3, 4]), ("swap", [1, 0, 2, 4, 3])]:
    for swap_rb in (False, True):
        embs = {}
        for n in imgs:
            src = kps[n][order]
            m, _ = cv2.estimateAffinePartial2D(src, ARCFACE_DST, method=cv2.LMEDS)
            aligned = cv2.warpAffine(imgs[n], m, (112, 112))
            embs[n] = embed(aligned, swap_rb)
        same = float(np.dot(embs["obama.jpg"], embs["obama2.jpg"]))
        d1 = float(np.dot(embs["obama.jpg"], embs["biden.jpg"]))
        d2 = float(np.dot(embs["obama2.jpg"], embs["biden.jpg"]))
        gap = same - max(d1, d2)
        print(f"order={order_name:4s} swapRB={swap_rb!s:5s} same={same:+.3f} diff=({d1:+.3f},{d2:+.3f}) gap={gap:+.3f}")
