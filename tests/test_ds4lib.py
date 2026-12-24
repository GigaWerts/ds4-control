import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ds4lib  # noqa: E402


def usb_report(status):
    data = bytearray(64)
    data[0] = 0x01
    data[30] = status
    return bytes(data)


def bt_report(status):
    data = bytearray(78)
    data[0] = 0x11
    data[32] = status
    return bytes(data)


class BatteryParsingTests(unittest.TestCase):
    def test_usb_discharging_level(self):
        parsed = ds4lib.parse_ds4_battery(usb_report(0x07))
        self.assertEqual(parsed["level"], 7)
        self.assertEqual(parsed["capacity"], 75)
        self.assertEqual(parsed["status"], "discharging")
        self.assertFalse(parsed["charging"])
        self.assertFalse(parsed["cable"])

    def test_usb_charging_level(self):
        parsed = ds4lib.parse_ds4_battery(usb_report(0x13))
        self.assertEqual(parsed["level"], 3)
        self.assertEqual(parsed["capacity"], 35)
        self.assertEqual(parsed["status"], "charging")
        self.assertTrue(parsed["charging"])
        self.assertTrue(parsed["cable"])

    def test_usb_cable_full(self):
        parsed = ds4lib.parse_ds4_battery(usb_report(0x1B))
        self.assertEqual(parsed["level"], 10)
        self.assertEqual(parsed["capacity"], 100)
        self.assertEqual(parsed["status"], "full")

    def test_usb_cable_error(self):
        parsed = ds4lib.parse_ds4_battery(usb_report(0x1E))
        self.assertIsNone(parsed["level"])
        self.assertEqual(parsed["capacity"], 0)
        self.assertEqual(parsed["status"], "not charging")
        self.assertFalse(parsed["charging"])

    def test_bluetooth_report(self):
        parsed = ds4lib.parse_ds4_battery(bt_report(0x05))
        self.assertEqual(parsed["level"], 5)
        self.assertEqual(parsed["capacity"], 55)
        self.assertEqual(parsed["status"], "discharging")

    def test_invalid_reports(self):
        self.assertIsNone(ds4lib.parse_ds4_battery(b""))
        self.assertIsNone(ds4lib.parse_ds4_battery(b"\x01" * 10))
        self.assertIsNone(ds4lib.parse_ds4_battery(b"\x99" * 100))


class ColorTests(unittest.TestCase):
    def test_parse_hex_color(self):
        self.assertEqual(ds4lib.parse_hex_color("#00aaff"), (0, 170, 255))
        self.assertEqual(ds4lib.parse_hex_color("0af"), (0, 170, 255))
        self.assertEqual(ds4lib.parse_hex_color("off"), (0, 0, 0))
        with self.assertRaises(ValueError):
            ds4lib.parse_hex_color("zzzzzz")

    def test_scale_color(self):
        self.assertEqual(ds4lib.scale_color((100, 200, 50), 50), (50, 100, 25))
        self.assertEqual(ds4lib.scale_color((100, 200, 50), 0), (0, 0, 0))
        self.assertEqual(ds4lib.scale_color((100, 200, 50), 250), (100, 200, 50))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.old_path = ds4lib.CONFIG_PATH
        self.tmp = tempfile.TemporaryDirectory()
        ds4lib.CONFIG_PATH = os.path.join(self.tmp.name, "config.json")

    def tearDown(self):
        ds4lib.CONFIG_PATH = self.old_path
        self.tmp.cleanup()

    def test_defaults(self):
        cfg = ds4lib.load_config()
        self.assertEqual(cfg["combo"], [314, 315])
        self.assertFalse(cfg["touchpad_mouse"])
        self.assertTrue(cfg["low_battery_notify"])

    def test_invalid_hold_does_not_reset_combo(self):
        ds4lib.save_config({"combo": [310, 311], "hold": 1.2})
        with open(ds4lib.CONFIG_PATH) as f:
            text = f.read().replace("1.2", '"bad"')
        with open(ds4lib.CONFIG_PATH, "w") as f:
            f.write(text)
        cfg = ds4lib.load_config()
        self.assertEqual(cfg["combo"], [310, 311])
        self.assertEqual(cfg["hold"], ds4lib.DEFAULT_CONFIG["hold"])

    def test_save_preserves_unknown_keys(self):
        with open(ds4lib.CONFIG_PATH, "w") as f:
            f.write('{"future": 42, "hold": 1.0}')
        ds4lib.save_config({"combo": [314, 315]})
        with open(ds4lib.CONFIG_PATH) as f:
            import json
            data = json.load(f)
        self.assertEqual(data["future"], 42)
        self.assertEqual(data["hold"], 1.0)

    def test_combo_deduplicates(self):
        with open(ds4lib.CONFIG_PATH, "w") as f:
            f.write('{"combo": [314, 314, 315]}')
        self.assertEqual(ds4lib.load_config()["combo"], [314, 315])


if __name__ == "__main__":
    unittest.main()
