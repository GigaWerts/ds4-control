"""Shared helpers for the DS4 Tool scripts.

This module centralizes DualShock 4 discovery, battery parsing and config
handling so the GUI and the background daemons stay consistent.
"""

import glob
import json
import os
import re
import select
import subprocess
import tempfile

APP_NAME = "DS4 Tool"
APP_VERSION = "1.4"
APP_ID = "io.github.felipe.Ds4Tool"
SERVICE_NAME = "ds4-combo.service"
AUTOSTART_PATH = os.path.expanduser(
    "~/.config/autostart/io.github.felipe.Ds4Tool.desktop"
)
APP_EXEC = os.path.expanduser("~/.local/bin/ds4-tool")

CONFIG_PATH = os.environ.get("DS4_CONFIG_PATH") or os.path.expanduser(
    "~/.config/ds4-tool/config.json"
)
DEFAULT_CONFIG = {
    "combo": [314, 315],  # Share + Options
    "hold": 0.8,
    "touchpad_mouse": False,
    "low_battery_notify": True,
    "mac": "",
}

# Names used by the hid-playstation driver:
#   Bluetooth -> "Wireless Controller" (+ "... Touchpad" / "... Motion Sensors")
#   USB       -> "Sony Interactive Entertainment Wireless Controller" (...)
# Older hid-sony kernels used "Sony Computer Entertainment ...".
DEVICE_NAME = "Wireless Controller"
USB_DEVICE_NAME = "Sony Interactive Entertainment Wireless Controller"
LEGACY_CONTROLLER_NAMES = (
    DEVICE_NAME.lower(),
    "sony computer entertainment wireless controller",
    USB_DEVICE_NAME.lower(),
)
SUBDEVICE_WORDS = (
    "touchpad", "motion", "sensor", "accelerometer", "dualsense", "dualedge",
)

BATTERY_GLOBS = (
    "/sys/class/power_supply/ps-controller-battery-*",
    "/sys/class/power_supply/sony_controller_battery_*",  # legacy hid-sony
    "/sys/class/power_supply/*dualshock*",
)
STATUS_LABELS = {
    "charging": "carregando",
    "discharging": "descarregando",
    "full": "carregada",
    "not charging": "sem carregar",
    "unknown": "",
    "": "",
}
LEVEL_LABELS = {
    "full": "cheia", "high": "alta", "normal": "normal",
    "low": "baixa", "critical": "crítica", "unknown": "",
}

PRESETS = [
    ("Azul", (0, 120, 255)),
    ("Roxo", (140, 0, 255)),
    ("Vermelho", (255, 0, 0)),
    ("Verde", (0, 255, 60)),
    ("Branco", (255, 255, 255)),
]


def _read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #

def _raw_config():
    try:
        with open(CONFIG_PATH) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config():
    data = _raw_config()
    cfg = dict(DEFAULT_CONFIG)

    combo = data.get("combo", DEFAULT_CONFIG["combo"])
    try:
        combo = [int(c) for c in combo]
    except (TypeError, ValueError):
        combo = list(DEFAULT_CONFIG["combo"])
    combo = list(dict.fromkeys(combo))
    if len(combo) < 2:
        combo = list(DEFAULT_CONFIG["combo"])
    cfg["combo"] = combo

    try:
        hold = float(data.get("hold", DEFAULT_CONFIG["hold"]))
    except (TypeError, ValueError):
        hold = DEFAULT_CONFIG["hold"]
    cfg["hold"] = max(0.2, min(5.0, hold))

    # Touchpad mouse support is opt-in: only an explicit true enables it.
    cfg["touchpad_mouse"] = data.get("touchpad_mouse", False) is True
    cfg["low_battery_notify"] = data.get("low_battery_notify", True) is not False
    mac = data.get("mac", "")
    cfg["mac"] = normalize_mac(str(mac) if mac else "")
    return cfg


def save_config(config):
    """Atomically writes the config, preserving unknown keys."""
    path = CONFIG_PATH
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    data = _raw_config()
    data.update(config)
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- #
# Device discovery
# --------------------------------------------------------------------------- #

def input_devices():
    for sysdir in sorted(glob.glob("/sys/class/input/event*")):
        name = _read_text(os.path.join(sysdir, "device", "name"))
        if name:
            yield sysdir, name


def hid_info(sysdir):
    """Input and parent HID uevents, lowercased."""
    return (
        _read_text(os.path.join(sysdir, "device", "uevent"))
        + "\n"
        + _read_text(os.path.join(sysdir, "device", "device", "uevent"))
    ).lower()


def is_ds4_hid(sysdir, name):
    """Confirms this is a Sony DualShock 4, not another 'Wireless Controller'."""
    if "054c" in hid_info(sysdir):  # Sony vendor id
        return True
    return name.lower() in LEGACY_CONTROLLER_NAMES


def find_event_device():
    """Gamepad event device (ignores touchpad and sensors), USB or Bluetooth."""
    for sysdir, name in input_devices():
        low = name.lower()
        if "wireless controller" not in low:
            continue
        if any(word in low for word in SUBDEVICE_WORDS):
            continue
        if is_ds4_hid(sysdir, name):
            return "/dev/input/" + os.path.basename(sysdir)
    return None


def find_touchpad_device():
    for sysdir, name in input_devices():
        low = name.lower()
        if "touchpad" not in low or "wireless controller" not in low:
            continue
        if any(word in low for word in ("dualsense", "dualedge")):
            continue
        if is_ds4_hid(sysdir, name):
            return "/dev/input/" + os.path.basename(sysdir)
    return None


def connection_type(event_path=None):
    """Returns 'usb', 'bluetooth' or None based on the HID bus."""
    path = event_path or find_event_device()
    if not path:
        return None
    sysdir = "/sys/class/input/" + os.path.basename(path)
    uevent = _read_text(os.path.join(sysdir, "device", "uevent")).lower()
    match = re.search(r"^product=(\d+)/", uevent, re.MULTILINE)
    if match:
        bus = int(match.group(1))
        if bus == 0x05:  # BUS_BLUETOOTH
            return "bluetooth"
        if bus == 0x03:  # BUS_USB
            return "usb"
    info = hid_info(sysdir)
    if "hid_id=0005" in info or "b0005" in info or "uhid" in info:
        return "bluetooth"
    if "hid_id=0003" in info or "b0003" in info or "hid_phys=usb" in info:
        return "usb"
    return None


def find_led_base():
    candidates = sorted(glob.glob("/sys/class/leds/input*:red"))
    for red in candidates:
        base = red[: -len(":red")]
        uevent = _read_text(os.path.join(red, "device", "uevent")).lower()
        if "wireless controller" in uevent or "0000054c" in uevent:
            return base
    for red in candidates:
        base = red[: -len(":red")]
        if all(os.path.exists(f"{base}:{c}") for c in ("green", "blue")):
            return base
    return None


def find_hidraw_device():
    """DualShock 4 hidraw node (USB or Bluetooth), not DualSense."""
    for sysdir in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        uevent = _read_text(os.path.join(sysdir, "device", "uevent"))
        match = re.search(
            r"HID_ID=[0-9A-Fa-f]{4}:([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8})",
            uevent,
        )
        if not match or int(match.group(1), 16) != 0x054C:  # Sony
            continue
        name_match = re.search(r"^HID_NAME=(.+)$", uevent, re.MULTILINE)
        name = name_match.group(1).strip().lower() if name_match else ""
        if "wireless controller" not in name or "dualsense" in name:
            continue
        return "/dev/" + os.path.basename(sysdir)
    return None


def fd_matches(fd, path):
    """True when an open fd still refers to the device node at path."""
    try:
        current = os.fstat(fd)
        target = os.stat(path)
    except OSError:
        return False
    return (
        current.st_rdev != 0
        and current.st_rdev == target.st_rdev
        and current.st_ino == target.st_ino
    )


# --------------------------------------------------------------------------- #
# Controller MAC address
# --------------------------------------------------------------------------- #

_MAC_CACHE = None


def normalize_mac(value):
    value = (value or "").strip()
    if not re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", value):
        return ""
    return value.upper()


def _mac_from_sysfs():
    for event in (find_event_device(), find_touchpad_device()):
        if not event:
            continue
        sysdir = "/sys/class/input/" + os.path.basename(event)
        for parts in (("device", "uevent"), ("device", "device", "uevent")):
            text = _read_text(os.path.join(sysdir, *parts))
            match = re.search(
                r'^UNIQ="?([0-9A-Fa-f:]{17})"?', text, re.MULTILINE
            )
            if match:
                mac = normalize_mac(match.group(1))
                if mac:
                    return mac
    for hidraw in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        text = _read_text(os.path.join(hidraw, "device", "uevent"))
        upper = text.upper()
        if "054C:05C4" not in upper and "054C:09CC" not in upper:
            continue
        match = re.search(r"^HID_UNIQ=([0-9A-Fa-f:]{17})", text, re.MULTILINE)
        if match:
            mac = normalize_mac(match.group(1))
            if mac:
                return mac
    return ""


def _mac_from_bluetoothctl():
    for args in (["devices", "Paired"], ["devices"]):
        try:
            result = subprocess.run(
                ["bluetoothctl", *args],
                capture_output=True,
                text=True,
                timeout=4,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        for line in result.stdout.splitlines():
            match = re.match(
                r"^\s*Device\s+([0-9A-Fa-f:]{17})\s+(.*)$", line
            )
            if not match:
                continue
            name = match.group(2).strip().lower()
            if (
                "wireless controller" in name
                and "dualsense" not in name
                and "dualedge" not in name
            ):
                mac = normalize_mac(match.group(1))
                if mac:
                    return mac
    return ""


def detect_mac(refresh=False):
    """Finds the controller MAC: config -> sysfs -> bluetoothctl."""
    global _MAC_CACHE
    configured = normalize_mac(load_config().get("mac", ""))
    if configured:
        return configured
    if _MAC_CACHE and not refresh:
        return _MAC_CACHE
    mac = _mac_from_sysfs() or _mac_from_bluetoothctl()
    if mac:
        _MAC_CACHE = mac
        return mac
    return None


# --------------------------------------------------------------------------- #
# Battery: sysfs and raw HID report
# --------------------------------------------------------------------------- #

def _preferred_mac():
    mac = _mac_from_sysfs()
    if mac:
        return mac.lower()
    return normalize_mac(load_config().get("mac", "")).lower()


def _battery_supplies():
    seen, supplies = set(), []
    for pattern in BATTERY_GLOBS:
        for path in sorted(glob.glob(pattern)):
            if path not in seen:
                seen.add(path)
                supplies.append(path)
    if not supplies:
        for path in sorted(glob.glob("/sys/class/power_supply/*")):
            info = (
                _read_text(os.path.join(path, "uevent"))
                + "\n"
                + _read_text(os.path.join(path, "device", "uevent"))
            ).lower()
            if "054c" in info or "ps-controller" in info or "sony" in info:
                supplies.append(path)
    mac = _preferred_mac()
    supplies.sort(key=lambda path: 0 if mac and mac in path.lower() else 1)
    return supplies


def parse_ds4_battery(data):
    """Extracts level, cable and capacity from a raw DualShock 4 report."""
    if not data:
        return None

    report_id = data[0]
    if report_id == 0x11 and len(data) >= 78:      # Bluetooth report
        status = data[32]
    elif report_id == 0x01 and len(data) >= 64:    # USB report
        status = data[30]
    else:
        return None

    level = status & 0x0F
    cable = bool(status & 0x10)

    if cable:
        if level == 11:                            # fully charged
            return {"level": 10, "capacity": 100, "status": "full",
                    "charging": True, "cable": True}
        if level <= 9:
            return {"level": level, "capacity": level * 10 + 5,
                    "status": "charging", "charging": True, "cable": True}
        if level == 10:
            return {"level": 10, "capacity": 100, "status": "charging",
                    "charging": True, "cable": True}
        # 0xA/0xB/0xF: voltage, temperature or charge error.
        return {"level": None, "capacity": 0, "status": "not charging",
                "charging": False, "cable": True}

    if level <= 9:
        return {"level": level, "capacity": level * 10 + 5,
                "status": "discharging", "charging": False, "cable": False}
    if level == 10:
        return {"level": 10, "capacity": 100, "status": "discharging",
                "charging": False, "cable": False}
    return {"level": None, "capacity": 0, "status": "unknown",
            "charging": False, "cable": False}


class HidBatteryReader:
    """Non-blocking reader that keeps the hidraw fd open between polls."""

    def __init__(self):
        self.path = None
        self.fd = None
        self.latest = None

    def close(self):
        fd = self.fd
        self.fd = None
        self.path = None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def _drain(self):
        latest = None
        fd = self.fd
        if fd is None:
            return None
        for _ in range(4096):
            try:
                data = os.read(fd, 128)
            except BlockingIOError:
                break
            except OSError:
                self.close()
                return None
            if not data:
                break
            parsed = parse_ds4_battery(data)
            if parsed:
                latest = parsed
        return latest

    def read(self, wait=0.0):
        path = find_hidraw_device()
        if not path:
            self.close()
            self.latest = None
            return None
        if self.fd is not None and (
            self.path != path or not fd_matches(self.fd, path)
        ):
            self.close()
        if self.fd is None:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                self.path = None
                self.latest = None
                return None
            self.path, self.fd = path, fd
            self.latest = None

        parsed = self._drain()
        if parsed is not None:
            self.latest = parsed
        if self.latest is None and wait > 0 and self.fd is not None:
            try:
                ready, _, _ = select.select([self.fd], [], [], wait)
            except (OSError, ValueError):
                self.close()
                return None
            if ready:
                parsed = self._drain()
                if parsed is not None:
                    self.latest = parsed
        return self.latest


_DEFAULT_HID_READER = HidBatteryReader()


def read_hid_battery(wait=0.0):
    return _DEFAULT_HID_READER.read(wait=wait)


def close_hid_battery():
    _DEFAULT_HID_READER.close()


def battery_capacity():
    for supply in _battery_supplies():
        value = _read_text(os.path.join(supply, "capacity"))
        if value.isdigit():
            return max(0, min(100, int(value)))
    return None


def battery_status():
    for supply in _battery_supplies():
        value = _read_text(os.path.join(supply, "status"))
        if value:
            return value
    return None


def battery_level():
    """Textual capacity_level, used when there is no numeric percentage."""
    for supply in _battery_supplies():
        value = _read_text(os.path.join(supply, "capacity_level"))
        if not value:
            uevent = _read_text(os.path.join(supply, "uevent"))
            match = re.search(
                r"^POWER_SUPPLY_CAPACITY_LEVEL=(\w+)", uevent, re.MULTILINE
            )
            value = match.group(1) if match else ""
        if value:
            return LEVEL_LABELS.get(value.lower(), value.lower())
    return None


def battery_info(wait=0.0):
    capacity = battery_capacity()
    status = battery_status() or ""
    level_label = battery_level()
    bucket = None
    level = None
    cable = None
    source = "sysfs"

    raw = read_hid_battery(wait=wait)
    if raw:
        source = "hid"
        cable = raw["cable"]
        if raw["level"] is not None:
            level = raw["level"]
            if level <= 9:
                bucket = (level * 10, level * 10 + 9)
        if raw["capacity"] is not None:
            capacity = raw["capacity"]
        status = raw["status"].capitalize() if raw["status"] else status

    if source == "sysfs" and capacity is not None:
        # The kernel reports the midpoint of each bucket (5, 15, ..., 95).
        if 5 <= capacity <= 95 and capacity % 10 == 5:
            level = (capacity - 5) // 10
            bucket = (level * 10, level * 10 + 9)

    return {
        "capacity": capacity,
        "status": status,
        "level": level,
        "level_label": level_label,
        "bucket": bucket,
        "charging": status.lower() in ("charging", "full"),
        "cable": cable,
        "source": source,
        "available": capacity is not None or bool(status) or level_label is not None,
    }


# --------------------------------------------------------------------------- #
# LED helpers
# --------------------------------------------------------------------------- #

def parse_hex_color(text):
    value = text.strip().lower()
    if value in ("off", "apagado", "desligado"):
        return (0, 0, 0)
    if value.startswith("#"):
        value = value[1:]
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6 or not re.fullmatch(r"[0-9a-f]{6}", value):
        raise ValueError(f"cor inválida: {text!r}")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def scale_color(rgb, brightness):
    factor = max(0, min(100, brightness)) / 100
    return tuple(round(channel * factor) for channel in rgb)


# --------------------------------------------------------------------------- #
# Autostart
# --------------------------------------------------------------------------- #

def autostart_enabled():
    return os.path.exists(AUTOSTART_PATH)


def set_autostart(enabled):
    if enabled:
        os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=DS4 Tool\n"
            "Comment=Configura o DualShock 4 e mostra a bateria\n"
            f"Exec={APP_EXEC}\n"
            "Icon=input-gaming\n"
            "Terminal=false\n"
            "StartupNotify=true\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        with open(AUTOSTART_PATH, "w") as f:
            f.write(content)
    else:
        try:
            os.remove(AUTOSTART_PATH)
        except FileNotFoundError:
            pass
