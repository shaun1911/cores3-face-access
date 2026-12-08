"""Find lines in a file whose UTF-8 bytes decode to replacement/garbage CJK."""
import sys
from pathlib import Path

p = Path(sys.argv[1])
raw = p.read_bytes()
try:
    text = raw.decode("utf-8")
except UnicodeDecodeError as exc:
    print("not valid utf-8:", exc)
    text = raw.decode("utf-8", "replace")

out = []
for i, line in enumerate(text.splitlines(), 1):
    # mojibake from GBK-interpreted UTF-8 shows up as rare CJK/Latin blocks
    if any("\u3400" <= ch <= "\u4dbf" or "\ue000" <= ch <= "\uf8ff" or ch == "\ufffd"
           for ch in line):
        out.append((i, line))

print(f"{len(out)} suspicious lines, file has {len(text.splitlines())} lines")
for i, line in out[:60]:
    print(f"{i}: {ascii(line)}")
