# ============================================================
#  parser.py — Разбор строк INGICS и BLE Advertising Data
# ============================================================

from datetime import datetime
from config import IBS06_SERVICE_DATA_PREFIX


# ------------------------------------------------------------------
# Разбор строки протокола INGICS
# ------------------------------------------------------------------

def parse_ingics_line(line: str) -> dict | None:
    """
    Разбирает строку вида:
        $GPRP,39DD57A2FA2E,781C3C22233F,-82,02010218...[*TIMESTAMP]
        $RSPR,41574EC9D9F6,781C3C22233F,-89,020A0A...

    Возвращает словарь с полями или None, если строка не распознана.
    """
    line = line.strip()

    if not line.startswith("$"):
        return None

    # Некоторые конфигурации добавляют UNIX-timestamp после «*»
    timestamp_part = ""
    if "*" in line:
        main_part, timestamp_part = line.split("*", 1)
        timestamp_part = timestamp_part.strip()
    else:
        main_part = line

    parts = main_part.split(",")
    if len(parts) < 5:
        return None

    report_type = parts[0].lstrip("$").strip()
    tag_id      = parts[1].strip()
    gateway_id  = parts[2].strip()

    try:
        rssi = int(parts[3].strip())
    except ValueError:
        rssi = None

    raw_hex = parts[4].strip()

    return {
        "report_type": report_type,
        "tag_id":      tag_id,
        "gateway_id":  gateway_id,
        "rssi":        rssi,
        "raw_hex":     raw_hex,
        "timestamp":   timestamp_part,
        "received_at": datetime.now(),
    }


# ------------------------------------------------------------------
# Разбор BLE Advertising Data
# ------------------------------------------------------------------

def parse_ble_advertising_data(raw_hex: str) -> dict:
    """
    Разбирает BLE Advertising Data из HEX-строки.

    Структура поля:
        [length 1 byte][type 1 byte][data length-1 bytes]
    """
    result = {
        "name":              "",
        "flags":             "",
        "manufacturer_data": "",
        "service_data":      "",
        "tx_power":          "",
        "uuids":             [],
        "raw_fields":        [],
    }

    if not raw_hex:
        return result

    try:
        data = bytes.fromhex(raw_hex)
    except ValueError:
        return result

    i = 0
    while i < len(data):
        length = data[i]
        if length == 0:
            break

        field_end = i + 1 + length
        if field_end > len(data):
            break

        ad_type = data[i + 1]
        ad_data = data[i + 2:field_end]

        result["raw_fields"].append({
            "type": f"0x{ad_type:02X}",
            "data": ad_data.hex().upper(),
        })

        if ad_type == 0x01:                         # Flags
            result["flags"] = ad_data.hex().upper()

        elif ad_type in (0x08, 0x09):               # Local Name
            result["name"] = ad_data.decode("utf-8", errors="replace")

        elif ad_type == 0x0A and ad_data:            # TX Power Level
            tx = int.from_bytes(ad_data[:1], byteorder="little", signed=True)
            result["tx_power"] = str(tx)

        elif ad_type == 0xFF:                        # Manufacturer Specific Data
            result["manufacturer_data"] = ad_data.hex().upper()

        elif ad_type == 0x16:                        # Service Data — 16-bit UUID
            result["service_data"] = ad_data.hex().upper()

        elif ad_type in (0x02, 0x03, 0x06, 0x07):   # UUID lists
            result["uuids"].append(ad_data.hex().upper())

        i = field_end

    return result


# ------------------------------------------------------------------
# Определение устройства IBS06
# ------------------------------------------------------------------

def is_ibs06_packet(ble_data: dict) -> bool:
    """
    Возвращает True, если Service Data начинается с IBS06_SERVICE_DATA_PREFIX.
    """
    service_data = (ble_data.get("service_data") or "").replace(" ", "").upper()
    return service_data.startswith(IBS06_SERVICE_DATA_PREFIX)


# ------------------------------------------------------------------
# Разбор пакета MST01-PT100 (Minew Industrial Temperature Sensor)
# ------------------------------------------------------------------
#
#  Структура Manufacturer Data (AD Type 0xFF), offset от начала ad_data:
#  0-1  CompanyID     LE  0x0639  (= Minew Technologies)
#  2    Frame Type        0xCA    (Minew Connect V3)
#  3    Frame Version     0x05    (industrial temp/humi frame)
#  4    TH Frame Ver      0x02    (Industrial Temp&Humi Frames V2)
#  5    Device Info       1 byte  см. [Device Information]
#  6    Error Code        1 byte
#  7-9  Temperature    BE 3 bytes 16.8 fixed-point
#  10-11 Humidity      BE 2 bytes (0x8000 = invalid у MST01)
#  12-19 String        8 bytes  device name (UTF-8, null-padded)
#  20   Mark Status    1 byte
#  21   TBD            1 byte
#  22-23 Salt          BE 2 bytes
#  24-25 Digital Sig   BE 2 bytes
#
#  Примечание: parse_ble_advertising_data() возвращает manufacturer_data
#  как HEX-строку НАЧИНАЯ С CompanyID (то есть ad_data без AD Type).
# ------------------------------------------------------------------

MST01_COMPANY_ID   = bytes([0x39, 0x06])   # LE: 0x0639
MST01_FRAME_TYPE   = 0xCA
MST01_FRAME_VER    = 0x05
MST01_TH_FRAME_VER = 0x02

# Минимальная длина manufacturer_data в байтах (до конца Temperature)
MST01_MIN_LEN = 10


def parse_mst01_packet(ble_data: dict) -> dict | None:
    """
    Разбирает Manufacturer Data пакета MST01-PT100.

    Возвращает словарь:
        {
            "temperature":  float,   # °C, округлённая до 1 знака
            "device_name":  str,
            "battery":      int | None,   # % (из device info frame, если доступен)
            "error_code":   int,
            "screen_ok":    bool,
            "sensor_ok":    bool,
            "unit":         "C" | "F",
        }
    или None, если пакет не является MST01.
    """
    mfr_hex = (ble_data.get("manufacturer_data") or "").replace(" ", "").upper()
    if not mfr_hex:
        return None

    try:
        data = bytes.fromhex(mfr_hex)
    except ValueError:
        return None

    if len(data) < MST01_MIN_LEN:
        return None

    # Проверяем сигнатуру
    if data[0:2] != MST01_COMPANY_ID:
        return None
    if data[2] != MST01_FRAME_TYPE:
        return None
    if data[3] != MST01_FRAME_VER:
        return None
    if data[4] != MST01_TH_FRAME_VER:
        return None

    device_info = data[5]
    error_code  = data[6]

    # Temperature: 3 байта BE, формат 16.8 fixed-point
    # Целая часть — старшие 16 бит, дробная — младшие 8 бит
    raw_temp = int.from_bytes(data[7:10], byteorder="big", signed=True)
    temperature = round(raw_temp / 256.0, 1)

    # Device name (8 байт, null-terminated UTF-8)
    device_name = ""
    if len(data) >= 20:
        name_bytes = data[12:20]
        device_name = name_bytes.rstrip(b"\x00").decode("utf-8", errors="replace")

    # Device Info bits
    screen_ok = not bool((device_info >> 4) & 0x01)   # bit 4: 0=Normal
    sensor_ok = not bool((device_info >> 5) & 0x01)   # bit 5: 0=Normal
    unit      = "F" if ((device_info >> 7) & 0x01) else "C"  # bit 7

    return {
        "temperature": temperature,
        "device_name": device_name,
        "error_code":  error_code,
        "screen_ok":   screen_ok,
        "sensor_ok":   sensor_ok,
        "unit":        unit,
    }


def is_mst01_packet(ble_data: dict) -> bool:
    """Быстрая проверка: является ли пакет MST01."""
    return parse_mst01_packet(ble_data) is not None
