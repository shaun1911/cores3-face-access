"""HTTP API for the face-access system.

Two callers:
  * the PySide6 admin tool (LAN, admin token) - devices, persons, events
  * the CoreS3 device (LAN, per-device token) - /v1/recognize only

Image upload accepts either multipart (field ``image``) or JSON {"image_b64": "..."}.
The JSON form exists because cJSON + mbedtls base64 is trivial on the device side.
"""
from __future__ import annotations

import base64
import binascii
import os
import secrets
import uuid
from typing import Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from .face import decode_image, get_engine
from .store import DEFAULT_DB, Store, utcnow

ADMIN_TOKEN = os.environ.get("FACE_ADMIN_TOKEN", "")
# 0.55 comes from the AFS calibration (see docs/AFS-DATA.md): on 2066 real
# enrolled faces the impostor maximum is 0.566 and the genuine minimum 0.579
# (0.55 => FAR 0.1%, FRR 0; 0.60 => FAR 0, some FRR risk on poor captures).
SIM_THRESHOLD = float(os.environ.get("FACE_THRESHOLD", "0.55"))


# --------------------------------------------------------------------------- models
class RegisterIn(BaseModel):
    serial: str | None = Field(default=None, description="USB serial / chip side id")
    name: str | None = None
    rotate_token: bool = True


class RegisterOut(BaseModel):
    device_uid: str
    device_token: str | None
    serial: str | None
    name: str | None


class PersonIn(BaseModel):
    code: str
    name: str | None = None
    authorized: bool = True
    note: str | None = None


class AuthorizedIn(BaseModel):
    authorized: bool


class RecognizeOut(BaseModel):
    request_id: str
    status: str  # authorized | denied | unknown | no_face
    staff_id: int | None = None  # AFS StaffID (the identity that matters)
    person_code: str | None = None  # same value as text, for non-numeric ids
    person_name: str | None = None  # cosmetic only, never used for matching
    similarity: float | None = None
    alarm: bool = False
    action: str = "none"  # open | alarm | none
    message: str = ""


# --------------------------------------------------------------------------- helpers
def _admin_guard(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")) -> None:
    if not ADMIN_TOKEN:
        return  # auth disabled (default during LAN bring-up)
    if not x_admin_token or not secrets.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="bad admin token")


def _device_guard(request: Request, uid: str, token: str) -> Store:
    store: Store = request.app.state.store
    dev = store.device_by_uid(uid)
    if dev is None or not store.check_token(uid, token):
        raise HTTPException(status_code=401, detail="unknown device or bad token")
    store.touch_device(uid)
    return store


def _decision(store: Store, embedding, device_uid: str, detail: dict) -> RecognizeOut:
    match, best_sim = store.identify(embedding)
    rid = uuid.uuid4().hex
    if match is None:
        store.log_event(device_uid, "unknown", None, best_sim, detail)
        return RecognizeOut(
            request_id=rid,
            status="unknown",
            similarity=round(best_sim, 4),
            alarm=True,
            action="alarm",
            message="未登记人脸",
        )
    if match.authorized:
        store.log_event(device_uid, "authorized", match.person_id, match.similarity, detail)
        return RecognizeOut(
            request_id=rid,
            status="authorized",
            staff_id=int(match.code) if match.code.isdigit() else None,
            person_code=match.code,
            person_name=match.name,
            similarity=round(match.similarity, 4),
            alarm=False,
            action="open",
            message="已授权",
        )
    store.log_event(device_uid, "denied", match.person_id, match.similarity, detail)
    return RecognizeOut(
        request_id=rid,
        status="denied",
        staff_id=int(match.code) if match.code.isdigit() else None,
        person_code=match.code,
        person_name=match.name,
        similarity=round(match.similarity, 4),
        alarm=True,
        action="alarm",
        message="未授权",
    )


# --------------------------------------------------------------------------- app
def create_app(db_path: str | None = None) -> FastAPI:
    app = FastAPI(title="Face Access API", version="1.0.0")
    store = Store(db_path or os.environ.get("FACE_DB") or DEFAULT_DB, threshold=SIM_THRESHOLD)
    app.state.store = store

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "ok": True,
            "time": utcnow(),
            "persons": store.person_count(),
            "embeddings": store.embedding_count(),
            "threshold": store.threshold,
        }

    # ---- devices (admin tool) ----
    @app.post("/v1/devices/register", response_model=RegisterOut, dependencies=[Depends(_admin_guard)])
    def register_device(body: RegisterIn) -> RegisterOut:
        dev, token = store.register_device(body.serial, body.name, rotate=body.rotate_token)
        return RegisterOut(device_uid=dev.uid, device_token=token, serial=dev.serial, name=dev.name)

    @app.get("/v1/devices", dependencies=[Depends(_admin_guard)])
    def list_devices() -> list[dict]:
        return [vars(d) for d in store.list_devices()]

    @app.post("/v1/devices/{uid}/token", dependencies=[Depends(_admin_guard)])
    def rotate_token(uid: str) -> dict:
        dev = store.device_by_uid(uid)
        if not dev:
            raise HTTPException(404, "no such device")
        _, token = store.register_device(dev.serial, dev.name, rotate=True)
        if token is None:
            raise HTTPException(400, "device has no serial; re-register it instead")
        return {"device_uid": dev.uid, "device_token": token}

    # ---- persons (admin tool) ----
    @app.get("/v1/persons", dependencies=[Depends(_admin_guard)])
    def list_persons() -> list[dict]:
        return store.list_persons()

    @app.post("/v1/persons", dependencies=[Depends(_admin_guard)])
    def create_person(body: PersonIn) -> dict:
        pid = store.upsert_person(body.code, body.name, body.authorized, body.note)
        return {"person_id": pid, "code": body.code}

    @app.post("/v1/persons/{code}/authorized", dependencies=[Depends(_admin_guard)])
    def set_authorized(code: str, body: AuthorizedIn) -> dict:
        if not store.set_authorized(code, body.authorized):
            raise HTTPException(404, "no such person code")
        return {"code": code, "authorized": body.authorized}

    @app.post("/v1/persons/{code}/photos", dependencies=[Depends(_admin_guard)])
    async def add_photos(code: str, files: list[UploadFile] = File(...)) -> dict:
        engine = get_engine()
        added, skipped = 0, []
        pid = store.ensure_person(code)
        for f in files:
            raw = await f.read()
            img = decode_image(raw)
            if img is None:
                skipped.append({"file": f.filename, "why": "decode failed"})
                continue
            face = engine.largest_face(img)
            if face is None:
                skipped.append({"file": f.filename, "why": "no face"})
                continue
            store.add_embedding(pid, face.embedding, source=f"upload:{f.filename}")
            added += 1
        return {"code": code, "added": added, "skipped": skipped}

    # ---- events ----
    @app.get("/v1/events", dependencies=[Depends(_admin_guard)])
    def list_events(limit: int = Query(50, ge=1, le=500)) -> list[dict]:
        return store.list_events(limit)

    # ---- recognition (device) ----
    @app.post("/v1/recognize", response_model=RecognizeOut)
    async def recognize(
        request: Request,
        x_device_uid: str = Header(alias="X-Device-Uid"),
        x_device_token: str = Header(alias="X-Device-Token"),
        image: UploadFile | None = File(default=None),
    ) -> RecognizeOut:
        store = _device_guard(request, x_device_uid, x_device_token)
        engine = get_engine()

        raw: bytes | None = None
        if image is not None:
            raw = await image.read()
        else:
            try:
                body = await request.json()
            except Exception:
                raise HTTPException(400, "no image: send multipart 'image' or JSON {'image_b64': ...}")
            b64 = (body or {}).get("image_b64")
            if not b64:
                raise HTTPException(400, "JSON body needs 'image_b64'")
            try:
                raw = base64.b64decode(b64)
            except (binascii.Error, ValueError):
                raise HTTPException(400, "image_b64 is not valid base64")

        img = decode_image(raw)
        if img is None:
            raise HTTPException(400, "cannot decode image")

        face = engine.largest_face(img)
        if face is None:
            store.log_event(x_device_uid, "no_face", None, None, {"bytes": len(raw)})
            return RecognizeOut(request_id=uuid.uuid4().hex, status="no_face", message="画面里没有人脸")

        return _decision(
            store,
            face.embedding,
            x_device_uid,
            {"bbox": list(face.bbox), "det_score": round(face.score, 4), "bytes": len(raw)},
        )

    return app
