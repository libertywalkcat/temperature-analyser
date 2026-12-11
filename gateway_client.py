# ============================================================
#  gateway_client.py — TCP-клиент для одного INGICS гейтвея
# ============================================================

import socket
import threading
from datetime import datetime

from config import (
    TCP_CONNECT_TIMEOUT_SEC,
    TCP_RECV_TIMEOUT_SEC,
    TCP_RECV_BUFFER,
)
from parser import (
    parse_ingics_line, parse_ble_advertising_data,
    is_ibs06_packet, parse_mst01_packet,
)


def rssi_to_text(rssi: int | None) -> str:
    if rssi is None:
        return ""
    if rssi >= -50:
        return "Excellent"
    elif rssi >= -65:
        return "Good"
    elif rssi >= -80:
        return "Weak"
    else:
        return "Very weak"


class GatewayClient:
    """
    Управляет TCP-соединением с одним гейтвеем.

    После разбора каждого пакета вызывает on_packet(gateway_id, device_record).
    Статусные события передаются через on_status(gateway_id, status_str).
    """

    def __init__(
        self,
        gateway_id: str,
        ip: str,
        port: int,
        on_packet,   # callable(gateway_id: str, device_record: dict)
        on_status,   # callable(gateway_id: str, message: str)
    ):
        self.gateway_id = gateway_id
        self.ip         = ip
        self.port       = port
        self.on_packet  = on_packet
        self.on_status  = on_status

        self._running = False
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Управление соединением
    # ------------------------------------------------------------------

    def connect(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._reader_loop,
            daemon=True,
            name=f"gw-{self.gateway_id}",
        )
        self._thread.start()

    def disconnect(self):
        self._running = False
        try:
            if self._sock:
                self._sock.close()
        except Exception:
            pass

    @property
    def is_running(self) -> bool:
        return self._running

    # ------------------------------------------------------------------
    # Фоновый поток чтения
    # ------------------------------------------------------------------

    def _reader_loop(self):
        buffer = ""
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(TCP_CONNECT_TIMEOUT_SEC)
            self._sock.connect((self.ip, self.port))

            self.on_status(self.gateway_id, f"Connected to {self.ip}:{self.port}")
            self._sock.settimeout(TCP_RECV_TIMEOUT_SEC)

            while self._running:
                try:
                    chunk = self._sock.recv(TCP_RECV_BUFFER)
                    if not chunk:
                        self.on_status(self.gateway_id, "Connection closed by gateway")
                        break

                    buffer += chunk.decode("utf-8", errors="ignore")

                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        line = line.strip()
                        if line:
                            parsed = parse_ingics_line(line)
                            if parsed:
                                record = self._build_record(parsed)
                                self.on_packet(self.gateway_id, record)
                            else:
                                self.on_status(self.gateway_id, f"Unparsed: {line}")

                except socket.timeout:
                    continue

        except Exception as exc:
            self.on_status(self.gateway_id, f"Error: {exc}")

        finally:
            self._running = False
            try:
                if self._sock:
                    self._sock.close()
            except Exception:
                pass
            self.on_status(self.gateway_id, "Disconnected")

    # ------------------------------------------------------------------
    # Построение записи устройства
    # ------------------------------------------------------------------

    def _build_record(self, packet: dict) -> dict:
        ble_data  = parse_ble_advertising_data(packet["raw_hex"])
        mst01     = parse_mst01_packet(ble_data)

        record = {
            "tag_id":            packet["tag_id"],
            "gateway_id":        packet["gateway_id"],
            "rssi":              packet["rssi"],
            "signal":            rssi_to_text(packet["rssi"]),
            "name":              ble_data["name"],
            "report_type":       packet["report_type"],
            "tx_power":          ble_data["tx_power"],
            "manufacturer_data": ble_data["manufacturer_data"],
            "service_data":      ble_data["service_data"],
            "raw_hex":           packet["raw_hex"],
            "is_ibs06":          is_ibs06_packet(ble_data),
            "received_at":       packet["received_at"],
            "last_seen":         packet["received_at"].strftime("%Y-%m-%d %H:%M:%S"),
            # MST01 fields (None если устройство не является MST01)
            "is_mst01":          mst01 is not None,
            "temperature":       mst01["temperature"] if mst01 else None,
            "temp_unit":         mst01["unit"]        if mst01 else None,
            "temp_device_name":  mst01["device_name"] if mst01 else None,
            "temp_sensor_ok":    mst01["sensor_ok"]   if mst01 else None,
            "temp_error_code":   mst01["error_code"]  if mst01 else None,
        }
        return record
