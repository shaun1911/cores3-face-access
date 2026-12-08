"""Loopback test for the serial path: device frame -> parser -> recogniser -> result.

    python tests/serial_loopback.py

No COM port needed. Chunks are fed in awkward sizes on purpose, because a real
USB-CDC read boundary never respects frame boundaries.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tool"))

from link_proto import FrameParser, ImageFrame, encode_image_frame, encode_result  # noqa: E402
from recognizer import Recognizer  # noqa: E402

PROBE = ROOT / "data" / "review" / "2152_probe.png"
STRANGER = ROOT / "samples" / "obama.jpg"
results: list[tuple[str, bool]] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    results.append((label, cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {label} {detail}")


def drive(jpeg: bytes, seq: int = 1, chunk: int = 7):
    """Feed the encoded frame through the parser in `chunk`-sized reads."""
    parser = FrameParser()
    frame = encode_image_frame(jpeg, seq)
    got: list = []
    for i in range(0, len(frame), chunk):
        got.extend(parser.feed(frame[i : i + chunk]))
    images = [e for e in got if isinstance(e, ImageFrame)]
    return images, parser


def main() -> int:
    if not PROBE.exists():
        print(f"missing probe {PROBE} (run server/review_pair.py 2152 first)")
        return 2
    jpeg = PROBE.read_bytes()
    print(f"probe: {len(jpeg)} bytes")

    images, parser = drive(jpeg, chunk=7)
    check("7-byte chunks: exactly one image frame", len(images) == 1, f"got {len(images)}")
    check("frame intact", bool(images) and images[0].jpeg == jpeg)
    check("no dropped bytes", parser.dropped_bytes == 0, f"{parser.dropped_bytes}")

    images, _ = drive(jpeg, chunk=len(jpeg) + 64)
    check("single big read also works", len(images) == 1)

    # corrupt one byte inside the payload -> CRC must reject it, next frame must survive
    frame = bytearray(encode_image_frame(jpeg, 5))
    frame[32] ^= 0xFF
    parser = FrameParser()
    evs = parser.feed(bytes(frame))
    check("corrupted frame rejected", not [e for e in evs if isinstance(e, ImageFrame)])
    check("crc error counted", parser.crc_errors == 1, str(parser.crc_errors))
    evs = parser.feed(encode_image_frame(jpeg, 6))
    imgs = [e for e in evs if isinstance(e, ImageFrame)]
    check("parser recovers after a bad frame", len(imgs) == 1 and imgs[0].seq == 6)

    # mixed stream: control JSON + image in one buffer
    parser = FrameParser()
    mixed = b'{"ev":"ready","fw":"0.1"}\n' + encode_image_frame(jpeg, 9) + b'{"cmd":"ping"}\n'
    evs = parser.feed(mixed)
    kinds = [type(e).__name__ for e in evs]
    check("mixed JSON + image parsed", kinds == ["ControlMessage", "ImageFrame", "ControlMessage"], str(kinds))

    rec = Recognizer()
    print(f"gallery: persons={rec.gallery[0]} embeddings={rec.gallery[1]} threshold={rec.threshold}")

    out = rec.identify(jpeg)
    print(f"identify(2152 probe) -> {json.dumps(out, ensure_ascii=False)}")
    check("correct StaffID", out["staff_id"] == 2152, str(out["staff_id"]))
    check("authorized", out["status"] == "authorized", out["status"])
    check("latency under 300ms", out["ms"] < 300, f"{out['ms']:.1f}ms")

    out2 = rec.identify(STRANGER.read_bytes())
    check("stranger -> unknown", out2["status"] == "unknown", out2["status"])
    check("unknown alarms", out2["action"] == "alarm")

    # result line the device would receive
    line = encode_result(9, out["status"], out["staff_id"], out["similarity"], out["action"],
                         out["message"], rec.threshold)
    print("device gets:", line.decode().strip())
    obj = json.loads(line)
    check("result line carries seq+id", obj["seq"] == 9 and obj["staff_id"] == 2152)

    bad = results.count((results[0][0], False))
    failed = [lbl for lbl, ok in results if not ok]
    print()
    print(f"{len(results) - len(failed)}/{len(results)} passed")
    if failed:
        print("FAILED:", failed)
    print("RESULT:", "PASS" if not failed else "FAIL")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
