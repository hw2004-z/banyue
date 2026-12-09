#!/usr/bin/env python
"""四个离线案例的自动执行与断言：python scripts/run_cases.py"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples" / "vest_mb.design.json"
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src")}


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "banyue.cli", *args],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def case_validate() -> None:
    proc = run("design", "validate", str(DESIGN))
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True, payload
    assert payload["counts"]["error"] == 0, payload
    assert payload["counts"]["warning"] == 0, payload


def case_bsp(out: Path) -> None:
    proc = run("bsp", "gen", str(DESIGN), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    header = (out / "board_config.h").read_text(encoding="utf-8")
    for expect in ("BANYUE_PIN_I2C_SDA 4", "BANYUE_PIN_PAIR_KEY 3", "BANYUE_PIN_COUNT 7"):
        assert expect in header, expect
    assert "known_issues" not in header


def case_report(out: Path) -> None:
    proc = run("report", str(DESIGN), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    files = sorted(out.iterdir())
    assert len(files) == 4, [f.name for f in files]
    for path in files:
        with zipfile.ZipFile(path) as package:
            assert "[Content_Types].xml" in package.namelist(), path.name


def case_agent(out: Path) -> None:
    proc = run("agent", "run", "--design", str(DESIGN), "--out", str(out))
    assert proc.returncode == 0, proc.stderr or proc.stdout
    report = json.loads((out / "agent_report.json").read_text(encoding="utf-8"))
    assert report["ok"] is True, report
    assert report["status"] == "planned", report
    assert report["board"] == "VEST-MB", report
    assert report["model"]["mode"] == "provided", report
    assert (out / "design.json").is_file()


def main() -> int:
    cases = [
        ("case1 设计模型校验", lambda tmp: case_validate()),
        ("case2 固件 BSP 生成", lambda tmp: case_bsp(tmp / "case2")),
        ("case3 办公文档生成", lambda tmp: case_report(tmp / "case3")),
        ("case4 Agent 离线编排", lambda tmp: case_agent(tmp / "case4")),
    ]
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        for name, fn in cases:
            try:
                fn(tmp_path)
                print(f"PASS  {name}")
            except AssertionError as exc:
                failed += 1
                print(f"FAIL  {name}: {exc}")
    total = len(cases)
    print(f"{total - failed}/{total} passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
