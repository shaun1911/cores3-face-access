"""Dump everything the device prints for N seconds (no protocol parsing)."""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 12.0

s = serial.Serial(port, 921600, timeout=0.3)
s.dtr = False
s.rts = False
end = time.time() + seconds
buf = b""
while time.time() < end:
    chunk = s.read(8192)
    if chunk:
        buf += chunk
s.close()

text = buf.decode("utf-8", "replace")
for line in text.splitlines():
    if not line.strip():
        continue
    print(line[:200])
