"""CoreS3 face-access admin app (PySide6) - local recognition, serial only.

The PC is the recognition endpoint now:
    device --USB-CDC--> this app --(local models + data/afs.db)--> StaffID --> device

No HTTP server is involved. The only shared asset with the old server path is the
SQLite database (data/afs.db) built from the AFS dump.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from link_proto import ControlMessage, FrameParser, ImageFrame, encode_result  # noqa: E402
from recognizer import Recognizer  # noqa: E402
from serial_link import SerialLink, list_serial_ports  # noqa: E402


class SerialWorker(QThread):
    """Owns the serial read loop; one thread so the UI never blocks on the port."""

    recognized = Signal(dict)
    control = Signal(dict)
    failed = Signal(str)

    def __init__(self, link: SerialLink, recognizer: Recognizer):
        super().__init__()
        self.link = link
        self.recognizer = recognizer
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        parser = FrameParser()
        try:
            while not self._stop:
                chunk = self.link.read_some(0.2)
                if not chunk:
                    continue
                for ev in parser.feed(chunk):
                    if isinstance(ev, ImageFrame):
                        result = self.recognizer.identify(ev.jpeg)
                        try:
                            self.link.write_raw(
                                encode_result(
                                    ev.seq,
                                    result["status"],
                                    result["staff_id"],
                                    result["similarity"],
                                    result["action"],
                                    result["message"],
                                    self.recognizer.threshold,
                                )
                            )
                        except Exception as exc:  # noqa: BLE001
                            self.failed.emit(f"回写结果失败: {exc}")
                        result["seq"] = ev.seq
                        result["ts"] = time.strftime("%H:%M:%S")
                        self.recognized.emit(result)
                    elif isinstance(ev, ControlMessage):
                        self.control.emit(ev.payload)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"串口读取中断: {exc}")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CoreS3 人脸门禁 · 本地识别端")
        self.resize(1020, 680)

        self.link: SerialLink | None = None
        self.worker: SerialWorker | None = None
        self.recognizer: Recognizer | None = None
        self.device_info: dict = {}

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("人脸库"))
        self.lb_gallery = QLabel("未加载")
        bar.addWidget(self.lb_gallery)
        btn_load = QPushButton("加载/重载")
        btn_load.clicked.connect(self.load_gallery)
        bar.addWidget(btn_load)
        bar.addStretch(1)
        self.lb_threshold = QLabel("阈值 —")
        bar.addWidget(self.lb_threshold)
        outer.addLayout(bar)

        tabs = QTabWidget()
        outer.addWidget(tabs, 1)
        tabs.addTab(self._build_device_tab(), "设备串口")
        tabs.addTab(self._build_recognize_tab(), "识别")
        tabs.addTab(self._build_person_tab(), "人员与授权")
        tabs.addTab(self._build_event_tab(), "识别记录")

        self.statusBar().showMessage("就绪：先加载人脸库，再连接设备")
        self.load_gallery()

    # ------------------------------------------------------------- device tab
    def _build_device_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        conn = QGroupBox("串口（USB-CDC）")
        cl = QHBoxLayout(conn)
        self.cb_port = QComboBox()
        self.cb_port.setMinimumWidth(360)
        cl.addWidget(self.cb_port)
        b = QPushButton("刷新")
        b.clicked.connect(self.refresh_ports)
        cl.addWidget(b)
        self.btn_conn = QPushButton("连接并开始识别")
        self.btn_conn.clicked.connect(self.toggle_connection)
        cl.addWidget(self.btn_conn)
        cl.addStretch(1)
        lay.addWidget(conn)

        info = QGroupBox("设备信息")
        fl = QFormLayout(info)
        self.lb_serial = QLabel("—")
        self.lb_mac = QLabel("—")
        self.lb_fw = QLabel("—")
        self.lb_uid = QLabel("—")
        fl.addRow("芯片序列号", self.lb_serial)
        fl.addRow("MAC", self.lb_mac)
        fl.addRow("固件", self.lb_fw)
        fl.addRow("设备 ID", self.lb_uid)
        lay.addWidget(info)

        cmds = QHBoxLayout()
        b = QPushButton("读取设备信息")
        b.clicked.connect(self.on_read_info)
        cmds.addWidget(b)
        b = QPushButton("下发阈值到设备")
        b.clicked.connect(self.on_push_threshold)
        cmds.addWidget(b)
        b = QPushButton("重启设备")
        b.clicked.connect(self.on_reboot)
        cmds.addWidget(b)
        cmds.addStretch(1)
        lay.addLayout(cmds)

        hint = QLabel("设备只做：拍照 → 推 JPEG → 收 StaffID → 显示/报警。识别在本机完成。")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------- recognize tab
    def _build_recognize_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        big = QGroupBox("最近一次识别")
        fl = QFormLayout(big)
        self.lb_status = QLabel("—")
        self.lb_status.setStyleSheet("font-size:28px; font-weight:bold;")
        self.lb_staff = QLabel("—")
        self.lb_staff.setStyleSheet("font-size:32px; font-weight:bold; color:#0066cc;")
        self.lb_sim = QLabel("—")
        self.lb_latency = QLabel("—")
        fl.addRow("结论", self.lb_status)
        fl.addRow("StaffID", self.lb_staff)
        fl.addRow("相似度", self.lb_sim)
        fl.addRow("耗时", self.lb_latency)
        lay.addWidget(big)

        self.tb_log = QTableWidget(0, 6)
        self.tb_log.setHorizontalHeaderLabels(["时间", "seq", "StaffID", "结论", "相似度", "耗时ms"])
        self.tb_log.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.tb_log, 1)
        return w

    # ------------------------------------------------------------ person tab
    def _build_person_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        b = QPushButton("刷新")
        b.clicked.connect(self.refresh_persons)
        row.addWidget(b)
        b = QPushButton("授权")
        b.clicked.connect(lambda: self.on_set_authorized(True))
        row.addWidget(b)
        b = QPushButton("取消授权")
        b.clicked.connect(lambda: self.on_set_authorized(False))
        row.addWidget(b)
        b = QPushButton("导入人脸图（文件夹）")
        b.clicked.connect(self.on_import_folder)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.tb_person = QTableWidget(0, 4)
        self.tb_person.setHorizontalHeaderLabels(["StaffID", "姓名", "已授权", "照片数"])
        self.tb_person.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tb_person.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.tb_person, 1)
        return w

    # ------------------------------------------------------------- event tab
    def _build_event_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        b = QPushButton("刷新")
        b.clicked.connect(self.refresh_events)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.tb_event = QTableWidget(0, 5)
        self.tb_event.setHorizontalHeaderLabels(["时间", "结果", "StaffID", "相似度", "设备"])
        self.tb_event.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.tb_event, 1)
        return w

    # ------------------------------------------------------------- actions
    def _msg(self, text: str) -> None:
        self.statusBar().showMessage(text, 8000)

    def _err(self, title: str, exc: BaseException | str) -> None:
        detail = str(exc)
        self._msg(f"{title}: {detail}")
        QMessageBox.warning(self, title, detail)

    def load_gallery(self) -> None:
        try:
            self.recognizer = Recognizer()
            persons, embs = self.recognizer.gallery
            self.lb_gallery.setText(f"{persons} 人 / {embs} 张脸")
            self.lb_threshold.setText(f"阈值 {self.recognizer.threshold:.2f}")
            self._msg(f"人脸库已加载：{persons} 人")
        except Exception as exc:  # noqa: BLE001
            self.recognizer = None
            self._err("人脸库加载失败", exc)

    def refresh_ports(self) -> None:
        self.cb_port.clear()
        for p in list_serial_ports():
            tag = "★ " if p.is_espressif else ""
            self.cb_port.addItem(f"{tag}{p.device}  {p.description}", p.device)
        self._msg(f"发现 {self.cb_port.count()} 个串口")

    def toggle_connection(self) -> None:
        if self.link and self.link.is_open:
            self._stop_worker()
            return
        if self.recognizer is None:
            self._msg("先加载人脸库")
            return
        port = self.cb_port.currentData()
        if not port:
            self._msg("没有可用串口，先点刷新")
            return
        try:
            self.link = SerialLink(port, baud=921600)
            self.link.open()
        except Exception as exc:  # noqa: BLE001
            self.link = None
            self._err("串口打开失败", exc)
            return
        self.worker = SerialWorker(self.link, self.recognizer)
        self.worker.recognized.connect(self.on_result)
        self.worker.control.connect(self.on_control)
        self.worker.failed.connect(lambda m: self._msg(m))
        self.worker.start()
        self.btn_conn.setText("断开")
        self._msg(f"已连接 {port}，等待设备推图")

    def _stop_worker(self) -> None:
        if self.worker:
            self.worker.stop()
            self.worker.wait(3000)
            self.worker = None
        if self.link:
            self.link.close()
            self.link = None
        self.btn_conn.setText("连接并开始识别")
        self._msg("已断开")

    def on_result(self, r: dict) -> None:
        color = {"authorized": "#0a8f3c", "denied": "#c62828", "unknown": "#c62828"}.get(
            r["status"], "#666666"
        )
        label = {"authorized": "通过", "denied": "拒绝", "unknown": "未登记", "no_face": "无人脸"}.get(
            r["status"], r["status"]
        )
        self.lb_status.setText(label)
        self.lb_status.setStyleSheet(f"font-size:28px; font-weight:bold; color:{color};")
        self.lb_staff.setText(str(r["staff_id"]) if r["staff_id"] is not None else "—")
        self.lb_sim.setText("—" if r["similarity"] is None else f"{r['similarity']:.4f}")
        self.lb_latency.setText(f"{r['ms']:.0f} ms")

        row = self.tb_log.rowCount()
        self.tb_log.insertRow(0)
        for col, val in enumerate(
            [r.get("ts", ""), str(r.get("seq", "")), str(r.get("staff_id") or "-"),
             label, "" if r["similarity"] is None else f"{r['similarity']:.3f}",
             f"{r['ms']:.0f}"]
        ):
            self.tb_log.setItem(0, col, QTableWidgetItem(val))
        if row > 500:
            self.tb_log.removeRow(500)

    def on_control(self, obj: dict) -> None:
        if obj.get("ev") == "ready":
            self.lb_serial.setText(str(obj.get("serial", "—")))
            self.lb_mac.setText(str(obj.get("mac", "—")))
            self.lb_fw.setText(str(obj.get("fw", "—")))
            self.lb_uid.setText(str(obj.get("uid") or "—"))
            self._msg("设备已就绪")
        else:
            self._msg(f"设备消息: {json.dumps(obj, ensure_ascii=False)[:120]}")

    def on_read_info(self) -> None:
        if not (self.link and self.link.is_open):
            self._msg("先连接串口")
            return
        try:
            reply = self.link.info()
            if reply:
                self.on_control(reply)
            else:
                self._msg("设备未响应 info 命令")
        except Exception as exc:  # noqa: BLE001
            self._err("读取失败", exc)

    def on_push_threshold(self) -> None:
        if not (self.link and self.link.is_open):
            self._msg("先连接串口")
            return
        th = self.recognizer.threshold if self.recognizer else 0.55
        try:
            self.link.send({"cmd": "set_policy", "threshold": th})
            self._msg(f"已下发阈值 {th:.2f}")
        except Exception as exc:  # noqa: BLE001
            self._err("下发失败", exc)

    def on_reboot(self) -> None:
        if not (self.link and self.link.is_open):
            self._msg("先连接串口")
            return
        try:
            self.link.send({"cmd": "reboot"})
            self._msg("已发送重启")
        except Exception as exc:  # noqa: BLE001
            self._err("发送失败", exc)

    # ---- local DB views ----
    def _store(self):
        return self.recognizer.store if self.recognizer else None

    def refresh_persons(self) -> None:
        store = self._store()
        if not store:
            return
        rows = store.list_persons()
        self.tb_person.setRowCount(len(rows))
        for i, p in enumerate(rows):
            self.tb_person.setItem(i, 0, QTableWidgetItem(p["code"]))
            self.tb_person.setItem(i, 1, QTableWidgetItem(p.get("name") or ""))
            self.tb_person.setItem(i, 2, QTableWidgetItem("是" if p["authorized"] else "否"))
            self.tb_person.setItem(i, 3, QTableWidgetItem(str(p["photos"])))
        self._msg(f"{len(rows)} 人")

    def on_set_authorized(self, authorized: bool) -> None:
        store = self._store()
        r = self.tb_person.currentRow()
        item = self.tb_person.item(r, 0) if r >= 0 else None
        if not store or not item:
            self._msg("先选一行")
            return
        store.set_authorized(item.text(), authorized)
        self.refresh_persons()

    def on_import_folder(self) -> None:
        store = self._store()
        if not store:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择人脸图文件夹（文件名=StaffID）")
        if not folder:
            return
        from app.face import decode_image  # local import: server package

        ok = fail = 0
        for p in Path(folder).rglob("*"):
            if p.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp"}:
                continue
            img = decode_image(p.read_bytes())
            face = self.recognizer.engine.largest_face(img) if img is not None else None
            if face is None:
                fail += 1
                continue
            pid = store.ensure_person(p.stem)
            store.add_embedding(pid, face.embedding, source=str(p))
            ok += 1
        self.refresh_persons()
        self._msg(f"导入完成：成功 {ok}，失败 {fail}")

    def refresh_events(self) -> None:
        store = self._store()
        if not store:
            return
        rows = store.list_events(200)
        self.tb_event.setRowCount(len(rows))
        for i, e in enumerate(rows):
            self.tb_event.setItem(i, 0, QTableWidgetItem(e["created_at"]))
            self.tb_event.setItem(i, 1, QTableWidgetItem(e["decision"]))
            self.tb_event.setItem(i, 2, QTableWidgetItem(e.get("person_code") or "-"))
            sim = e.get("similarity")
            self.tb_event.setItem(i, 3, QTableWidgetItem("" if sim is None else f"{sim:.3f}"))
            self.tb_event.setItem(i, 4, QTableWidgetItem(e.get("device_uid") or "-"))
        self._msg(f"{len(rows)} 条记录")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_worker()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
