"""Line-delimited JSON over the device's USB-Serial/JTAG port.

Protocol (one JSON object per line, both directions):
  host -> device   {"cmd":"info"}
  device -> host   {"ok":true,"serial":"...","mac":"...","fw":"3.0","uid":"","server":""}
  host -> device   {"cmd":"provision","uid":"...","token":"...","server":"http://...",
                    "wifi_ssid":"...","wifi_pass":"..."}
  host -> device   {"cmd":"reboot"}

The device firmware is not written yet; this module is deliberately tolerant:
it reports timeouts/errors as strings instead of raising, so the GUI can show
"设备未响应" without crashing.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

import serial
from serial.tools import list_ports

ESPRESSIF_VID = 0x303A


@dataclass
class PortInfo:
    device: str
    description: str
    hwid: str
    is_espressif: bool


def list_serial_ports() -> list[PortInfo]:
    out = []
    for p in list_ports.comports():
        out.append(
            PortInfo(
                device=p.device,
                description=p.description or "",
                hwid=p.hwid or "",
                is_espressif=(p.vid == ESPRESSIF_VID) or "303A" in (p.hwid or "").upper(),
            )
        )
    return sorted(out, key=lambda x: (not x.is_espressif, x.device))


class SerialLink:
    def __init__(self, port: str, baud: int = 921600):
        self.port = port
        self.baud = baud
        self._ser: serial.Serial | None = None

    # ---- lifecycle ----
    def open(self) -> None:
        # DTR/RTS must stay low or the ESP32-S3 auto-resets on open.
        self._ser = serial.Serial(self.port, self.baud, timeout=0.5)
        try:
            self._ser.dtr = False
            self._ser.rts = False
        except Exception:
            pass

    def close(self) -> None:
        if self._ser:
            try:
                self._ser.close()
            finally:
                self._ser = None

    @property
    def is_open(self) -> bool:
        return bool(self._ser and self._ser.is_open)

    # ---- io ----
    def read_some(self, timeout: float = 0.2) -> bytes:
        """Non-blocking-ish read: whatever is buffered, else wait up to timeout."""
        if not self.is_open:
            return b""
        self._ser.timeout = timeout
        waiting = self._ser.in_waiting
        if waiting:
            return self._ser.read(waiting)
        return self._ser.read(1) or b""

    def write_raw(self, data: bytes) -> None:
        if not self.is_open:
            raise RuntimeError("serial port is not open")
        self._ser.write(data)
        self._ser.flush()

    def send(self, obj: dict) -> None:
        if not self.is_open:
            raise RuntimeError("serial port is not open")
        self._ser.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        self._ser.flush()

    def read_reply(self, timeout: float = 3.0) -> dict | None:
        """Wait for the first JSON line from the device."""
        if not self.is_open:
            raise RuntimeError("serial port is not open")
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self._ser.readline()
            if not line:
                continue
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("{"):
                continue  # boot log noise: "I (123) wifi: ..."
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                continue
        return None

    def call(self, obj: dict, timeout: float = 3.0) -> dict | None:
        self.send(obj)
        return self.read_reply(timeout)

    # ---- convenience ----
    def info(self, timeout: float = 3.0) -> dict | None:
        return self.call({"cmd": "info"}, timeout)

    def provision(self, uid: str, token: str, server: str,
                  wifi_ssid: str = "", wifi_pass: str = "", timeout: float = 6.0) -> dict | None:
        return self.call(
            {"cmd": "provision", "uid": uid, "token": token, "server": server,
             "wifi_ssid": wifi_ssid, "wifi_pass": wifi_pass},
            timeout,
        )
