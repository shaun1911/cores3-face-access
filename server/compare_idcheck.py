"""Diff the C# and Python per-staff top-1 results (row by row)."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(r"F:\M5Stack\face-access")
csharp = ROOT / "csharp" / "FaceAccessTool" / "bin" / "Release" / "net48" / "idcheck.csv"
py = ROOT / "data" / "py_idcheck.csv"


def load(path: Path) -> dict[int, tuple[int, float]]:
    out = {}
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out[int(row["staff_id"])] = (int(row["top1_id"]), float(row["similarity"]))
    return out


a, b = load(csharp), load(py)
print(f"C# rows: {len(a)}   Python rows: {len(b)}")
common = sorted(set(a) & set(b))
print(f"common staff ids: {len(common)}")

same_top1 = sum(1 for s in common if a[s][0] == b[s][0])
diffs = [(s, a[s], b[s]) for s in common if a[s][0] != b[s][0]]
max_sim_delta = max(abs(a[s][1] - b[s][1]) for s in common)
mean_sim_delta = sum(abs(a[s][1] - b[s][1]) for s in common) / len(common)

print(f"identical top-1 ID      : {same_top1}/{len(common)}  ({100*same_top1/len(common):.2f}%)")
print(f"similarity delta        : mean={mean_sim_delta:.4f}  max={max_sim_delta:.4f}")
if diffs:
    print("rows where the two implementations disagree:")
    for s, ca, pb in diffs:
        print(f"  staff {s}: C# top1={ca[0]} ({ca[1]:.4f})   Python top1={pb[0]} ({pb[1]:.4f})")
else:
    print("no disagreements")
