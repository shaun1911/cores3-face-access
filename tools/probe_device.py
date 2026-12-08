"""Probe the CoreS3 firmware link: wait for {"ev":"ready"}, send ping, expect pong.

    python tools\\probe_device.py --port COM5
"""
from __future__ import annotations

import argparse
import time

import serial


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM5")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--wait", type=float, default=6.0)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    ser.dtr = False
    ser.rts = False

    print(f"{args.port} open @ {args.baud}, collecting for {args.wait}s ...")
    deadline = time.time() + args.wait
    saw_ready = False
    buf = b""
    while time.time() < deadline:
        chunk = ser.read(4096)
        if not chunk:
            continue
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            print("  <-", text)
            if '"ev":"ready"' in text:
                saw_ready = True

    print("sending ping ...")
    ser.write(b'{"cmd":"ping"}\n')
    ser.flush()

    deadline = time.time() + 3
    buf = b""
    saw_pong = False
    while time.time() < deadline:
        chunk = ser.read(4096)
        if not chunk:
            continue
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            print("  <-", text)
            if '"ev":"pong"' in text:
                saw_pong = True
    ser.close()

    print(f"ready={saw_ready} pong={saw_pong}")
    print("RESULT:", "PASS" if saw_ready and saw_pong else "FAIL")
    return 0 if (saw_ready and saw_pong) else 1


if __name__ == "__main__":
    raise SystemExit(main())
