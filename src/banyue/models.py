"""设计模型：一份可被 EDA 生成、审计与 BSP 生成共同消费的板级描述。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

# ESP32-C3 启动 strapping 引脚，关键输出不得占用。
STRAPPING_PINS = {2, 8, 9}


def parse_gpio(value: Any) -> int:
    """接受 4、"4"、"GPIO4" 三种写法，统一成整数。"""
    if isinstance(value, bool):
        raise ValueError("GPIO 不能是布尔值")
    if isinstance(value, int):
        gpio = value
    elif isinstance(value, str):
        text = value.strip().upper()
        if text.startswith("GPIO"):
            text = text[4:]
        if not text.isdigit():
            raise ValueError(f"无法解析 GPIO: {value!r}")
        gpio = int(text)
    else:
        raise ValueError(f"GPIO 类型错误: {type(value).__name__}")
    if gpio < 0:
        raise ValueError(f"GPIO 不能为负数: {gpio}")
    return gpio


@dataclass
class PinAssignment:
    signal: str
    gpio: int
    peripheral: str = ""
    notes: str = ""
    locked: bool = False
    allow_strapping: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PinAssignment":
        return cls(
            signal=str(data["signal"]).strip(),
            gpio=parse_gpio(data["gpio"]),
            peripheral=str(data.get("peripheral", "")),
            notes=str(data.get("notes", "")),
            locked=bool(data.get("locked", False)),
            allow_strapping=bool(data.get("allow_strapping", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal,
            "gpio": self.gpio,
            "peripheral": self.peripheral,
            "notes": self.notes,
            "locked": self.locked,
            "allow_strapping": self.allow_strapping,
        }


@dataclass
class Component:
    ref: str
    value: str
    footprint: str = ""
    manufacturer_part: str = ""
    locked: bool = False
    # 系统库检索：优先用立创 C 号精确命中，其次用关键字。
    lcsc: str = ""
    search: str = ""
    # 原理图摆放建议坐标（0.01in），缺省由流水线按网格排布。
    sch_xy: tuple[float, float] | None = None
    # PCB 摆放约束（mil），缺省由自动布局决定。
    pcb_xy: tuple[float, float] | None = None
    pcb_rotation: float = 0.0
    # 逻辑引脚名 -> 符号引脚名，用于 design.json 与具体库符号解耦。
    pin_map: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Component":
        xy = data.get("sch_xy")
        if xy is not None:
            if not isinstance(xy, (list, tuple)) or len(xy) != 2:
                raise ValueError("sch_xy 必须是 [x, y]")
            xy = (float(xy[0]), float(xy[1]))
        pcb_xy = data.get("pcb_xy")
        if pcb_xy is not None:
            if not isinstance(pcb_xy, (list, tuple)) or len(pcb_xy) != 2:
                raise ValueError("pcb_xy 必须是 [x, y]")
            pcb_xy = (float(pcb_xy[0]), float(pcb_xy[1]))
        return cls(
            ref=str(data["ref"]).strip(),
            value=str(data.get("value", "")),
            footprint=str(data.get("footprint", "")),
            manufacturer_part=str(data.get("manufacturer_part", "")),
            locked=bool(data.get("locked", False)),
            lcsc=str(data.get("lcsc", "")),
            search=str(data.get("search", "")),
            sch_xy=xy,
            pcb_xy=pcb_xy,
            pcb_rotation=float(data.get("pcb_rotation", 0) or 0),
            pin_map={str(k): str(v) for k, v in (data.get("pin_map") or {}).items()},
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ref": self.ref,
            "value": self.value,
            "footprint": self.footprint,
            "manufacturer_part": self.manufacturer_part,
            "locked": self.locked,
        }
        if self.lcsc:
            payload["lcsc"] = self.lcsc
        if self.search:
            payload["search"] = self.search
        if self.sch_xy:
            payload["sch_xy"] = list(self.sch_xy)
        if self.pcb_xy:
            payload["pcb_xy"] = list(self.pcb_xy)
            payload["pcb_rotation"] = self.pcb_rotation
        if self.pin_map:
            payload["pin_map"] = dict(self.pin_map)
        return payload


@dataclass
class Net:
    name: str
    members: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Net":
        return cls(
            name=str(data["name"]).strip(),
            members=[str(item) for item in data.get("members", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "members": list(self.members)}


@dataclass
class BoardDesign:
    name: str
    version: str = "0.1"
    mcu: str = ""
    board_size_mm: tuple[float, float] | None = None
    pins: list[PinAssignment] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)
    # 冻结项：改版前后必须逐项比对，键值由设计者定义。
    locked: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BoardDesign":
        size = data.get("board_size_mm")
        if size is not None:
            if not isinstance(size, (list, tuple)) or len(size) != 2:
                raise ValueError("board_size_mm 必须是 [宽, 高]")
            size = (float(size[0]), float(size[1]))
        return cls(
            name=str(data["name"]).strip(),
            version=str(data.get("version", "0.1")),
            mcu=str(data.get("mcu", "")),
            board_size_mm=size,
            pins=[PinAssignment.from_dict(item) for item in data.get("pins", [])],
            components=[Component.from_dict(item) for item in data.get("components", [])],
            nets=[Net.from_dict(item) for item in data.get("nets", [])],
            locked=dict(data.get("locked", {})),
        )

    @classmethod
    def load(cls, path: str | Path) -> "BoardDesign":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "mcu": self.mcu,
            "board_size_mm": list(self.board_size_mm) if self.board_size_mm else None,
            "pins": [pin.to_dict() for pin in self.pins],
            "components": [item.to_dict() for item in self.components],
            "nets": [net.to_dict() for net in self.nets],
            "locked": self.locked,
        }

    def pin(self, signal: str) -> PinAssignment | None:
        target = signal.strip().upper()
        for item in self.pins:
            if item.signal.strip().upper() == target:
                return item
        return None

    def validate(self) -> list["Issue"]:
        issues: list[Issue] = []
        if not self.name:
            issues.append(Issue("error", "BOARD_EMPTY_NAME", "板卡名称不能为空"))
        if self.board_size_mm and any(value <= 0 for value in self.board_size_mm):
            issues.append(Issue("error", "BOARD_INVALID_SIZE", "板框宽高必须大于 0"))
        locked_size = self.locked.get("board_size_mm")
        if self.board_size_mm and locked_size is not None:
            if list(self.board_size_mm) != [float(value) for value in locked_size]:
                issues.append(
                    Issue("error", "LOCKED_SIZE_MISMATCH", "board_size_mm 与 locked 中的冻结值不一致")
                )
        seen_gpio: dict[int, str] = {}
        seen_signal: set[str] = set()

        for item in self.pins:
            signal_key = item.signal.strip().upper()
            if not signal_key:
                issues.append(Issue("error", "PIN_EMPTY_SIGNAL", "存在空的信号名"))
                continue
            if signal_key in seen_signal:
                issues.append(
                    Issue("error", "PIN_DUPLICATE_SIGNAL", f"信号重复定义: {item.signal}")
                )
            seen_signal.add(signal_key)

            if item.gpio in seen_gpio:
                issues.append(
                    Issue(
                        "error",
                        "PIN_DUPLICATE_GPIO",
                        f"GPIO{item.gpio} 同时分配给 {seen_gpio[item.gpio]} 与 {item.signal}",
                    )
                )
            else:
                seen_gpio[item.gpio] = item.signal

            if item.gpio in STRAPPING_PINS and not item.allow_strapping:
                issues.append(
                    Issue(
                        "warning",
                        "PIN_STRAPPING",
                        f"GPIO{item.gpio}（{item.signal}）是启动 strapping 引脚，"
                        "关键输出应避开或显式标记 allow_strapping",
                    )
                )

        refs: set[str] = set()
        for comp in self.components:
            if not comp.ref:
                issues.append(Issue("error", "COMP_EMPTY_REF", "存在空的器件位号"))
                continue
            if comp.ref in refs:
                issues.append(Issue("error", "COMP_DUPLICATE_REF", f"位号重复: {comp.ref}"))
            refs.add(comp.ref)

        seen_nets: set[str] = set()
        member_nets: dict[str, str] = {}
        for net in self.nets:
            if not net.name:
                issues.append(Issue("error", "NET_EMPTY_NAME", "存在空网络名"))
            elif net.name in seen_nets:
                issues.append(Issue("error", "NET_DUPLICATE_NAME", f"网络重复定义: {net.name}"))
            seen_nets.add(net.name)
            if len(net.members) < 2:
                issues.append(
                    Issue(
                        "warning",
                        "NET_SINGLE_MEMBER",
                        f"网络 {net.name} 少于两个连接点",
                    )
                )
            for member in net.members:
                if ":" not in member:
                    issues.append(
                        Issue("error", "NET_INVALID_MEMBER", f"{net.name} 的连接点应为 REF:PIN: {member}")
                    )
                    continue
                ref, pin = member.split(":", 1)
                if not ref or not pin:
                    issues.append(
                        Issue("error", "NET_INVALID_MEMBER", f"{net.name} 存在空器件或引脚: {member}")
                    )
                    continue
                if ref not in refs:
                    issues.append(
                        Issue("error", "NET_UNKNOWN_REF", f"网络 {net.name} 引用了不存在的器件: {ref}")
                    )
                previous = member_nets.get(member)
                if previous == net.name:
                    issues.append(
                        Issue("error", "NET_DUPLICATE_MEMBER", f"网络 {net.name} 重复连接点: {member}")
                    )
                elif previous is not None:
                    issues.append(
                        Issue(
                            "error",
                            "NET_PIN_CONFLICT",
                            f"连接点 {member} 同时属于 {previous} 与 {net.name}",
                        )
                    )
                else:
                    member_nets[member] = net.name

        return issues


IssueLevel = Literal["error", "warning"]


@dataclass(frozen=True)
class Issue:
    level: IssueLevel
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message}
