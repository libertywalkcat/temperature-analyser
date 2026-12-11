# ============================================================
#  temperature_tab.py — Вкладка «Temperature Log»
# ============================================================
#
#  Содержит:
#   • Таблицу с последними показаниями каждого MST01-датчика
#   • Интерактивный график (matplotlib embedded в tkinter)
#     с историей температуры до TEMP_CHART_MAX_POINTS точек
#   • Выбор датчиков для отображения на графике
# ============================================================

import tkinter as tk
from tkinter import ttk
from datetime import datetime

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.dates as mdates

from config import TEMP_CSV_PATH


# Палитра линий для нескольких датчиков
_COLORS = [
    "#2196F3", "#F44336", "#4CAF50", "#FF9800",
    "#9C27B0", "#00BCD4", "#795548", "#E91E63",
]


class TemperatureTab:
    """
    Виджет вкладки логирования температуры.
    Добавляется в Notebook основного приложения.
    """

    COLUMNS = ("tag_id", "gateway_id", "temperature", "sensor_ok",
                "error_code", "last_seen")
    HEADINGS = {
        "tag_id":      "Device / Tag ID",
        "gateway_id":  "Best Gateway",
        "temperature": "Temperature",
        "sensor_ok":   "Sensor",
        "error_code":  "Error",
        "last_seen":   "Last Seen",
    }
    WIDTHS = {
        "tag_id":      150,
        "gateway_id":  100,
        "temperature": 110,
        "sensor_ok":    80,
        "error_code":   70,
        "last_seen":   160,
    }

    def __init__(self, parent_notebook: ttk.Notebook, device_store):
        self._store = device_store
        self._selected_tags: set[str] = set()   # tag_id выбранных датчиков
        self._color_map: dict[str, str] = {}    # tag_id → цвет линии

        self.frame = ttk.Frame(parent_notebook)
        parent_notebook.add(self.frame, text="  🌡 Temperature  ")

        self._build_widgets()

    # ------------------------------------------------------------------
    # Построение интерфейса
    # ------------------------------------------------------------------

    def _build_widgets(self):
        # Разделяем окно: слева — таблица + управление, справа — график
        pane = ttk.PanedWindow(self.frame, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=6, pady=6)

        # ---- Левая панель ----
        left = ttk.Frame(pane)
        pane.add(left, weight=1)

        ttk.Label(left, text="MST01 Sensors", font=("", 10, "bold")).pack(anchor="w", pady=(0, 4))

        # Таблица датчиков
        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(tree_frame, columns=self.COLUMNS, show="headings",
                                  selectmode="extended")
        for col in self.COLUMNS:
            self.tree.heading(col, text=self.HEADINGS[col])
            self.tree.column(col, width=self.WIDTHS[col], anchor="w")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        self.tree.bind("<<TreeviewSelect>>", self._on_selection_changed)

        # Кнопки под таблицей
        btn_row = ttk.Frame(left)
        btn_row.pack(fill="x", pady=4)
        ttk.Button(btn_row, text="Select All",  command=self._select_all).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Clear All",   command=self._select_none).pack(side="left", padx=2)

        # Информация о CSV
        self._csv_label = ttk.Label(left, text=f"CSV: {TEMP_CSV_PATH}", foreground="gray",
                                     font=("", 8))
        self._csv_label.pack(anchor="w", pady=(4, 0))

        # ---- Правая панель: график ----
        right = ttk.Frame(pane)
        pane.add(right, weight=3)

        chart_header = ttk.Frame(right)
        chart_header.pack(fill="x")
        ttk.Label(chart_header, text="Temperature History",
                  font=("", 10, "bold")).pack(side="left")
        self._point_count_label = ttk.Label(chart_header, text="", foreground="gray",
                                             font=("", 8))
        self._point_count_label.pack(side="right", padx=6)

        # matplotlib Figure
        self._fig = Figure(figsize=(8, 4), dpi=96, tight_layout=True)
        self._ax  = self._fig.add_subplot(111)
        self._configure_axes()

        self._canvas = FigureCanvasTkAgg(self._fig, master=right)
        self._canvas.get_tk_widget().pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    # Публичные методы (вызываются из BleGatewayApp)
    # ------------------------------------------------------------------

    def upsert_sensor(self, tag_id: str, record: dict):
        """Добавляет или обновляет строку датчика в таблице."""
        temp = record.get("temperature")
        temp_str = (
            f"{temp:.1f} °{record.get('temp_unit', 'C')}"
            if temp is not None else "—"
        )
        sensor_ok   = record.get("temp_sensor_ok")
        sensor_str  = "✓ OK" if sensor_ok else ("✗ Error" if sensor_ok is not None else "—")
        error_code  = record.get("temp_error_code")
        error_str   = f"0x{error_code:02X}" if error_code is not None else "—"

        values = (
            tag_id,
            record.get("gateway_id", ""),
            temp_str,
            sensor_str,
            error_str,
            record.get("last_seen", ""),
        )

        if self.tree.exists(tag_id):
            self.tree.item(tag_id, values=values)
        else:
            # Назначаем цвет новому датчику
            if tag_id not in self._color_map:
                idx = len(self._color_map) % len(_COLORS)
                self._color_map[tag_id] = _COLORS[idx]
                self._selected_tags.add(tag_id)   # авто-выбор нового датчика

            color = self._color_map[tag_id]
            self.tree.insert("", "end", iid=tag_id, values=values,
                             tags=(f"color_{tag_id}",))
            self.tree.tag_configure(f"color_{tag_id}", foreground=color)

    def remove_sensor(self, tag_id: str):
        """Удаляет датчик из таблицы."""
        if self.tree.exists(tag_id):
            self.tree.delete(tag_id)

    def refresh_chart(self):
        """Перерисовывает график по данным из DeviceStore."""
        self._ax.cla()
        self._configure_axes()

        total_points = 0
        for tag_id in list(self._selected_tags):
            history = self._store.get_temp_history(tag_id)
            if not history:
                continue
            times = [ts   for ts, _ in history]
            temps = [temp for _, temp in history]
            total_points += len(history)

            color = self._color_map.get(tag_id, "#2196F3")
            self._ax.plot(times, temps,
                          label=tag_id[-8:],   # короткий ID для легенды
                          color=color,
                          linewidth=1.5,
                          marker=".",
                          markersize=3)

        if self._selected_tags:
            self._ax.legend(loc="upper left", fontsize=7, framealpha=0.7)

        self._canvas.draw_idle()
        self._point_count_label.config(text=f"Points on chart: {total_points}")

    # ------------------------------------------------------------------
    # Вспомогательные
    # ------------------------------------------------------------------

    def _configure_axes(self):
        self._ax.set_xlabel("Time", fontsize=8)
        self._ax.set_ylabel("Temperature (°C)", fontsize=8)
        self._ax.tick_params(labelsize=7)
        self._ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
        self._ax.xaxis.set_major_locator(mdates.AutoDateLocator())
        self._fig.autofmt_xdate(rotation=30, ha="right")
        self._ax.grid(True, linestyle="--", alpha=0.4)

    def _on_selection_changed(self, _event=None):
        selected = set(self.tree.selection())
        self._selected_tags = selected if selected else set(self.tree.get_children())
        self.refresh_chart()

    def _select_all(self):
        self.tree.selection_set(self.tree.get_children())
        self._on_selection_changed()

    def _select_none(self):
        self.tree.selection_remove(self.tree.selection())
        self._selected_tags = set()
        self.refresh_chart()
