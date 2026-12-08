"""Headless smoke test for the local-first admin app.

    set QT_QPA_PLATFORM=offscreen && python tests/tool_smoke.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tool"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from main import MainWindow  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    w = MainWindow()
    print("window:", w.windowTitle())
    print("gallery:", w.lb_gallery.text(), "|", w.lb_threshold.text())

    w.refresh_ports()
    print("ports:", w.cb_port.count())

    w.refresh_persons()
    persons = w.tb_person.rowCount()
    print("person rows:", persons)

    w.refresh_events()
    print("event rows:", w.tb_event.rowCount())

    ok = "2066" in w.lb_gallery.text() and persons == 2066
    print("RESULT:", "PASS" if ok else "FAIL")
    w.close()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
