"""Push a name banner (FNAM, 300x56 RGB565) to the device - validates the display path
without needing a successful recognition.

    python tools\\send_banner.py --port COM5 --text "张伟 2096"
"""
from __future__ import annotations

import argparse
import struct
import sys
import time
import zlib
from pathlib import Path

import serial
from PIL import Image, ImageDraw, ImageFont

W, H = 300, 56
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def render(text: str) -> bytes:
    img = Image.new("RGB", (W, H), (0x10, 0x18, 0x20))
    draw = ImageDraw.Draw(img)
    font = None
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            font = ImageFont.truetype(path, 30)
            break
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), text, font=font)
    x = (W - (bbox[2] - bbox[0])) / 2 - bbox[0]
    y = (H - (bbox[3] - bbox[1])) / 2 - bbox[1]
    draw.text((x, y), text, font=font, fill=(0x9B, 0xFF, 0x9B))

    out = bytearray(W * H * 2)
    i = 0
    for py in range(H):
        for px in range(W):
            r, g, b = img.getpixel((px, py))
            v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            out[i] = v & 0xFF
            out[i + 1] = v >> 8
            i += 2
    return bytes(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM5")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--text", default="张伟 2096")
    args = ap.parse_args()

    payload = render(args.text)
    frame = b"FNAM" + struct.pack("<IHH", len(payload), W, H) + payload + \
            struct.pack("<I", zlib.crc32(payload) & 0xFFFFFFFF)
    print(f"banner '{args.text}': {len(payload)} B payload, {len(frame)} B frame")

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    ser.dtr = False
    ser.rts = False
    ser.write(frame)
    ser.flush()
    time.sleep(0.5)
    ser.close()
    print("sent. Screen should show the name in the bottom banner area.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
