"""Minimal PC that mimics the admin tool: read FIMG frames, reply with a result,
and dump every device line to a file so a crash can be diagnosed.

    python tools/frame_echo.py COM5 40        # seconds

Useful when the admin app holds the port and hides the device log.
"""
import struct
import sys
import time
import zlib

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 30
out = r"F:\M5Stack\face-access\data\_echo_log.txt"

f = open(out, "w", encoding="utf-8")
buf = bytearray()
frames = 0
seq = 0


def log(text):
    f.write(text + "\n")
    f.flush()


with serial.Serial(port, 921600, timeout=0.2, write_timeout=2) as s:
    s.reset_input_buffer()
    # mimic the admin tool exactly: policy on connect + heartbeat every 3 s
    s.write(b'{"cmd":"policy","pause_min":30}\n')
    last_ping = time.time()
    t0 = time.time()
    while time.time() - t0 < seconds:
        if time.time() - last_ping > 3:
            last_ping = time.time()
            try:
                s.write(b'{"cmd":"ping"}\n')
            except Exception as exc:                      # noqa: BLE001
                log(f"PING FAIL {exc}")
        data = s.read(4096)
        if data:
            buf.extend(data)
            # binary frame
            while True:
                i = buf.find(b"FIMG")
                if i < 0:
                    # keep only the tail that could start a header
                    buf = buf[-3:]
                    break
                if len(buf) - i < 10:
                    buf = buf[i:]
                    break
                if i > 0:
                    for line in bytes(buf[:i]).splitlines():
                        if line.strip():
                            log("LOG| " + line.decode("utf-8", "replace"))
                    del buf[:i]
                length, seq_rx = struct.unpack_from("<IH", buf, 4)
                if len(buf) < 10 + length + 4:
                    break
                payload = bytes(buf[10:10 + length])
                crc = struct.unpack_from("<I", buf, 10 + length)[0]
                del buf[:10 + length + 4]
                ok = zlib.crc32(payload) & 0xFFFFFFFF == crc
                frames += 1
                log(f"FRAME seq={seq_rx} len={length} crc_ok={ok}")
                seq = seq_rx
                # reply exactly like the admin tool would
                try:
                    s.write((f'{{"ev":"result","seq":{seq_rx},"status":"no_face",'
                             f'"staff_id":null,"similarity":null,"action":"none",'
                             f'"msg":"echo","threshold":0.45}}\n').encode())
                except Exception as exc:                      # noqa: BLE001
                    log(f"WRITE FAIL {exc}")
        else:
            # flush any complete text lines sitting in the buffer
            while b"\n" in buf:
                line, _, rest = bytes(buf).partition(b"\n")
                buf = bytearray(rest)
                if line.strip():
                    log("LOG| " + line.decode("utf-8", "replace"))

    # drain whatever is left
    rest = s.read(65536)
    if rest:
        for line in rest.replace(b"\r", b"\n").split(b"\n"):
            if line.strip():
                log("LOG| " + line.decode("utf-8", "replace"))

f.close()
print(f"frames={frames} log={out}")
