"""Dump device log lines safely on a GBK console (binary-safe, ASCII-only output)."""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
interesting = ("face3", "preview", "grab ", "send ", "wait ", "Guru", "panic", "abort")

ser = serial.Serial(port, 921600, timeout=0.3)
ser.dtr = False
ser.rts = False
buf = b""
deadline = time.time() + seconds
while time.time() < deadline:
    chunk = ser.read(4096)
    if not chunk:
        continue
    buf += chunk
    while b"\n" in buf:
        raw, buf = buf.split(b"\n", 1)
        text = raw.decode("utf-8", "replace").replace("\ufffd", "?")
        text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
        if any(k in text for k in interesting):
            print(text[:160])
ser.close()
