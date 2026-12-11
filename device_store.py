# ============================================================
#  device_store.py — Централизованное хранилище устройств
# ============================================================
#
#  Структура данных:
#
#  _rssi_table[tag_id][gateway_id] = {rssi, received_at, ...device fields}
#
#  Для каждого tag_id «лучшим» гейтвеем считается тот,
#  у которого RSSI максимальный (наименее отрицательный).
#
# ============================================================

import threading
from collections import deque
from datetime import datetime
from config import DEVICE_TIMEOUT_SEC, TEMP_CHART_MAX_POINTS


class DeviceStore:
    """
    Потокобезопасное хранилище BLE-устройств.

    Хранит последний пакет от каждой пары (tag_id, gateway_id).
    Предоставляет методы для определения «лучшего» гейтвея
    и удаления устаревших записей.
    """

    def __init__(self):
        self._lock = threading.Lock()
        # _rssi_table[tag_id][gateway_id] = device_record dict
        self._rssi_table: dict[str, dict[str, dict]] = {}

        # Коллбэки вида callback(tag_id, gateway_id, event)
        # event: "upsert" | "delete"
        self._listeners: list = []

        # История температуры MST01: {tag_id: deque([(datetime, float)])}
        # Доступ через add_temp_point / get_temp_history
        self._temp_history: dict[str, deque] = {}

    # ------------------------------------------------------------------
    # Подписка на изменения
    # ------------------------------------------------------------------

    def add_listener(self, callback):
        """Зарегистрировать функцию-наблюдатель."""
        self._listeners.append(callback)

    def _notify(self, tag_id: str, gateway_id: str, event: str):
        for cb in self._listeners:
            try:
                cb(tag_id, gateway_id, event)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Запись нового пакета
    # ------------------------------------------------------------------

    def update(self, gateway_id: str, device_record: dict):
        """
        Сохраняет или обновляет запись устройства от конкретного гейтвея.
        device_record должен содержать хотя бы: tag_id, rssi, received_at.
        """
        tag_id = device_record["tag_id"]

        with self._lock:
            if tag_id not in self._rssi_table:
                self._rssi_table[tag_id] = {}

            old = self._rssi_table[tag_id].get(gateway_id, {})

            # Не затираем ранее полученные полезные поля пустыми значениями
            merged = {**old, **{k: v for k, v in device_record.items() if v not in (None, "")}}
            # received_at всегда обновляем
            merged["received_at"] = device_record["received_at"]
            # is_ibs06 — однажды True, навсегда True
            merged["is_ibs06"] = device_record.get("is_ibs06", False) or old.get("is_ibs06", False)

            self._rssi_table[tag_id][gateway_id] = merged

        self._notify(tag_id, gateway_id, "upsert")

    # ------------------------------------------------------------------
    # Удаление устаревших записей
    # ------------------------------------------------------------------

    def cleanup_stale(self) -> list[tuple[str, str]]:
        """
        Удаляет записи, не обновлявшиеся дольше DEVICE_TIMEOUT_SEC.
        Возвращает список удалённых пар (tag_id, gateway_id).
        """
        now = datetime.now()
        deleted = []

        with self._lock:
            for tag_id in list(self._rssi_table.keys()):
                gw_map = self._rssi_table[tag_id]
                for gw_id in list(gw_map.keys()):
                    age = (now - gw_map[gw_id]["received_at"]).total_seconds()
                    if age > DEVICE_TIMEOUT_SEC:
                        del gw_map[gw_id]
                        deleted.append((tag_id, gw_id))

                if not gw_map:
                    del self._rssi_table[tag_id]

        for tag_id, gw_id in deleted:
            self._notify(tag_id, gw_id, "delete")

        return deleted

    # ------------------------------------------------------------------
    # Чтение данных
    # ------------------------------------------------------------------

    def best_gateway_for(self, tag_id: str) -> str | None:
        """
        Возвращает gateway_id с максимальным RSSI для данного tag_id.
        Возвращает None, если устройство не найдено.
        """
        with self._lock:
            gw_map = self._rssi_table.get(tag_id)
            if not gw_map:
                return None
            return max(gw_map, key=lambda gw: gw_map[gw].get("rssi") or -999)

    def get_record(self, tag_id: str, gateway_id: str) -> dict | None:
        """Возвращает запись устройства от конкретного гейтвея."""
        with self._lock:
            return dict(self._rssi_table.get(tag_id, {}).get(gateway_id, {}))

    def get_best_record(self, tag_id: str) -> dict | None:
        """Возвращает запись устройства от лучшего гейтвея."""
        best_gw = self.best_gateway_for(tag_id)
        if best_gw is None:
            return None
        return self.get_record(tag_id, best_gw)

    def all_tag_ids(self) -> list[str]:
        with self._lock:
            return list(self._rssi_table.keys())

    # ------------------------------------------------------------------
    # История температуры MST01
    # ------------------------------------------------------------------

    def add_temp_point(self, tag_id: str, timestamp: datetime, temperature: float):
        """Добавляет точку замера температуры в историю устройства."""
        with self._lock:
            if tag_id not in self._temp_history:
                self._temp_history[tag_id] = deque(maxlen=TEMP_CHART_MAX_POINTS)
            self._temp_history[tag_id].append((timestamp, temperature))

    def get_temp_history(self, tag_id: str) -> list[tuple]:
        """Возвращает список (datetime, float) для данного устройства."""
        with self._lock:
            hist = self._temp_history.get(tag_id)
            return list(hist) if hist else []

    def all_mst01_tag_ids(self) -> list[str]:
        """Возвращает tag_id всех устройств, у которых есть история температуры."""
        with self._lock:
            return list(self._temp_history.keys())

    def tag_ids_for_gateway(self, gateway_id: str) -> list[str]:
        """
        Возвращает tag_id, для которых данный гейтвей является лучшим.
        """
        with self._lock:
            result = []
            for tag_id, gw_map in self._rssi_table.items():
                if not gw_map:
                    continue
                best = max(gw_map, key=lambda gw: gw_map[gw].get("rssi") or -999)
                if best == gateway_id:
                    result.append(tag_id)
            return result
