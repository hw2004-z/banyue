import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from banyue.models import BoardDesign, PinAssignment, parse_gpio  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def make_design(pins):
    return BoardDesign(name="TEST", pins=pins)


class ParseGpioTests(unittest.TestCase):
    def test_accepts_int_string_and_prefix(self):
        self.assertEqual(parse_gpio(4), 4)
        self.assertEqual(parse_gpio("4"), 4)
        self.assertEqual(parse_gpio("GPIO4"), 4)
        self.assertEqual(parse_gpio("gpio18"), 18)

    def test_rejects_invalid(self):
        with self.assertRaises(ValueError):
            parse_gpio("SDA")
        with self.assertRaises(ValueError):
            parse_gpio(True)


class ValidationTests(unittest.TestCase):
    def test_duplicate_gpio_is_error(self):
        design = make_design(
            [
                PinAssignment("SDA", 4),
                PinAssignment("SCL", 4),
            ]
        )
        codes = {issue.code for issue in design.validate()}
        self.assertIn("PIN_DUPLICATE_GPIO", codes)

    def test_strapping_pin_is_warning(self):
        design = make_design([PinAssignment("LED", 8)])
        issues = design.validate()
        self.assertEqual([issue.code for issue in issues], ["PIN_STRAPPING"])
        self.assertEqual(issues[0].level, "warning")

    def test_strapping_pin_can_be_opted_in(self):
        design = make_design([PinAssignment("LED", 8, allow_strapping=True)])
        self.assertEqual(design.validate(), [])

    def test_roundtrip(self):
        design = BoardDesign.from_dict(
            {
                "name": "DEMO",
                "version": "0.2",
                "mcu": "ESP32-C3",
                "board_size_mm": [45, 35],
                "pins": [{"signal": "SDA", "gpio": "GPIO4", "peripheral": "I2C"}],
                "components": [{"ref": "U1", "value": "ESP32-C3-MINI-1"}],
                "nets": [{"name": "I2C_SDA", "members": ["U1:IO4", "U2:SDA"]}],
                "locked": {"motor_imu_min_mm": 10},
            }
        )
        again = BoardDesign.from_dict(design.to_dict())
        self.assertEqual(again.name, "DEMO")
        self.assertEqual(again.pins[0].gpio, 4)
        self.assertEqual(again.board_size_mm, (45.0, 35.0))
        self.assertEqual(again.locked["motor_imu_min_mm"], 10)


class NetValidationTests(unittest.TestCase):
    def test_unknown_ref_and_pin_conflict_are_errors(self):
        design = BoardDesign.from_dict(
            {
                "name": "NET-TEST",
                "components": [{"ref": "U1", "value": "MCU"}],
                "nets": [
                    {"name": "A", "members": ["U1:1", "U9:1"]},
                    {"name": "B", "members": ["U1:1", "U1:2"]},
                ],
            }
        )
        codes = {issue.code for issue in design.validate()}
        self.assertIn("NET_UNKNOWN_REF", codes)
        self.assertIn("NET_PIN_CONFLICT", codes)

    def test_locked_board_size_must_match(self):
        design = BoardDesign.from_dict(
            {"name": "SIZE", "board_size_mm": [45, 35], "locked": {"board_size_mm": [40, 30]}}
        )
        self.assertIn("LOCKED_SIZE_MISMATCH", {issue.code for issue in design.validate()})


class ExampleDesignTests(unittest.TestCase):
    def test_vest_mb_example_has_no_errors(self):
        design = BoardDesign.load(EXAMPLES / "vest_mb.design.json")
        issues = design.validate()
        errors = [issue for issue in issues if issue.level == "error"]
        self.assertEqual(errors, [])

    def test_example_pins_are_unique(self):
        design = BoardDesign.load(EXAMPLES / "vest_mb.design.json")
        gpios = [pin.gpio for pin in design.pins]
        self.assertEqual(len(gpios), len(set(gpios)))


if __name__ == "__main__":
    unittest.main()
