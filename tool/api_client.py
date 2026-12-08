"""Thin HTTP client for the face-access server (what the admin tools talk to)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import requests


@dataclass
class DeviceCreds:
    device_uid: str
    device_token: str | None
    serial: str | None = None
    name: str | None = None


class ApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8765", admin_token: str = "", timeout: float = 8.0):
        self.base_url = base_url.rstrip("/")
        self.admin_token = admin_token
        self.timeout = timeout

    # ---- internals ----
    def _headers(self) -> dict:
        return {"X-Admin-Token": self.admin_token} if self.admin_token else {}

    def _get(self, path: str, **kw):
        r = requests.get(f"{self.base_url}{path}", headers=self._headers(), timeout=self.timeout, **kw)
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, **kw):
        r = requests.post(f"{self.base_url}{path}", headers=self._headers(), timeout=self.timeout, **kw)
        r.raise_for_status()
        return r.json()

    # ---- public ----
    def health(self) -> dict:
        r = requests.get(f"{self.base_url}/healthz", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def register_device(self, serial: str | None, name: str | None = None, rotate_token: bool = True) -> DeviceCreds:
        d = self._post("/v1/devices/register",
                       json={"serial": serial, "name": name, "rotate_token": rotate_token})
        return DeviceCreds(d["device_uid"], d.get("device_token"), d.get("serial"), d.get("name"))

    def list_devices(self) -> list[dict]:
        return self._get("/v1/devices")

    def list_persons(self) -> list[dict]:
        return self._get("/v1/persons")

    def set_authorized(self, code: str, authorized: bool) -> dict:
        return self._post(f"/v1/persons/{code}/authorized", json={"authorized": authorized})

    def create_person(self, code: str, name: str | None = None, authorized: bool = True) -> dict:
        return self._post("/v1/persons", json={"code": code, "name": name, "authorized": authorized})

    def upload_photos(self, code: str, paths: list[str | Path]) -> dict:
        files = []
        handles = []
        try:
            for p in paths:
                p = Path(p)
                fh = open(p, "rb")
                handles.append(fh)
                files.append(("files", (p.name, fh, "image/jpeg")))
            return self._post(f"/v1/persons/{code}/photos", files=files)
        finally:
            for fh in handles:
                fh.close()

    def list_events(self, limit: int = 50) -> list[dict]:
        return self._get("/v1/events", params={"limit": limit})
