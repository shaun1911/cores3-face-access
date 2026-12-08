"""Device simulator: plays the CoreS3 side so the app can be tested without hardware.

    # 1) 真实串口（设备还没做时，用两个虚拟串口对，如 com0com 的 COM9<->COM10）
    python tool\\device_sim.py --port COM10 --image data\\review\\2152_probe.png

    # 2) 自环（不用串口，验证协议+识别链路）
    python tool\\device_sim.py --loopback --image data\\review\\2152_probe.png
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tool"))

from link_proto import FrameParser, ImageFrame, encode_image_frame, encode_result  # noqa: E402


def loopback(image: Path, seq: int) -> int:
    from recognizer import Recognizer

    jpeg = image.read_bytes()
    parser = FrameParser()
    events = parser.feed(encode_image_frame(jpeg, seq))
    images = [e for e in events if isinstance(e, ImageFrame)]
    if not images:
        print("parser produced no image frame")
        return 2
    rec = Recognizer()
    out = rec.identify(images[0].jpeg)
    line = encode_result(seq, out["status"], out["staff_id"], out["similarity"],
                         out["action"], out["message"], rec.threshold)
    print("device would receive:", line.decode().strip())
    print("decision:", json.dumps({k: out[k] for k in ("status", "staff_id", "similarity", "ms")},
                                  ensure_ascii=False))
    return 0


def over_serial(port: str, image: Path, seq: int, wait: float) -> int:
    from serial_link import SerialLink

    jpeg = image.read_bytes()
    link = SerialLink(port, baud=921600)
    link.open()
    try:
        print(f"{port}: sending {len(jpeg)} B (seq={seq})")
        t0 = time.time()
        link.write_raw(encode_image_frame(jpeg, seq))
        parser = FrameParser()
        deadline = time.time() + wait
        while time.time() < deadline:
            chunk = link.read_some(0.2)
            if not chunk:
                continue
            for ev in parser.feed(chunk):
                payload = getattr(ev, "payload", None)
                if payload and payload.get("ev") == "result":
                    print(f"result after {(time.time()-t0)*1000:.0f} ms: "
                          f"{json.dumps(payload, ensure_ascii=False)}")
                    return 0
        print("timeout: no result from the app")
        return 1
    finally:
        link.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--port")
    ap.add_argument("--loopback", action="store_true")
    ap.add_argument("--seq", type=int, default=1)
    ap.add_argument("--wait", type=float, default=10.0)
    args = ap.parse_args()
    image = Path(args.image)
    if not image.exists():
        print(f"no such image: {image}")
        return 2
    if args.loopback or not args.port:
        return loopback(image, args.seq)
    return over_serial(args.port, image, args.seq, args.wait)


if __name__ == "__main__":
    sys.exit(main())
