"""流水线纯逻辑测试：设计模型差异与冻结约束校验（不依赖 EDA）。"""

from __future__ import annotations

import unittest

from banyue.flow import diff_designs
from banyue.models import BoardDesign


def make_design(**overrides):
    payload = {
        "name": "TEST-BOARD",
        "version": "0.1",
        "board_size_mm": [40, 30],
        "components": [
            {"ref": "U1", "value": "ESP32-C3-MINI-1", "footprint": "WIFIM", "locked": True},
            {"ref": "R1", "value": "10kΩ", "footprint": "R0603"},
        ],
        "nets": [{"name": "GND", "members": ["U1:GND", "R1:2"]}],
        "locked": {"board_size_mm": [40, 30], "antenna_keepout_mm": 15},
    }
    payload.update(overrides)
    return BoardDesign.from_dict(payload)


class DiffDesignsTest(unittest.TestCase):
    def test_identical_designs_have_no_changes(self) -> None:
        diff = diff_designs(make_design(), make_design())
        self.assertEqual(diff["components"]["added"], [])
        self.assertEqual(diff["components"]["removed"], [])
        self.assertEqual(diff["nets"]["changed"], [])
        self.assertEqual(diff["locked_broken"], [])

    def test_detects_component_and_net_changes(self) -> None:
        new = make_design(
            components=[
                {"ref": "U1", "value": "ESP32-C3-MINI-1", "footprint": "WIFIM", "locked": True},
                {"ref": "R2", "value": "5.1kΩ", "footprint": "R0603"},
            ],
            nets=[{"name": "3V3", "members": ["U1:3V3", "R2:1"]}],
        )
        diff = diff_designs(make_design(), new)
        self.assertEqual(diff["components"]["added"], ["R2"])
        self.assertEqual(diff["components"]["removed"], ["R1"])
        self.assertEqual(diff["nets"]["added"], ["3V3"])
        self.assertEqual(diff["nets"]["removed"], ["GND"])

    def test_board_size_change_breaks_locked_constraint(self) -> None:
        diff = diff_designs(make_design(), make_design(board_size_mm=[45, 35]))
        keys = [item["key"] for item in diff["locked_broken"]]
        self.assertIn("board_size_mm", keys)

    def test_locked_component_change_is_reported(self) -> None:
        new = make_design(
            components=[
                {"ref": "U1", "value": "ESP32-S3-MINI-1", "footprint": "WIFIM", "locked": True},
                {"ref": "R1", "value": "10kΩ", "footprint": "R0603"},
            ]
        )
        diff = diff_designs(make_design(), new)
        keys = [item["key"] for item in diff["locked_broken"]]
        self.assertIn("component:U1", keys)


if __name__ == "__main__":
    unittest.main()
