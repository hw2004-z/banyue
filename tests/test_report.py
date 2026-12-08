"""办公文档生成测试：docx / xlsx / pptx 结构可被解析。"""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from banyue.models import BoardDesign
from banyue.report import generate_reports

DESIGN = {
    "name": "TEST-BOARD",
    "version": "0.2",
    "mcu": "ESP32-C3-MINI-1",
    "board_size_mm": [40, 30],
    "pins": [{"signal": "I2C_SDA", "gpio": 4, "peripheral": "I2C", "locked": True}],
    "components": [
        {"ref": "U1", "value": "ESP32-C3-MINI-1", "footprint": "MODULE", "locked": True},
        {"ref": "R1", "value": "10kΩ", "footprint": "R0603", "manufacturer_part": "C5545157"},
        {"ref": "R2", "value": "10kΩ", "footprint": "R0603", "manufacturer_part": "C5545157"},
    ],
    "nets": [
        {"name": "3V3", "members": ["U1:3V3", "R1:1"]},
        {"name": "EN", "members": ["U1:EN", "R2:2"]},
    ],
    "locked": {"board_size_mm": [40, 30], "known_issues": ["已知项示例"]},
}


class ReportTest(unittest.TestCase):
    def test_generate_reports(self) -> None:
        design = BoardDesign.from_dict(DESIGN)
        with tempfile.TemporaryDirectory() as tmp:
            outputs = generate_reports(design, tmp)
            self.assertEqual(len(outputs), 4)
            names = {path.suffix for path in outputs}
            self.assertEqual(names, {".docx", ".xlsx", ".pptx"})
            for path in outputs:
                self.assertTrue(path.exists(), path)
                self.assertGreater(path.stat().st_size, 1000, path)
                with zipfile.ZipFile(path) as package:
                    self.assertIn("[Content_Types].xml", package.namelist())

    def test_bom_keeps_duplicate_parts(self) -> None:
        design = BoardDesign.from_dict(DESIGN)
        with tempfile.TemporaryDirectory() as tmp:
            path = generate_reports(design, tmp)[1]
            from openpyxl import load_workbook

            sheet = load_workbook(path)["BOM"]
            refs = [row[1] for row in sheet.iter_rows(min_row=2, values_only=True)]
            self.assertEqual(refs, ["U1", "R1", "R2"])


if __name__ == "__main__":
    unittest.main()
