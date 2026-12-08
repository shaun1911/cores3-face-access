"""Persistence + matching for the face-access server.

SQLite is enough for this scale (100-1000 people x a few enrolled photos each):
one file, zero setup, and the whole embedding index is ~a few MB in RAM.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

DEFAULT_DB = Path(os.environ.get("FACE_DB", Path(__file__).resolve().parents[1] / ".." / "data" / "face_access.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    uid           TEXT PRIMARY KEY,
    serial        TEXT UNIQUE,
    name          TEXT,
    token_sha256  TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT,
    seen_count    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS persons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT UNIQUE NOT NULL,
    name        TEXT,
    authorized  INTEGER NOT NULL DEFAULT 1,
    note        TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS face_embeddings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id   INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    embedding   BLOB NOT NULL,
    dim         INTEGER NOT NULL,
    source      TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_uid  TEXT,
    person_id   INTEGER,
    similarity  REAL,
    decision    TEXT NOT NULL,
    detail      TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_emb_person ON face_embeddings(person_id);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(created_at DESC);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class Device:
    uid: str
    serial: str | None
    name: str | None
    created_at: str
    last_seen_at: str | None
    seen_count: int


@dataclass
class Match:
    person_id: int
    code: str
    name: str | None
    authorized: bool
    similarity: float


class Store:
    def __init__(self, db_path: Path | str = DEFAULT_DB, threshold: float = 0.55):
        """threshold default matches the AFS calibration (docs/AFS-DATA.md).

        On 2066 real enrolled faces: impostor max 0.566, genuine min 0.579, so
        0.55 is the last value that still passes every genuine probe.
        """
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.threshold = threshold
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()
        self._index: np.ndarray | None = None
        self._index_meta: list[tuple[int, str, str | None, int]] = []  # person_id, code, name, authorized
        self._index_key: tuple | None = None
        self._index = None

    # ---------------- devices ----------------
    def register_device(
        self, serial: str | None, name: str | None, rotate: bool = True
    ) -> tuple[Device, str | None]:
        """Create or reuse a device. Returns (device, plaintext_token or None)."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM devices WHERE serial = ?", (serial,)).fetchone() if serial else None
            if row is None and not serial:
                # anonymous registration: always a fresh device
                uid = secrets.token_hex(8)
                token = secrets.token_urlsafe(24)
                self._conn.execute(
                    "INSERT INTO devices(uid, serial, name, token_sha256, created_at) VALUES(?,?,?,?,?)",
                    (uid, None, name, hash_token(token), utcnow()),
                )
                self._conn.commit()
                dev = Device(uid, None, name, utcnow(), None, 0)
                return dev, token

            if row is not None:
                uid = row["uid"]
                if rotate:
                    token = secrets.token_urlsafe(24)
                    self._conn.execute(
                        "UPDATE devices SET token_sha256=?, name=COALESCE(?,name) WHERE uid=?",
                        (hash_token(token), name, uid),
                    )
                else:
                    token = None
                self._conn.commit()
                row = self._conn.execute("SELECT * FROM devices WHERE uid=?", (uid,)).fetchone()
                return self._row_to_device(row), token

            uid = secrets.token_hex(8)
            token = secrets.token_urlsafe(24)
            self._conn.execute(
                "INSERT INTO devices(uid, serial, name, token_sha256, created_at) VALUES(?,?,?,?,?)",
                (uid, serial, name, hash_token(token), utcnow()),
            )
            self._conn.commit()
            return Device(uid, serial, name, utcnow(), None, 0), token

    def device_by_uid(self, uid: str) -> Device | None:
        row = self._conn.execute("SELECT * FROM devices WHERE uid=?", (uid,)).fetchone()
        return self._row_to_device(row) if row else None

    def check_token(self, uid: str, token: str) -> bool:
        row = self._conn.execute("SELECT token_sha256 FROM devices WHERE uid=?", (uid,)).fetchone()
        if not row:
            return False
        return secrets.compare_digest(row["token_sha256"], hash_token(token))

    def touch_device(self, uid: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE devices SET last_seen_at=?, seen_count=seen_count+1 WHERE uid=?", (utcnow(), uid)
            )
            self._conn.commit()

    def list_devices(self) -> list[Device]:
        rows = self._conn.execute("SELECT * FROM devices ORDER BY created_at DESC").fetchall()
        return [self._row_to_device(r) for r in rows]

    @staticmethod
    def _row_to_device(r: sqlite3.Row) -> Device:
        return Device(r["uid"], r["serial"], r["name"], r["created_at"], r["last_seen_at"], r["seen_count"])

    # ---------------- persons + embeddings ----------------
    def upsert_person(self, code: str, name: str | None = None, authorized: bool = True, note: str | None = None) -> int:
        with self._lock:
            row = self._conn.execute("SELECT id FROM persons WHERE code=?", (code,)).fetchone()
            if row:
                pid = row["id"]
                self._conn.execute(
                    "UPDATE persons SET name=COALESCE(?,name), authorized=?, note=COALESCE(?,note) WHERE id=?",
                    (name, 1 if authorized else 0, note, pid),
                )
            else:
                cur = self._conn.execute(
                    "INSERT INTO persons(code, name, authorized, note, created_at) VALUES(?,?,?,?,?)",
                    (code, name, 1 if authorized else 0, note, utcnow()),
                )
                pid = cur.lastrowid
            self._conn.commit()
            self._index = None
            return int(pid)

    def ensure_person(self, code: str) -> int:
        """Return the person id for `code`, creating it (authorised by default) if absent.

        Photo upload must not silently flip an existing person's authorisation
        state, so this deliberately does not update an existing row.
        """
        with self._lock:
            row = self._conn.execute("SELECT id FROM persons WHERE code=?", (code,)).fetchone()
            if row:
                return int(row["id"])
            cur = self._conn.execute(
                "INSERT INTO persons(code, name, authorized, created_at) VALUES(?,?,?,?)",
                (code, None, 1, utcnow()),
            )
            self._conn.commit()
            self._index = None
            return int(cur.lastrowid)
    def set_authorized(self, code: str, authorized: bool) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE persons SET authorized=? WHERE code=?", (1 if authorized else 0, code)
            )
            self._conn.commit()
            self._index = None
            return cur.rowcount > 0

    def add_embedding(self, person_id: int, embedding: np.ndarray, source: str | None = None) -> int:
        emb = np.asarray(embedding, dtype=np.float32).reshape(-1)
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO face_embeddings(person_id, embedding, dim, source, created_at) VALUES(?,?,?,?,?)",
                (person_id, emb.tobytes(), emb.shape[0], source, utcnow()),
            )
            self._conn.commit()
            self._index = None
            return int(cur.lastrowid)

    def list_persons(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT p.id, p.code, p.name, p.authorized, p.note, p.created_at,
                      COUNT(e.id) AS photos
               FROM persons p LEFT JOIN face_embeddings e ON e.person_id = p.id
               GROUP BY p.id ORDER BY p.code"""
        ).fetchall()
        return [dict(r) | {"authorized": bool(r["authorized"])} for r in rows]

    def person_count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0])

    def embedding_count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM face_embeddings").fetchone()[0])

    # ---------------- matching ----------------
    def _ensure_index(self) -> None:
        # Cheap change-detector: the index is rebuilt when embeddings/persons move.
        # This matters because the admin CLI writes to the same SQLite file from a
        # different process than the API server.
        key = tuple(
            self._conn.execute(
                """SELECT (SELECT COUNT(*) FROM face_embeddings),
                          (SELECT COALESCE(MAX(id),0) FROM face_embeddings),
                          (SELECT COALESCE(SUM(authorized),0) FROM persons),
                          (SELECT COUNT(*) FROM persons)"""
            ).fetchone()
        )
        if self._index is not None and self._index_key == key:
            return
        rows = self._conn.execute(
            """SELECT e.embedding, e.dim, p.id, p.code, p.name, p.authorized
               FROM face_embeddings e JOIN persons p ON p.id = e.person_id"""
        ).fetchall()
        if not rows:
            self._index = np.zeros((0, 0), dtype=np.float32)
            self._index_meta = []
            self._index_key = key
            return
        dim = rows[0]["dim"]
        vecs = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
        self._index = vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9)
        self._index_meta = [(r["id"], r["code"], r["name"], r["authorized"]) for r in rows]
        self._index_key = key

    def identify(self, embedding: np.ndarray) -> tuple[Match | None, float]:
        """Return (best match above threshold or None, best similarity overall)."""
        self._ensure_index()
        if self._index is None or self._index.shape[0] == 0:
            return None, 0.0
        q = np.asarray(embedding, dtype=np.float32).reshape(-1)
        q = q / max(float(np.linalg.norm(q)), 1e-9)
        sims = self._index @ q
        best = int(np.argmax(sims))
        best_sim = float(sims[best])
        if best_sim < self.threshold:
            return None, best_sim
        pid, code, name, authorized = self._index_meta[best]
        return Match(pid, code, name, bool(authorized), best_sim), best_sim

    # ---------------- events ----------------
    def log_event(self, device_uid: str | None, decision: str, person_id: int | None = None,
                  similarity: float | None = None, detail: dict | None = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO events(device_uid, person_id, similarity, decision, detail, created_at) VALUES(?,?,?,?,?,?)",
                (device_uid, person_id, similarity, decision, json.dumps(detail or {}, ensure_ascii=False), utcnow()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_events(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            """SELECT e.id, e.device_uid, e.person_id, e.similarity, e.decision, e.detail, e.created_at,
                      p.code AS person_code, p.name AS person_name
               FROM events e LEFT JOIN persons p ON p.id = e.person_id
               ORDER BY e.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d["detail"] or "{}")
            out.append(d)
        return out


