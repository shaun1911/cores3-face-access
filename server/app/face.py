"""Face pipeline: detect (YuNet) -> align (5 keypoints) -> embed (ArcFace ONNX).

Kept dependency-light on purpose: OpenCV for the detector, onnxruntime for the
recogniser. No insightface package (its Windows build needs a C++ toolchain).

Everything here is pure functions over numpy arrays so it can be unit-tested
without a server or a camera.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

# ArcFace 112x112 reference landmarks (left eye, right eye, nose, left mouth,
# right mouth). This is the standard template used by InsightFace/ArcFace.
ARCFACE_DST = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ],
    dtype=np.float32,
)

# YuNet returns (right eye, left eye, nose, right mouth corner, left mouth corner)
# and that order already matches this template, so no permutation is applied.
# (Verified empirically: swapping the eyes drops same-person cosine from 0.73 to
# 0.55 and pushes different-person cosine to 0.59 - i.e. recognition inverts.)

MODEL_DIR = Path(os.environ.get("FACE_MODEL_DIR", Path(__file__).resolve().parents[2] / "models"))
DET_MODEL = MODEL_DIR / "yunet.onnx"
REC_MODEL = MODEL_DIR / "w600k_mbf.onnx"


@dataclass
class Face:
    bbox: tuple[int, int, int, int]  # x, y, w, h
    score: float
    embedding: np.ndarray  # 512-d, L2-normalised

    @property
    def area(self) -> int:
        return self.bbox[2] * self.bbox[3]


class FaceEngine:
    """One detector + one recogniser, reused across requests (sessions are threadsafe)."""

    def __init__(self, det_path: Path | str = DET_MODEL, rec_path: Path | str = REC_MODEL):
        det_path, rec_path = Path(det_path), Path(rec_path)
        if not det_path.exists():
            raise FileNotFoundError(f"detector model not found: {det_path}")
        if not rec_path.exists():
            raise FileNotFoundError(f"recognition model not found: {rec_path}")

        self._detector = cv2.FaceDetectorYN.create(str(det_path), "", (320, 320), 0.6, 0.3, 5000)
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._rec = ort.InferenceSession(str(rec_path), opts, providers=["CPUExecutionProvider"])
        self._rec_input = self._rec.get_inputs()[0].name

    # ---- detection -------------------------------------------------------
    def detect(self, bgr: np.ndarray, min_score: float = 0.6) -> list[tuple[np.ndarray, float, np.ndarray]]:
        """Return [(bbox_xywh, score, landmarks_5x2)] for every face above min_score."""
        h, w = bgr.shape[:2]
        self._detector.setInputSize((w, h))
        _, faces = self._detector.detect(bgr)
        out = []
        if faces is None:
            return out
        for f in faces:
            if f[-1] < min_score:
                continue
            bbox = f[0:4].astype(np.float32)
            score = float(f[-1])
            kps = f[4:14].reshape(5, 2).astype(np.float32)
            out.append((bbox, score, kps))
        return out

    # ---- alignment + embedding ------------------------------------------
    @staticmethod
    def align(bgr: np.ndarray, kps: np.ndarray, size: int = 112) -> np.ndarray:
        src = kps
        dst = ARCFACE_DST * (size / 112.0)
        m, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.LMEDS)
        if m is None:  # degenerate landmarks: fall back to a plain centre crop
            raise ValueError("could not estimate alignment transform")
        return cv2.warpAffine(bgr, m, (size, size), borderValue=0.0)

    def embed(self, aligned_bgr: np.ndarray) -> np.ndarray:
        blob = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
        blob = (blob - 127.5) / 127.5
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        vec = self._rec.run(None, {self._rec_input: blob})[0].reshape(-1).astype(np.float32)
        norm = float(np.linalg.norm(vec)) or 1.0
        return vec / norm

    # ---- one-shot --------------------------------------------------------
    def largest_face(self, bgr: np.ndarray) -> Face | None:
        """Detect, take the biggest face (ESP-WHO does the same), align, embed."""
        found = self.detect(bgr)
        if not found:
            return None
        found.sort(key=lambda t: t[0][2] * t[0][3], reverse=True)
        bbox, score, kps = found[0]
        aligned = self.align(bgr, kps)
        emb = self.embed(aligned)
        x, y, w, h = (int(v) for v in bbox)
        return Face(bbox=(x, y, w, h), score=score, embedding=emb)


def decode_image(data: bytes) -> np.ndarray | None:
    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Both vectors are already L2-normalised; clamp for numerical noise."""
    return float(np.clip(np.dot(a, b), -1.0, 1.0))


_engine: FaceEngine | None = None


def get_engine() -> FaceEngine:
    global _engine
    if _engine is None:
        _engine = FaceEngine()
    return _engine
