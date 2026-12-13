"""从同一份设计模型生成固件 BSP 配置，保证原理图引脚与固件宏同源。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import BoardDesign


def macro_name(signal: str) -> str:
    text = signal.strip()
    polarity = ""
    if text.endswith("+"):
        polarity, text = "_P", text[:-1]
    elif text.endswith("-"):
        polarity, text = "_N", text[:-1]
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").upper()
    if not cleaned:
        raise ValueError(f"无法生成宏名: {signal!r}")
    return f"BANYUE_PIN_{cleaned}{polarity}"


def render_board_config(design: BoardDesign) -> str:
    macros: dict[str, str] = {}
    for pin in design.pins:
        name = macro_name(pin.signal)
        if name in macros:
            raise ValueError(
                f"信号 {pin.signal!r} 与 {macros[name]!r} 生成了相同的宏 {name}"
            )
        macros[name] = pin.signal

    lines = [
        "/*",
        " * 由板跃开发板Agent 自动生成，请勿手改。",
        f" * 来源设计模型: {design.name} v{design.version}",
        " */",
        "#pragma once",
        "",
        f'#define BANYUE_BOARD_NAME "{design.name}"',
        f'#define BANYUE_BOARD_VERSION "{design.version}"',
        f'#define BANYUE_MCU "{design.mcu}"',
        "",
        "/* 引脚映射：信号 -> GPIO */",
    ]
    for pin in design.pins:
        note = f"  /* {pin.peripheral} */" if pin.peripheral else ""
        lines.append(f"#define {macro_name(pin.signal)} {pin.gpio}{note}")
    lines.append("")
    lines.append(f"#define BANYUE_PIN_COUNT {len(design.pins)}")
    lines.append("")

    constraints = {k: v for k, v in design.locked.items() if k != "known_issues"}
    if constraints:
        lines.append("/* 冻结约束：增量改版不得改变 */")
        for key, value in constraints.items():
            rendered = json.dumps(value, ensure_ascii=False)
            lines.append(f"/* {key} = {rendered} */")
        lines.append("")

    return "\n".join(lines)


def write_bsp(design: BoardDesign, out_dir: str | Path) -> Path:
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    output = target / "board_config.h"
    output.write_text(render_board_config(design), encoding="utf-8")
    return output
