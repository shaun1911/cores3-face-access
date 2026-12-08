"""Scan the working tree for U+FFFD (replacement characters) = destroyed text."""
import os
from pathlib import Path

ROOT = Path(r"F:\M5Stack\face-access")
SKIP_DIRS = {".git", "build", "managed_components", "bin", "obj", "dist", "data", "tools-dev", "__pycache__"}
EXTS = {".c", ".h", ".cpp", ".cs", ".md", ".py", ".config", ".csproj", ".txt", ".json"}

hits = []
for base, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
    for name in files:
        if Path(name).suffix.lower() not in EXTS:
            continue
        path = Path(base) / name
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        n = text.count("\ufffd")
        if n:
            lines = [i + 1 for i, l in enumerate(text.splitlines()) if "\ufffd" in l]
            hits.append((path.relative_to(ROOT), n, len(lines)))

hits.sort(key=lambda h: -h[1])
print(f"files with destroyed text: {len(hits)}")
for rel, count, lines in hits:
    print(f"  {count:4d} chars / {lines:3d} lines   {rel}")
