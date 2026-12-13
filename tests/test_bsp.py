import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from banyue.bsp import macro_name, render_board_config  # noqa: E402
from banyue.models import BoardDesign, PinAssignment  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class MacroNameTests(unittest.TestCase):
    def test_sanitizes_signal(self):
        self.assertEqual(macro_name("I2C_SDA"), "BANYUE_PIN_I2C_SDA")
        self.assertEqual(macro_name("usb-dm"), "BANYUE_PIN_USB_DM")
        self.assertEqual(macro_name("A/B"), "BANYUE_PIN_A_B")

    def test_polarity_suffix_is_preserved(self):
        self.assertEqual(macro_name("USB_D+"), "BANYUE_PIN_USB_D_P")
        self.assertEqual(macro_name("USB_D-"), "BANYUE_PIN_USB_D_N")
        self.assertNotEqual(macro_name("USB_D+"), macro_name("USB_D-"))


class RenderTests(unittest.TestCase):
    def test_contains_board_and_pins(self):
        design = BoardDesign.load(EXAMPLES / "vest_mb.design.json")
        header = render_board_config(design)
        self.assertIn('#define BANYUE_BOARD_NAME "VEST-MB"', header)
        self.assertIn("#define BANYUE_PIN_I2C_SDA 4", header)
        self.assertIn("#define BANYUE_PIN_PAIR_KEY 3", header)
        self.assertIn("#define BANYUE_PIN_COUNT 7", header)
        self.assertIn("motor_imu_min_mm", header)
        self.assertNotIn("known_issues", header)

    def test_rejects_colliding_macro_names(self):
        design = BoardDesign(
            name="X",
            pins=[PinAssignment("A-B", 1), PinAssignment("A_B", 2)],
        )
        with self.assertRaises(ValueError):
            render_board_config(design)


if __name__ == "__main__":
    unittest.main()
