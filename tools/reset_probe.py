"""Does opening COM5 reset the CoreS3?

  python tools/reset_probe.py COM5 low      # DTR/RTS held low (what the admin tool does)
  python tools/reset_probe.py COM5 high     # DTR/RTS asserted like pyserial's default

Counts boot banners ("face-access firmware") and ready events in a 6 s window.
"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
mode = (sys.argv[2] if len(sys.argv) > 2 else "low").lower()

s = serial.Serial()
s.port = port
s.baudrate = 921600
s.timeout = 0.2
if mode == "low":
    s.dtr = False
    s.rts = False
s.open()
# pyserial applies dtr/rts on open; make the intent explicit afterwards too
s.dtr = (mode == "high")
s.rts = (mode == "high")

buf = b""
t0 = time.time()
while time.time() - t0 < 6:
    buf += s.read(8192)
s.close()

text = buf.decode("utf-8", "replace")
boots = text.count("face-access firmware")
ready = text.count('"ev":"ready"')
print(f"mode={mode} boots={boots} ready={ready}")
sys.exit(0 if (boots == 0 and ready == 0) else 1)
