"""Serial link protocol between the CoreS3 device and the Windows admin app.

Two multiplexed streams on the same USB-CDC port:

  control  - one UTF-8 JSON object per line, both directions
             device -> host : {"ev":"ready","fw":"0.1","serial":"..."}
             host -> device : {"cmd":"ping"} / {"cmd":"set_policy",...}
  image    - binary frame, device -> host only:
             "FIMG" | u32 len (LE) | u16 seq (LE) | JPEG bytes | u32 crc32(LE)
  result   - JSON line, host -> device:
             {"ev":"result","seq":7,"status":"authorized","staff_id":2152,
              "similarity":0.93,"action":"open"}

Why binary framing: a 240x240 JPEG is 8-20 KB; base64 inside JSON costs +33% and
needs the whole line buffered. At 921600 baud the transfer is ~120-200 ms.
"""
from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass

MAGIC = b"FIMG"
HDR = struct.Struct("<4sIH")  # magic, payload length, seq
TRAILER = struct.Struct("<I")  # crc32 over payload
MAX_IMAGE = 512 * 1024


@dataclass
class ImageFrame:
    seq: int
    jpeg: bytes

    @property
    def crc_ok(self) -> bool:
        return True


@dataclass
class ControlMessage:
    payload: dict


def encode_image_frame(jpeg: bytes, seq: int) -> bytes:
    if len(jpeg) > MAX_IMAGE:
        raise ValueError(f"image too large: {len(jpeg)}")
    return HDR.pack(MAGIC, len(jpeg), seq) + jpeg + TRAILER.pack(zlib.crc32(jpeg) & 0xFFFFFFFF)


def encode_result(seq: int, status: str, staff_id: int | None, similarity: float | None,
                  action: str, message: str = "", threshold: float | None = None) -> bytes:
    obj = {
        "ev": "result",
        "seq": seq,
        "status": status,
        "staff_id": staff_id,
        "similarity": None if similarity is None else round(similarity, 4),
        "action": action,
        "msg": message,
    }
    if threshold is not None:
        obj["threshold"] = threshold
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


class FrameParser:
    """Incremental parser: feed raw bytes, get back control messages and images.

    Buffers partial frames, skips anything that is not a magic/JSON start, and
    rejects corrupt frames by CRC instead of handing garbage to the recogniser.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.dropped_bytes = 0
        self.crc_errors = 0
        self.text_lines: list[str] = []  # non-JSON lines (device ESP_LOG output)

    def feed(self, chunk: bytes) -> list[ControlMessage | ImageFrame]:
        self._buf += chunk
        out: list[ControlMessage | ImageFrame] = []
        while True:
            if self._buf[:4] == MAGIC:
                # In binary mode, never run line parsing: JPEG payloads contain
                # 0x0A bytes that would look like JSON line endings.
                state, frame = self._parse_binary_front()
                if state == "wait":
                    break
                if state == "ok" and frame is not None:
                    out.append(frame)
                continue
            if self._try_line(out):
                continue
            idx = self._buf.find(MAGIC)
            if idx < 0:
                if len(self._buf) > 3:
                    self.dropped_bytes += len(self._buf) - 3
                    del self._buf[: len(self._buf) - 3]
                    continue
                break
            self.dropped_bytes += idx
            del self._buf[:idx]
        return out

    # ---- binary frames ----
    def _parse_binary_front(self) -> tuple[str, ImageFrame | None]:
        """Buffer starts with MAGIC. Return ("wait"|"ok"|"bad", frame)."""
        if len(self._buf) < HDR.size:
            return "wait", None
        _magic, length, seq = HDR.unpack_from(self._buf, 0)
        if length == 0 or length > MAX_IMAGE:
            self.dropped_bytes += 1  # false magic inside noise
            del self._buf[:1]
            return "bad", None
        total = HDR.size + length + TRAILER.size
        if len(self._buf) < total:
            return "wait", None
        payload = bytes(self._buf[HDR.size : HDR.size + length])
        (crc,) = TRAILER.unpack_from(self._buf, HDR.size + length)
        del self._buf[:total]
        if (zlib.crc32(payload) & 0xFFFFFFFF) != crc:
            self.crc_errors += 1
            return "bad", None
        return "ok", ImageFrame(seq=seq, jpeg=payload)

    # ---- JSON lines ----
    def _try_line(self, out: list) -> bool:
        nl = self._buf.find(b"\n")
        if nl < 0:
            if len(self._buf) > 8192:  # runaway line, not JSON
                self.dropped_bytes += len(self._buf)
                self._buf.clear()
            return False
        line = bytes(self._buf[:nl])
        del self._buf[: nl + 1]
        line = line.strip()
        if not line.startswith(b"{"):
            self.text_lines.append(line.decode("utf-8", "replace"))
            return True
        try:
            obj = json.loads(line.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            return True
        if isinstance(obj, dict):
            out.append(ControlMessage(payload=obj))
        return True
