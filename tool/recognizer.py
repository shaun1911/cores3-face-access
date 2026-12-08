"""Local recognition engine for the Windows admin app.

Reuses the exact pipeline already calibrated against the AFS dump
(server/app/face.py + server/app/store.py) but with no HTTP anywhere:
JPEG bytes in -> {"staff_id": ..., "status": ...} out.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from app.face import FaceEngine, decode_image  # noqa: E402
from app.store import Store  # noqa: E402

DEFAULT_DB = ROOT / "data" / "afs.db"


class Recognizer:
    def __init__(self, db_path: str | Path | None = None, threshold: float | None = None,
                 engine: FaceEngine | None = None):
        self.db_path = str(db_path or DEFAULT_DB)
        self.store = Store(self.db_path)
        if threshold is not None:
            self.store.threshold = threshold
        self.engine = engine or FaceEngine()

    @property
    def threshold(self) -> float:
        return self.store.threshold

    @property
    def gallery(self) -> tuple[int, int]:
        return self.store.person_count(), self.store.embedding_count()

    def identify(self, jpeg: bytes) -> dict:
        """The one call the serial worker needs."""
        t0 = time.perf_counter()
        out: dict = {
            "status": "no_face",
            "staff_id": None,
            "person_code": None,
            "person_name": None,
            "similarity": None,
            "authorized": False,
            "action": "none",
            "message": "",
            "ms": 0.0,
        }
        img = decode_image(jpeg)
        if img is None:
            out["status"] = "bad_image"
            out["message"] = "图片解码失败"
            out["ms"] = (time.perf_counter() - t0) * 1000
            return out

        face = self.engine.largest_face(img)
        if face is None:
            out["message"] = "画面里没有人脸"
            out["ms"] = (time.perf_counter() - t0) * 1000
            return out

        match, best_sim = self.store.identify(face.embedding)
        out["similarity"] = None if best_sim is None else round(best_sim, 4)
        if match is None:
            out["status"] = "unknown"
            out["action"] = "alarm"
            out["message"] = "未登记人脸"
        else:
            out["staff_id"] = int(match.code) if match.code.isdigit() else None
            out["person_code"] = match.code
            out["person_name"] = match.name
            out["similarity"] = round(match.similarity, 4)
            out["authorized"] = match.authorized
            if match.authorized:
                out["status"] = "authorized"
                out["action"] = "open"
                out["message"] = "已授权"
            else:
                out["status"] = "denied"
                out["action"] = "alarm"
                out["message"] = "未授权"
        out["ms"] = (time.perf_counter() - t0) * 1000
        return out
