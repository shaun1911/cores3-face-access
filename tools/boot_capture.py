"""Reset the board (port free), wait for re-enumeration, then capture logs from the first line."""
import subprocess
import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM5"
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 9.0
KEYS = ("face3", "CAM CTL", "camera fps", "gc0308", "Guru", "panic", "abort")
ESPY = r"C:\Users\sean8\.espressif\python_env\idf6.1_py3.13_env\Scripts\python.exe"

res = subprocess.run(
    [ESPY, "-m", "esptool", "--chip", "esp32s3", "-p", PORT, "--after", "hard-reset", "run"],
    capture_output=True, timeout=90)
print(f"[esptool rc={res.returncode}]", flush=True)

ser = None
for _ in range(40):
    try:
        ser = serial.Serial(PORT, 921600, timeout=0.2)
        break
    except Exception:
        time.sleep(0.25)
if ser is None:
    print("port never came back")
    raise SystemExit(1)

ser.dtr = False
ser.rts = False
ser.reset_input_buffer()

buf = b""
deadline = time.time() + SECONDS
while time.time() < deadline:
    try:
        chunk = ser.read(4096)
    except Exception:
        time.sleep(0.1)
        continue
    if not chunk:
        continue
    buf += chunk
    while b"\n" in buf:
        raw, buf = buf.split(b"\n", 1)
        text = raw.decode("utf-8", "replace")
        text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
        if any(k in text for k in KEYS):
            print(text[:170], flush=True)
ser.close()
