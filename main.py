# ============================================================
#  main.py — Точка входа BLE Gateway Viewer
# ============================================================

import tkinter as tk
from app import BleGatewayApp


def main():
    root = tk.Tk()
    app = BleGatewayApp(root)

    # Корректное завершение при закрытии окна
    def on_close():
        app._disconnect_all()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
