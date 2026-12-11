# ============================================================
#  app.py — Главное окно приложения BLE Gateway Viewer
# ============================================================

import threading
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime

from config import GATEWAYS, CLEANUP_INTERVAL_SEC
from device_store import DeviceStore
from gateway_client import GatewayClient
from temperature_logger import TemperatureLogger
from temperature_tab import TemperatureTab


# ------------------------------------------------------------------
# Вспомогательный виджет: вкладка одного гейтвея
# ------------------------------------------------------------------

class GatewayTab:
    """
    Содержит таблицу устройств и лог для одного гейтвея.
    Отображает только те устройства, у которых данный гейтвей — лучший.
    Колонка Temperature заполняется только для MST01-датчиков.
    """

    COLUMNS = (
        "tag_id", "rssi", "signal", "temperature", "name",
        "report_type", "tx_power", "last_seen",
        "manufacturer_data", "service_data", "raw_hex",
    )
    HEADINGS = {
        "tag_id":            "Device / Tag ID",
        "rssi":              "RSSI",
        "signal":            "Signal",
        "temperature":       "Temperature",
        "name":              "Name",
        "report_type":       "Type",
        "tx_power":          "TX Power",
        "last_seen":         "Last Seen",
        "manufacturer_data": "Manufacturer Data",
        "service_data":      "Service Data",
        "raw_hex":           "Raw HEX",
    }
    WIDTHS = {
        "tag_id":            130,
        "rssi":               60,
        "signal":            100,
        "temperature":       100,
        "name":              140,
        "report_type":        70,
        "tx_power":           70,
        "last_seen":         150,
        "manufacturer_data": 200,
        "service_data":      200,
        "raw_hex":           300,
    }

    def __init__(self, parent_notebook: ttk.Notebook, gw_cfg: dict):
        self.gateway_id = gw_cfg["id"]
        self.ip         = gw_cfg["ip"]
        self.port       = gw_cfg["port"]

        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text=f"  {self.gateway_id}  ")

        self._build_widgets()

    def _build_widgets(self):
        ctrl = ttk.Frame(self.frame)
        ctrl.pack(fill="x", padx=6, pady=4)

        ttk.Label(ctrl, text=f"IP: {self.ip}   Port: {self.port}").pack(side="left")
        self.status_label = ttk.Label(ctrl, text="Disconnected", foreground="gray")
        self.status_label.pack(side="left", padx=14)
        self.device_count_label = ttk.Label(ctrl, text="Devices: 0")
        self.device_count_label.pack(side="right", padx=6)

        tree_frame = ttk.Frame(self.frame)
        tree_frame.pack(fill="both", expand=True, padx=6)

        self.tree = ttk.Treeview(tree_frame, columns=self.COLUMNS, show="headings")
        for col in self.COLUMNS:
            self.tree.heading(col, text=self.HEADINGS[col])
            self.tree.column(col, width=self.WIDTHS[col], anchor="w")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical",   command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        # Подсветка строк MST01
        self.tree.tag_configure("mst01", foreground="#1565C0")

        log_frame = ttk.Frame(self.frame)
        log_frame.pack(fill="x", padx=6, pady=4)
        self.log_text = tk.Text(log_frame, height=5, state="disabled")
        log_sb = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_sb.set)
        self.log_text.pack(side="left", fill="x", expand=True)
        log_sb.pack(side="right", fill="y")

    # ------------------------------------------------------------------
    # Публичные методы
    # ------------------------------------------------------------------

    def set_status(self, text: str, connected: bool = False):
        color = "#007700" if connected else "gray"
        self.status_label.config(text=text, foreground=color)

    def log(self, message: str):
        now = datetime.now().strftime("%H:%M:%S")
        self.log_text.config(state="normal")
        self.log_text.insert("end", f"[{now}] {message}\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def upsert_row(self, tag_id: str, record: dict):
        temp    = record.get("temperature")
        is_mst01 = record.get("is_mst01", False)
        temp_str = (
            f"{temp:.1f} °{record.get('temp_unit', 'C')}"
            if (is_mst01 and temp is not None) else ""
        )

        values = (
            record.get("tag_id",            ""),
            record.get("rssi",              ""),
            record.get("signal",            ""),
            temp_str,
            record.get("name",              ""),
            record.get("report_type",       ""),
            record.get("tx_power",          ""),
            record.get("last_seen",         ""),
            record.get("manufacturer_data", ""),
            record.get("service_data",      ""),
            record.get("raw_hex",           ""),
        )

        tags = ("mst01",) if is_mst01 else ()

        if self.tree.exists(tag_id):
            self.tree.item(tag_id, values=values, tags=tags)
        else:
            self.tree.insert("", "end", iid=tag_id, values=values, tags=tags)
        self._update_count()

    def remove_row(self, tag_id: str):
        if self.tree.exists(tag_id):
            self.tree.delete(tag_id)
        self._update_count()

    def clear(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._update_count()

    def _update_count(self):
        n = len(self.tree.get_children())
        self.device_count_label.config(text=f"Devices: {n}")


# ------------------------------------------------------------------
# Главное приложение
# ------------------------------------------------------------------

class BleGatewayApp:
    def __init__(self, root: tk.Tk):
        self.root  = root
        self.root.title("INGICS BLE Gateway Viewer")
        self.root.geometry("1280x760")

        self.store   = DeviceStore()
        self.clients: dict[str, GatewayClient] = {}
        self.tabs:    dict[str, GatewayTab]    = {}

        self._filter_ibs06 = False

        self.store.add_listener(self._on_store_event)

        self._build_widgets()
        self._create_clients()

        # Логгер температуры
        self._temp_logger = TemperatureLogger(
            device_store=self.store,
            on_tick=self._schedule_chart_refresh,
        )
        self._load_temp_history()
        self._temp_logger.start()

        # Поток очистки устаревших устройств
        threading.Thread(
            target=self._cleanup_loop, daemon=True, name="cleanup"
        ).start()

    # ------------------------------------------------------------------
    # Интерфейс
    # ------------------------------------------------------------------

    def _build_widgets(self):
        toolbar = ttk.Frame(self.root)
        toolbar.pack(fill="x", padx=10, pady=6)

        self.btn_connect_all = ttk.Button(
            toolbar, text="Connect All", command=self._connect_all
        )
        self.btn_connect_all.pack(side="left", padx=4)

        self.btn_disconnect_all = ttk.Button(
            toolbar, text="Disconnect All", command=self._disconnect_all, state="disabled"
        )
        self.btn_disconnect_all.pack(side="left", padx=4)

        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=8)

        self.btn_filter = ttk.Button(
            toolbar, text="Filter IBS06: OFF", command=self._toggle_filter
        )
        self.btn_filter.pack(side="left", padx=4)

        self.global_status = ttk.Label(toolbar, text="")
        self.global_status.pack(side="right", padx=10)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=4)

        # Вкладки гейтвеев
        for gw_cfg in GATEWAYS:
            tab = GatewayTab(self.notebook, gw_cfg)
            self.tabs[gw_cfg["id"]] = tab

        # Вкладка температурного лога (последняя)
        self._temp_tab = TemperatureTab(self.notebook, self.store)

    # ------------------------------------------------------------------
    # Клиенты
    # ------------------------------------------------------------------

    def _create_clients(self):
        for gw_cfg in GATEWAYS:
            gw_id = gw_cfg["id"]
            client = GatewayClient(
                gateway_id=gw_id,
                ip=gw_cfg["ip"],
                port=gw_cfg["port"],
                on_packet=self._on_packet,
                on_status=self._on_client_status,
            )
            self.clients[gw_id] = client

    def _connect_all(self):
        for client in self.clients.values():
            if not client.is_running:
                client.connect()
        self.btn_connect_all.config(state="disabled")
        self.btn_disconnect_all.config(state="normal")

    def _disconnect_all(self):
        for client in self.clients.values():
            client.disconnect()
        self.btn_connect_all.config(state="normal")
        self.btn_disconnect_all.config(state="disabled")

    # ------------------------------------------------------------------
    # Фильтр IBS06
    # ------------------------------------------------------------------

    def _toggle_filter(self):
        self._filter_ibs06 = not self._filter_ibs06
        label = "ON" if self._filter_ibs06 else "OFF"
        self.btn_filter.config(text=f"Filter IBS06: {label}")
        self._refresh_all_tabs()

    def _should_show(self, record: dict) -> bool:
        if not self._filter_ibs06:
            return True
        return bool(record.get("is_ibs06", False))

    # ------------------------------------------------------------------
    # Колбэки из фоновых потоков
    # ------------------------------------------------------------------

    def _on_packet(self, gw_id: str, record: dict):
        """Вызывается из потока GatewayClient."""
        self.store.update(gw_id, record)

        # Если пакет от MST01 — передаём в логгер температуры
        if record.get("is_mst01") and record.get("temperature") is not None:
            self._temp_logger.push(
                tag_id=record["tag_id"],
                gateway_id=gw_id,
                temperature=record["temperature"],
                sensor_ok=record.get("temp_sensor_ok", True),
                error_code=record.get("temp_error_code", 0),
            )

    def _on_client_status(self, gw_id: str, message: str):
        connected = "connected" in message.lower() and "dis" not in message.lower()
        self.root.after(0, lambda: self._apply_status(gw_id, message, connected))

    def _apply_status(self, gw_id: str, message: str, connected: bool):
        tab = self.tabs.get(gw_id)
        if tab:
            tab.set_status(message, connected=connected)
            tab.log(message)

    def _on_store_event(self, tag_id: str, gateway_id: str, event: str):
        self.root.after(0, lambda: self._handle_store_event(tag_id, gateway_id, event))

    def _handle_store_event(self, tag_id: str, gateway_id: str, event: str):
        if event == "upsert":
            self._redistribute_device(tag_id)
        elif event == "delete":
            self._remove_device_from_tabs(tag_id)

    # ------------------------------------------------------------------
    # Логика распределения устройств по вкладкам
    # ------------------------------------------------------------------

    def _redistribute_device(self, tag_id: str):
        best_gw = self.store.best_gateway_for(tag_id)
        if best_gw is None:
            return

        record = self.store.get_record(tag_id, best_gw)
        if record is None:
            return

        for gw_id, tab in self.tabs.items():
            if gw_id == best_gw:
                if self._should_show(record):
                    tab.upsert_row(tag_id, record)
                else:
                    tab.remove_row(tag_id)
            else:
                tab.remove_row(tag_id)

        # Обновляем вкладку температур для MST01
        if record.get("is_mst01"):
            self._temp_tab.upsert_sensor(tag_id, record)

    def _remove_device_from_tabs(self, tag_id: str):
        best_gw = self.store.best_gateway_for(tag_id)
        if best_gw is not None:
            self._redistribute_device(tag_id)
            return

        for tab in self.tabs.values():
            tab.remove_row(tag_id)
        self._temp_tab.remove_sensor(tag_id)

    def _refresh_all_tabs(self):
        for tab in self.tabs.values():
            tab.clear()
        for tag_id in self.store.all_tag_ids():
            self._redistribute_device(tag_id)

    # ------------------------------------------------------------------
    # График температуры
    # ------------------------------------------------------------------

    def _schedule_chart_refresh(self):
        """Вызывается из потока логгера — планирует перерисовку в UI."""
        self.root.after(0, self._temp_tab.refresh_chart)

    def _load_temp_history(self):
        """Загружает историю из CSV при старте."""
        history = self._temp_logger.load_history_from_csv()
        for tag_id, points in history.items():
            for ts, temp in points:
                self.store.add_temp_point(tag_id, ts, temp)

    # ------------------------------------------------------------------
    # Очистка устаревших устройств
    # ------------------------------------------------------------------

    def _cleanup_loop(self):
        import time
        while True:
            time.sleep(CLEANUP_INTERVAL_SEC)
            self.store.cleanup_stale()
