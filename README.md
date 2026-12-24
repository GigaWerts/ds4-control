# DS4 Tool

A small Linux desktop utility and background daemons for the Sony DualShock 4.
It works over both Bluetooth and USB and provides:

- a GTK 4 / libadwaita window with battery status, LED color/brightness,
  rumble test, shutdown combo and touchpad control;
- raw HID battery reading, with the kernel sysfs fallback;
- background services that keep the touchpad disabled as a mouse (default)
  and power off the controller when a button combo is held;
- a command-line interface for diagnostics and scripting.

## Files

| File | Purpose |
| --- | --- |
| `ds4-tool` | GTK/Adw window and CLI entry point |
| `ds4-touchpad` | Background daemon that grabs the touchpad with `EVIOCGRAB` |
| `ds4-combo-off` | Background daemon that disconnects the controller on a held combo |
| `ds4-off` | One-shot helper to disconnect the controller |
| `ds4-install-permissions` | Installs the udev rules and LED helper (sudo/pkexec) |
| `ds4lib.py` | Shared device discovery, battery and config helpers |
| `install.sh` | Installs/updates scripts, desktop entries and user services |

Installed paths:

- `~/.local/bin/` — scripts
- `~/.local/lib/ds4-tool/ds4lib.py` — shared module
- `~/.local/share/applications/ds4-tool.desktop` and desktop shortcut
- `~/.config/systemd/user/ds4-touchpad.service`, `ds4-combo.service`
- `~/.config/autostart/io.github.felipe.Ds4Tool.desktop`
- `~/.config/ds4-tool/config.json`

## Requirements

- Linux with `hid-playstation` (or legacy `hid-sony`) and `evdev`
- Python 3 with PyGObject, GTK 4 and libadwaita 1
- BlueZ (`bluetoothctl`) for Bluetooth control
- `systemd` user session for the two background services

## Installation / update

```bash
cd path/to/ds4-control
./install.sh            # asks for sudo only if the udev rule changed
./install.sh --no-udev  # skip the sudo step
```

The installer copies all scripts, writes desktop entries and user services,
and is idempotent. The udev rule grants the desktop user access to the
controller LED, touchpad and hidraw (battery) nodes.

## Battery

The DualShock 4 reports battery in 11 levels (0–10), each covering roughly
10%. The kernel driver exposes the midpoint of each bucket (level 7 becomes
`75%`). DS4 Tool reads the raw HID report when available and shows the real
level with its range, for example `≈75% (70–79%)`. If raw access is not
available it falls back to sysfs and reconstructs the range from the midpoint.

The battery reader is non-blocking: polling the GUI never waits on the
hidraw device.

## Touchpad as mouse

Disabled by default. When `touchpad_mouse` is absent or anything other than
`true` in `~/.config/ds4-tool/config.json`, the daemon grabs the touchpad
device with `EVIOCGRAB`, so the cursor stops moving and clicking while the
rest of the controller keeps working. Enable it in the window or with:

```bash
ds4-tool --touchpad on
ds4-tool --touchpad off
ds4-tool --touchpad status
```

## Command line

```bash
ds4-tool --check                 # human-readable diagnostics
ds4-tool --check --json          # JSON diagnostics
ds4-tool --version
ds4-tool --led 00aaff            # set LED color (RRGGBB, #RGB or off)
ds4-tool --led ff0000 --brightness 50
ds4-tool --rumble 500 --strength 70
ds4-tool --touchpad on|off|status
ds4-touchpad --status
ds4-combo-off --status
ds4-off
```

`--check` exits with status 0 when a controller is connected and 1 otherwise.

## Configuration

`~/.config/ds4-tool/config.json` (written atomically, unknown keys preserved):

```json
{
  "combo": [314, 315],
  "hold": 0.8,
  "touchpad_mouse": false,
  "low_battery_notify": true,
  "mac": ""
}
```

- `combo`: evdev key codes for the shutdown combo (default Share + Options)
- `hold`: seconds to hold the combo (0.2–5.0)
- `touchpad_mouse`: `true` re-enables the touchpad as a mouse
- `low_battery_notify`: desktop notification at or below 15% while discharging
- `mac`: optional Bluetooth address; auto-detected from sysfs / `bluetoothctl`
  when empty

The shutdown combo daemon reloads the configuration automatically when the
file changes.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Credits

- Linux kernel `hid-playstation` / `hid-sony` drivers (GPL-2.0) served as the
  protocol reference for DualShock 4 battery reports.
- GTK 4, libadwaita and PyGObject are used for the window.
- Icons come from the system theme (`input-gaming`, Adwaita battery icons).
- "DualShock", "PlayStation" and Sony are trademarks of Sony Interactive
  Entertainment; this project is not affiliated with or endorsed by Sony.

## Usage notice

Personal, non-commercial project. Not intended for sale, resale or
commercial distribution.

## AI usage

Parts of this project were created, reviewed or documented with AI tools,
including **OpenCode**.
