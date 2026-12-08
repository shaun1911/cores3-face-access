"""Standby acceptance test.

  1. attach passively for 4 s  -> expect NO frames (device is in standby)
  2. send one ping             -> expect the wake log line and {"ev":"wake"}
  3. keep reading 6 s          -> expect FIMG frames to resume

Run with the admin app closed:  python tools/standby_test.py COM5
"""
import sys
import time

import serial

# The device log can contain bytes that are not valid in the Windows console
# codepage (GBK). Never let printing kill the test.
try:
    sys.stdout.reconfigure(errors="backslashreplace")
except Exception:
    pass

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"

with serial.Serial(port, 921600, timeout=0.2) as s:
    s.reset_input_buffer()

    print("== phase 1: silent 4 s (expect no FIMG) ==")
    # The device USB TX ring can still hold frames queued before it entered
    # standby; drain those first, otherwise the check reports false positives.
    drain_until = time.time() + 1.5
    while time.time() < drain_until:
        s.read(4096)

    fimg = 0
    other = []
    t0 = time.time()
    while time.time() - t0 < 3:
        data = s.read(4096)
        if not data:
            continue
        fimg += data.count(b"FIMG")
        for line in data.splitlines():
            if line.startswith(b"I (") or line.startswith(b"W (") or line.startswith(b"{"):
                other.append(line.decode("utf-8", "replace"))
    print(f"   FIMG frames: {fimg}")
    for line in other[:5]:
        print("   |", line)

    print("== phase 2: send ping ==")
    s.write(b'{"cmd":"ping"}\n')
    s.flush()

    print("== phase 3: 6 s after ping ==")
    fimg2 = 0
    lines = []
    t0 = time.time()
    while time.time() - t0 < 6:
        data = s.read(4096)
        if not data:
            continue
        fimg2 += data.count(b"FIMG")
        for line in data.splitlines():
            text = line.decode("utf-8", "replace")
            if "standby" in text or '"ev":"wake"' in text or text.startswith("W ("):
                lines.append(text)

    print(f"   FIMG frames after ping: {fimg2}")
    for line in lines[:6]:
        print("   |", line)

    ok_silent = fimg == 0
    ok_wake = any("standby" in l or "wake" in l for l in lines)
    ok_frames = fimg2 > 0
    print()
    print(f"RESULT silent={ok_silent} wake={ok_wake} frames={ok_frames}")
    sys.exit(0 if (ok_silent and ok_wake and ok_frames) else 1)
