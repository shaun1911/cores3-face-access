"""Start the face-access API.

    python run.py                  # 0.0.0.0:8765
    python run.py --port 9000
    python run.py --reload         # dev
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("FACE_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("FACE_PORT", "8765")))
    ap.add_argument("--reload", action="store_true")
    args = ap.parse_args()

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=os.environ.get("FACE_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()
