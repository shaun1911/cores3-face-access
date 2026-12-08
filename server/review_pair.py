"""Extract the photo + device-size photo of given StaffIDs into tests/out for review."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DUMP = ROOT / "face-access" / "data" / "afs_dump.sql"
OUT = ROOT / "face-access" / "data" / "review"
ROW_RE = re.compile(
    rb"\((\d+),(0x[0-9A-Fa-f]+),(\d+),'([^']*)','([^']*)',(0x[0-9A-Fa-f]+),"
    rb"(?:NULL|'(?:[^'\\]|\\.)*'),(?:NULL|'(?:[^'\\]|\\.)*')\)"
)

wanted = {int(a) for a in sys.argv[1:]} or {4261, 4262}
OUT.mkdir(parents=True, exist_ok=True)
txt = DUMP.read_bytes()
found = 0
for m in ROW_RE.finditer(txt):
    sid = int(m.group(1))
    if sid not in wanted:
        continue
    for tag, ghex in (("photo", m.group(2)), ("probe", m.group(6))):
        blob = bytes.fromhex(ghex[2:].decode())
        img = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        dst = OUT / f"{sid}_{tag}.png"
        cv2.imwrite(str(dst), img)
        print(f"{sid} {tag}: {img.shape[1]}x{img.shape[0]} -> {dst}")
    found += 1
    if found >= len(wanted):
        break
