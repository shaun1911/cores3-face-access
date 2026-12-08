"""End-to-end check against the REAL AFS data.

    python tests/afs_e2e.py

Starts its own server on :8767 over data/afs.db, then pretends to be a device:
  * an active employee's device-size photo -> authorized, and the returned
    person id must be that employee's StaffID
  * a resigned employee's photo             -> denied (alarm)
  * a face that is not in the gallery       -> unknown (alarm)
  * a blank frame                           -> no_face
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DUMP = ROOT / "data" / "afs_dump.sql"
PY = sys.executable
PORT = 8767

sys.path.insert(0, str(ROOT / "server"))
from afs_import import parse_staff  # noqa: E402

ROW_RE = re.compile(
    rb"\((\d+),(0x[0-9A-Fa-f]+),(\d+),'([^']*)','([^']*)',(0x[0-9A-Fa-f]+),"
    rb"(?:NULL|'(?:[^'\\]|\\.)*'),(?:NULL|'(?:[^'\\]|\\.)*')\)"
)


def wait_up(base: str, tries: int = 80) -> bool:
    for _ in range(tries):
        try:
            requests.get(f"{base}/healthz", timeout=1).raise_for_status()
            return True
        except Exception:
            time.sleep(0.5)
    return False


def pick_photos(want_active: int = 1, want_resigned: int = 1):
    """Return [(staff_id, download_photo_bytes)] for one active + one resigned staff."""
    txt = DUMP.read_bytes()
    staff = parse_staff(txt)
    active, resigned = [], []
    for m in ROW_RE.finditer(txt):
        sid = int(m.group(1))
        info = staff.get(sid)
        if not info:
            continue
        blob = bytes.fromhex(m.group(6)[2:].decode())
        if info["is_resign"]:
            if len(resigned) < want_resigned:
                resigned.append((sid, blob, info["name"]))
        elif len(active) < want_active:
            active.append((sid, blob, info["name"]))
        if len(active) >= want_active and len(resigned) >= want_resigned:
            break
    return active, resigned


def main() -> int:
    if not DUMP.exists():
        print(f"missing {DUMP}")
        return 2
    active, resigned = pick_photos()
    if not active or not resigned:
        print("could not find both an active and a resigned staff with photos")
        return 2
    print(f"active  : {active[0][0]} {active[0][2]}  ({len(active[0][1])} B)")
    print(f"resigned: {resigned[0][0]} {resigned[0][2]}  ({len(resigned[0][1])} B)")

    env = os.environ.copy()
    env["FACE_DB"] = str(ROOT / "data" / "afs.db")
    env["FACE_THRESHOLD"] = "0.55"
    proc = subprocess.Popen(
        [PY, str(ROOT / "server" / "run.py"), "--port", str(PORT), "--host", "127.0.0.1"],
        env=env, cwd=str(ROOT / "server"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{PORT}"
    ok = True
    tmpdir = tempfile.TemporaryDirectory()
    try:
        if not wait_up(base):
            print("server did not start")
            return 2
        print("server up:", requests.get(f"{base}/healthz", timeout=5).json())

        dev = requests.post(f"{base}/v1/devices/register",
                            json={"serial": "CORE3-AFS", "name": "afs-e2e"}, timeout=10).json()
        hdr = {"X-Device-Uid": dev["device_uid"], "X-Device-Token": dev["device_token"]}

        def recognize(blob: bytes, label: str) -> dict:
            t0 = time.time()
            r = requests.post(f"{base}/v1/recognize", headers=hdr,
                              files={"image": ("probe.jpg", blob, "image/jpeg")}, timeout=30)
            r.raise_for_status()
            out = r.json()
            print(f"[{label}] {out['status']} staff_id={out.get('staff_id')} "
                  f"code={out['person_code']} sim={out['similarity']} "
                  f"action={out['action']} {(time.time()-t0)*1000:.0f}ms")
            return out

        out = recognize(active[0][1], "active employee")
        good = out["status"] == "authorized" and out["person_code"] == str(active[0][0])
        print(f"  -> {'PASS' if good else 'FAIL'} (expected authorized/{active[0][0]})")
        ok &= good

        out = recognize(resigned[0][1], "resigned employee")
        good = out["status"] == "denied" and out["person_code"] == str(resigned[0][0])
        print(f"  -> {'PASS' if good else 'FAIL'} (expected denied/{resigned[0][0]})")
        ok &= good

        stranger = (ROOT / "samples" / "obama.jpg").read_bytes()
        out = recognize(stranger, "stranger")
        good = out["status"] == "unknown" and out["action"] == "alarm"
        print(f"  -> {'PASS' if good else 'FAIL'} (expected unknown)")
        ok &= good

        import cv2
        import numpy as np

        blank = Path(tmpdir.name) / "blank.jpg"
        cv2.imwrite(str(blank), np.full((240, 240, 3), 128, np.uint8))
        out = recognize(blank.read_bytes(), "blank frame")
        good = out["status"] == "no_face"
        print(f"  -> {'PASS' if good else 'FAIL'} (expected no_face)")
        ok &= good

        ev = requests.get(f"{base}/v1/events", params={"limit": 5}, timeout=10).json()
        print(f"events logged: {len(ev)}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        tmpdir.cleanup()

    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
