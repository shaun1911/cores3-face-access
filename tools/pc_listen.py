"""PC side of the device link: receive FIMG frames, recognise, reply with the result.

    python tools\\pc_listen.py --port COM5 --seconds 25

Uses the Python recogniser (data/afs.db). Prints one line per frame so the whole
device -> PC -> device loop is visible.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tool"))

from link_proto import ControlMessage, FrameParser, ImageFrame, encode_result  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM5")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--save-dir", default=str(ROOT / "data" / "device_frames"))
    args = ap.parse_args()

    save = Path(args.save_dir)
    save.mkdir(parents=True, exist_ok=True)

    rec = None
    try:
        from recognizer import Recognizer

        rec = Recognizer()
        persons, embs = rec.gallery
        print(f"gallery: {persons} persons / {embs} faces, threshold {rec.threshold}")
    except Exception as exc:  # noqa: BLE001
        print(f"recogniser unavailable ({exc}); will answer unknown")

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    ser.dtr = False
    ser.rts = False

    parser = FrameParser()
    deadline = time.time() + args.seconds
    frames = 0
    t_start = None
    total_bytes = 0
    text_count = 0

    while time.time() < deadline:
        chunk = ser.read(8192)
        if not chunk:
            continue
        total_bytes += len(chunk)
        for ev in parser.feed(chunk):
            while parser.text_lines:
                text = parser.text_lines.pop(0)
                text_count += 1
                if "face3" in text or "grab" in text or "wait " in text or "send " in text:
                    print("  [dev]", text)
            if isinstance(ev, ControlMessage):
                print("  <-", json.dumps(ev.payload, ensure_ascii=False))
                continue
            if not isinstance(ev, ImageFrame):
                continue

            frames += 1
            if t_start is None:
                t_start = time.time()
            name = save / f"frame_{ev.seq:04d}.jpg"
            name.write_bytes(ev.jpeg)

            if rec is None:
                result = {"status": "unknown", "staff_id": None, "similarity": None,
                          "action": "none", "message": "PC 无识别器"}
            else:
                result = rec.identify(ev.jpeg)
            line = encode_result(ev.seq, result["status"], result["staff_id"],
                                 result["similarity"], result["action"], result["message"],
                                 rec.threshold if rec else 0.55)
            ser.write(line)
            ser.flush()

            print(f"  frame #{ev.seq} {len(ev.jpeg)}B -> {result['status']} "
                  f"staff={result['staff_id']} sim={result['similarity']} "
                  f"({result['ms']:.0f} ms)")

    ser.close()
    print(f"frames received: {frames}  raw_bytes: {total_bytes}  text_lines: {text_count}")
    print(f"parser: dropped={parser.dropped_bytes} crc_errors={parser.crc_errors} buffered={len(parser._buf)}")
    print("RESULT:", "PASS" if frames > 0 else "FAIL")
    return 0 if frames else 1


if __name__ == "__main__":
    raise SystemExit(main())
