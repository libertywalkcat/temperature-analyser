# ============================================================
#  temperature_logger.py — Логирование температуры MST01
# ============================================================
#
#  Работает в отдельном потоке.
#  Каждые TEMP_LOG_INTERVAL_SEC секунд:
#   1. Берёт из буфера последнее значение температуры для каждого датчика
#   2. Пишет строку в CSV
#   3. Добавляет точку в DeviceStore (для графика)
#   4. Вызывает on_tick() — чтобы UI мог обновить график
# ============================================================

import csv
import os
import threading
import time
from datetime import datetime

from config import TEMP_LOG_INTERVAL_SEC, TEMP_CSV_PATH

CSV_HEADER = ["timestamp", "tag_id", "gateway_id", "temperature_c", "sensor_ok", "error_code"]


class TemperatureLogger:
    """
    Агрегирует показания температуры и пишет их в CSV
    с интервалом TEMP_LOG_INTERVAL_SEC.
    """

    def __init__(self, device_store, on_tick=None):
        """
        device_store : DeviceStore — для записи исторических точек
        on_tick      : callable() | None — вызывается в потоке логгера
                       после каждой записи (UI может запланировать перерисовку)
        """
        self._store    = device_store
        self._on_tick  = on_tick
        self._lock     = threading.Lock()

        # Буфер: {tag_id: {gateway_id, temperature, sensor_ok, error_code, ts}}
        self._buffer: dict[str, dict] = {}

        self._running = False
        self._thread: threading.Thread | None = None

        self._ensure_csv()

    # ------------------------------------------------------------------
    # Запуск / остановка
    # ------------------------------------------------------------------

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="temp-logger"
        )
        self._thread.start()

    def stop(self):
        self._running = False

    # ------------------------------------------------------------------
    # Приём новых данных от gateway_client (вызывается из любого потока)
    # ------------------------------------------------------------------

    def push(self, tag_id: str, gateway_id: str, temperature: float,
             sensor_ok: bool = True, error_code: int = 0):
        """Обновляет буфер последним значением температуры."""
        with self._lock:
            self._buffer[tag_id] = {
                "gateway_id":  gateway_id,
                "temperature": temperature,
                "sensor_ok":   sensor_ok,
                "error_code":  error_code,
                "ts":          datetime.now(),
            }

    # ------------------------------------------------------------------
    # Фоновый поток
    # ------------------------------------------------------------------

    def _loop(self):
        while self._running:
            time.sleep(TEMP_LOG_INTERVAL_SEC)
            self._flush()
            if self._on_tick:
                try:
                    self._on_tick()
                except Exception:
                    pass

    def _flush(self):
        """Записывает накопленные точки в CSV и DeviceStore."""
        with self._lock:
            snapshot = dict(self._buffer)

        if not snapshot:
            return

        now = datetime.now()

        try:
            with open(TEMP_CSV_PATH, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                for tag_id, entry in snapshot.items():
                    row = [
                        now.strftime("%Y-%m-%d %H:%M:%S"),
                        tag_id,
                        entry["gateway_id"],
                        entry["temperature"],
                        1 if entry["sensor_ok"] else 0,
                        entry["error_code"],
                    ]
                    writer.writerow(row)
                    # Добавляем точку в хранилище для графика
                    self._store.add_temp_point(tag_id, now, entry["temperature"])
        except Exception as exc:
            print(f"[TemperatureLogger] CSV write error: {exc}")

    # ------------------------------------------------------------------
    # Вспомогательные
    # ------------------------------------------------------------------

    def _ensure_csv(self):
        """Создаёт CSV с заголовком, если файл не существует."""
        if not os.path.exists(TEMP_CSV_PATH):
            try:
                with open(TEMP_CSV_PATH, "w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(CSV_HEADER)
            except Exception as exc:
                print(f"[TemperatureLogger] Cannot create CSV: {exc}")

    def load_history_from_csv(self) -> dict[str, list[tuple]]:
        """
        Загружает историю из CSV в DeviceStore при старте программы.
        Возвращает {tag_id: [(datetime, float), ...]}.
        """
        result: dict[str, list] = {}
        if not os.path.exists(TEMP_CSV_PATH):
            return result
        try:
            with open(TEMP_CSV_PATH, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    tag_id = row.get("tag_id", "").strip()
                    ts_str = row.get("timestamp", "").strip()
                    temp_s = row.get("temperature_c", "").strip()
                    if not (tag_id and ts_str and temp_s):
                        continue
                    try:
                        ts   = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
                        temp = float(temp_s)
                        result.setdefault(tag_id, []).append((ts, temp))
                    except (ValueError, TypeError):
                        continue
        except Exception as exc:
            print(f"[TemperatureLogger] CSV read error: {exc}")
        return result
