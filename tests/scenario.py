"""Self-contained end-to-end acceptance run.

    python tests/scenario.py          # spawns its own server on :8766 with a temp DB
    python tests/scenario.py --url http://127.0.0.1:8765   # use a running server

Covers the whole decision matrix:
  enrolled + authorized      -> authorized / action=open
  not enrolled               -> unknown    / action=alarm
  enrolled + not authorized  -> denied     / action=alarm
  bad device token           -> 401
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def check(label: str, got: dict, expect: dict) -> bool:
    bad = {k: (got.get(k), v) for k, v in expect.items() if got.get(k) != v}
    print(f"[{'PASS' if not bad else 'FAIL'}] {label}: status={got.get('status')} "
          f"person={got.get('person_code')} sim={got.get('similarity')} action={got.get('action')}")
    if bad:
        print("       mismatch:", bad)
    return not bad


def wait_up(base: str, tries: int = 60) -> bool:
    for _ in range(tries):
        try:
            requests.get(f"{base}/healthz", timeout=1).raise_for_status()
            return True
        except Exception:
            time.sleep(0.5)
    return False


class Server:
    """A throwaway server instance: temp SQLite, own port, killed on exit."""

    def __init__(self, port: int = 8766):
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self.tmp = tempfile.TemporaryDirectory(prefix="faceacc_")
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> "Server":
        env = os.environ.copy()
        env["FACE_DB"] = str(Path(self.tmp.name) / "test.db")
        env["FACE_ADMIN_TOKEN"] = ""
        self.proc = subprocess.Popen(
            [PY, str(ROOT / "server" / "run.py"), "--port", str(self.port),
             "--host", "127.0.0.1"],
            env=env, cwd=str(ROOT / "server"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if not wait_up(self.base):
            raise RuntimeError("server did not start")
        return self

    def __exit__(self, *exc) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.tmp.cleanup()


def run(base: str) -> bool:
    ok = True
    r = requests.post(f"{base}/v1/devices/register",
                      json={"serial": "CORE3-E2E", "name": "e2e"}, timeout=10)
    r.raise_for_status()
    dev = r.json()
    uid, tok = dev["device_uid"], dev["device_token"]
    print(f"[PASS] device registered uid={uid} token={tok[:8]}…")
    hdr = {"X-Device-Uid": uid, "X-Device-Token": tok}

    def recognize(img: str) -> dict:
        data = (ROOT / "samples" / img).read_bytes()
        rr = requests.post(f"{base}/v1/recognize", headers=hdr,
                           files={"image": (img, data, "image/jpeg")}, timeout=30)
        rr.raise_for_status()
        return rr.json()

    # --- person A: enrolled + authorized (one photo, probed with a different photo)
    requests.post(f"{base}/v1/persons", json={"code": "P001", "name": "A", "authorized": True},
                  timeout=10).raise_for_status()
    with open(ROOT / "samples" / "obama.jpg", "rb") as fh:
        requests.post(f"{base}/v1/persons/P001/photos",
                      files={"files": ("obama.jpg", fh, "image/jpeg")}, timeout=60).raise_for_status()

    ok &= check("同人不同图 -> authorized", recognize("obama2.jpg"),
                {"status": "authorized", "person_code": "P001", "action": "open"})
    ok &= check("未登记 -> unknown", recognize("biden.jpg"),
                {"status": "unknown", "action": "alarm"})

    # --- person B: enrolled but NOT authorized
    requests.post(f"{base}/v1/persons", json={"code": "P002", "name": "B", "authorized": False},
                  timeout=10).raise_for_status()
    with open(ROOT / "samples" / "biden.jpg", "rb") as fh:
        requests.post(f"{base}/v1/persons/P002/photos",
                      files={"files": ("biden.jpg", fh, "image/jpeg")}, timeout=60).raise_for_status()

    ok &= check("已登记未授权 -> denied", recognize("biden.jpg"),
                {"status": "denied", "person_code": "P002", "action": "alarm"})
    ok &= check("A 仍为授权", recognize("obama2.jpg"),
                {"status": "authorized", "person_code": "P001"})

    ev = requests.get(f"{base}/v1/events", params={"limit": 20}, timeout=10).json()
    n_ok = len(ev) >= 4
    print(f"[{'PASS' if n_ok else 'FAIL'}] 事件已落库: {len(ev)} 条")
    ok &= n_ok

    r = requests.post(f"{base}/v1/recognize",
                      headers={"X-Device-Uid": uid, "X-Device-Token": "wrong"},
                      files={"image": ("x.jpg", b"not-an-image", "image/jpeg")}, timeout=10)
    print(f"[{'PASS' if r.status_code == 401 else 'FAIL'}] 错令牌 -> {r.status_code}")
    ok &= r.status_code == 401

    # toggle authorisation and re-check
    requests.post(f"{base}/v1/persons/P002/authorized", json={"authorized": True},
                  timeout=10).raise_for_status()
    ok &= check("授权后 -> authorized", recognize("biden.jpg"),
                {"status": "authorized", "person_code": "P002", "action": "open"})
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="use an already-running server")
    args = ap.parse_args()

    if args.url:
        ok = run(args.url.rstrip("/"))
    else:
        with Server() as srv:
            ok = run(srv.base)
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
