"""从 design.json 到可编辑工程与制造文件的一条命令流水线。

阶段：建工程 -> 原理图（器件/网络/ERC）-> PCB（转图/板框/布局/布线）
      -> 复验（ERC/DRC/飞线）-> 导出（Gerber/BOM/坐标/网表 + BSP/文档）。
每个阶段都调用嘉立创EDA官方 CLI 的无界面会话执行，产物是工程文件本身。
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .bsp import write_bsp
from .lceda import Envelope, LcedaCli, LcedaError
from .models import BoardDesign
from .report import generate_reports

JS_DIR = Path(__file__).with_name("js")

# 这些网络走宽线，其余走信号线。
POWER_NETS = ["GND", "3V3", "VBAT", "USB_5V", "BAT_MINUS"]

STAGE_TIMEOUTS = {
    "project": 180_000,
    "sch": 600_000,
    "pcb": 900_000,
    "verify": 300_000,
    "export": 300_000,
}


class FlowError(RuntimeError):
    """流水线无法继续时抛出，带阶段与明细。"""

    def __init__(self, message: str, *, stage: str = "", detail: Any = None) -> None:
        super().__init__(message)
        self.stage = stage
        self.detail = detail


@dataclass
class StageReport:
    name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": self.ok, "stage": self.name}
        if self.error:
            payload["error"] = self.error
        payload["data"] = self.data
        return payload


def _render(template: str, config: dict[str, Any]) -> str:
    source = (JS_DIR / template).read_text(encoding="utf-8")
    inner = json.dumps(config, ensure_ascii=False)
    return source.replace("__CONFIG__", json.dumps(inner, ensure_ascii=False))


class FlowRunner:
    def __init__(
        self,
        design: BoardDesign,
        out_dir: str | Path,
        *,
        project_path: str | Path | None = None,
        mode: str = "new",
        session: str | None = None,
        exe: str | None = None,
        layout: bool = True,
        route: bool = True,
        project_name: str | None = None,
    ) -> None:
        self.design = design
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.project_path = Path(project_path) if project_path else None
        self.mode = mode  # new | reuse | project
        self.session = session
        self.exe = exe
        self.layout = layout
        self.route = route
        self.project_name = project_name or design.name
        self.cli = LcedaCli(exe=exe, timeout=3600)
        self.stages: dict[str, StageReport] = {}

    # --- 基础设施 -----------------------------------------------------
    def _ensure_session(self) -> str:
        if self.session:
            return self.session
        sessions = self.cli.list_sessions().value or []
        headless = [
            item
            for item in sessions
            if item.get("headless") and item.get("status") == "alive"
        ]
        if headless:
            self.session = headless[0]["sessionId"]
            return self.session
        if self.project_path and self.project_path.exists():
            opened = self.cli.open_project(self.project_path, headless=True).value
            self.session = opened["sessionId"]
            return self.session
        raise FlowError(
            "没有可用的 lceda-pro 会话。请先 `banyue open <工程.eprj3> --headless`，"
            "或用 --project 指定一个工程作为会话锚点。",
            stage="session",
        )

    def _run_js(self, template: str, config: dict[str, Any], stage: str) -> dict[str, Any]:
        session = self._ensure_session()
        tmp = Path(tempfile.mkdtemp(prefix="banyue_flow_"))
        script = tmp / f"{stage}.js"
        script.write_text(_render(template, config), encoding="utf-8")
        try:
            envelope: Envelope = self.cli.invoke(
                session,
                code_file=str(script),
                timeout_ms=STAGE_TIMEOUTS.get(stage, 300_000),
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        value = envelope.value
        if not isinstance(value, dict):
            raise FlowError(f"{stage} 阶段返回结构异常", stage=stage, detail=value)
        return value

    # --- 阶段 ---------------------------------------------------------
    def stage_project(self) -> dict[str, Any]:
        if self.mode == "project" and self.project_path:
            if not self.project_path.exists():
                raise FlowError(f"工程不存在: {self.project_path}", stage="project")
            target = str(self.project_path).lower()
            sessions = self.cli.list_sessions().value or []
            match = next(
                (
                    item
                    for item in sessions
                    if str(item.get("path", "")).lower() == target
                    and item.get("headless")
                    and item.get("status") == "alive"
                ),
                None,
            )
            if match:
                self.session = match["sessionId"]
            else:
                self.session = self.cli.open_project(
                    self.project_path, headless=True
                ).value["sessionId"]
            config = {"useCurrent": True}
        else:
            config = {
                "friendlyName": self.project_name,
                "projectName": self.project_name.replace(" ", "-"),
                "description": f"板跃 BoardYue 自动生成：{self.project_name} v{self.design.version}",
                "reuse": self.mode == "reuse",
            }
        data = self._run_js("project.js", config, "project")
        self.stages["project"] = StageReport("project", True, data)
        return data

    def stage_sch(self, docs: dict[str, Any]) -> dict[str, Any]:
        components = []
        for index, comp in enumerate(self.design.components):
            payload: dict[str, Any] = {
                "ref": comp.ref,
                "value": comp.value,
                "search": comp.search,
                "lcsc": comp.lcsc,
                "pin_map": comp.pin_map,
                "rotation": 0,
            }
            if comp.sch_xy:
                payload["x"], payload["y"] = comp.sch_xy
            else:
                payload["x"] = 150 + (index % 4) * 300
                payload["y"] = 120 + (index // 4) * 230
            components.append(payload)

        config = {
            "pageUuid": docs["pageUuid"],
            "projectUuid": docs["projectUuid"],
            "schematicName": docs["schematicName"],
            "pageName": docs["pageName"],
            "clear": True,
            "autoNoConnect": True,
            "stubLength": 40,
            "components": components,
            "nets": [{"name": net.name, "members": net.members} for net in self.design.nets],
        }
        data = self._run_js("sch.js", config, "sch")
        ok = (
            not data.get("failures")
            and not data.get("unresolved")
            and data.get("erc", {}).get("errors", 0) == 0
        )
        self.stages["sch"] = StageReport("sch", ok, data)
        return data

    def stage_pcb(
        self,
        docs: dict[str, Any],
        *,
        layout: bool | None = None,
        route_cfg: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        width, height = self.design.board_size_mm or (45.0, 35.0)
        placements = [
            {
                "ref": comp.ref,
                "x": comp.pcb_xy[0],
                "y": comp.pcb_xy[1],
                "rotation": comp.pcb_rotation,
            }
            for comp in self.design.components
            if comp.pcb_xy
        ]
        config = {
            "pcbUuid": docs["pcbUuid"],
            "schUuid": docs["schematicUuid"],
            "outline": {"w": width, "h": height, "x0": 200, "y0": -50},
            "layout": (self.layout if layout is None else layout) and not placements,
            "route": self.route,
            "powerNets": POWER_NETS,
            "nets": [net.name for net in self.design.nets],
            "placements": placements,
            "routeConfig": route_cfg or {},
        }
        data = self._run_js("pcb.js", config, "pcb")
        ok = not any(key.endswith("Error") for key in data)
        for job in ("layout", "route"):
            if isinstance(data.get(job), dict) and data[job].get("error"):
                ok = False
        self.stages["pcb"] = StageReport("pcb", ok, data)
        return data

    def stage_verify(self, docs: dict[str, Any]) -> dict[str, Any]:
        config = {"pageUuid": docs["pageUuid"], "pcbUuid": docs["pcbUuid"]}
        data = self._run_js("verify.js", config, "verify")
        erc_errors = int(data.get("erc", {}).get("errors", 0) or 0)
        drc_total = int(data.get("drc", {}).get("total", 0) or 0)
        ratlines = int(data.get("ratlines", {}).get("count", 0) or 0)
        allow = set((self.design.locked or {}).get("drc_allowlist", []) or [])
        items = data.get("drc", {}).get("items", []) or []
        blocking_drc = [item for item in items if item.get("objType") not in allow]
        if not items and drc_total:
            blocking_drc = [{"objType": "UNKNOWN", "count": drc_total}]
        stage_errors = [key for key in ("ercError", "pcbError") if data.get(key)]
        ok = (
            erc_errors == 0
            and ratlines == 0
            and not blocking_drc
            and not stage_errors
        )
        data["policy"] = {
            "erc_errors": erc_errors,
            "drc_total": drc_total,
            "drc_allowlist": sorted(allow),
            "drc_blocking": blocking_drc,
            "ratlines": ratlines,
            "stage_errors": stage_errors,
        }
        self.stages["verify"] = StageReport("verify", ok, data)
        return data

    def stage_export(self, docs: dict[str, Any]) -> dict[str, Any]:
        fab_dir = self.out / "fab"
        fab_dir.mkdir(parents=True, exist_ok=True)
        config = {"pcbUuid": docs["pcbUuid"], "dir": str(fab_dir.resolve())}
        data = self._run_js("export.js", config, "export")
        files = [item for item in data.get("saved", []) if item.get("ok")]
        missing = [item for item in data.get("saved", []) if not item.get("ok")]
        ok = len(files) >= 5 and not missing
        data["files"] = [item.get("path") for item in files]
        self.stages["export"] = StageReport("export", ok, data)
        return data

    def stage_docs(self) -> None:
        try:
            write_bsp(self.design, str(self.out / "firmware"))
            generate_reports(self.design, str(self.out / "docs"))
        except Exception as exc:  # 文档失败不应掩盖硬件链结果
            self.stages["docs"] = StageReport("docs", False, {}, str(exc))
        else:
            self.stages["docs"] = StageReport(
                "docs", True, {"bsp": "firmware/board_config.h", "reports": "docs/"}
            )

    # --- 编排 ---------------------------------------------------------
    def build(self, *, stages: Iterable[str] = ("project", "sch", "pcb", "verify", "export")) -> dict[str, Any]:
        selected = list(stages)
        docs = self.stage_project()
        if "sch" in selected:
            self.stage_sch(docs)
        if "pcb" in selected:
            self.stage_pcb(docs)
        if "verify" in selected:
            self.stage_verify(docs)
            # 只在还有飞线时重布；DRC 提示交给 design.locked.drc_allowlist 判定。
            attempts = 0
            while (
                self.route
                and int(self.stages["verify"].data.get("ratlines", {}).get("count", 0) or 0) > 0
                and attempts < 2
            ):
                attempts += 1
                self.stage_pcb(
                    docs,
                    layout=False,
                    route_cfg={
                        "clearance": 8,
                        "padClearance": 8,
                        "edge": 15,
                        "signalWidth": 8,
                        "powerWidth": 16,
                    },
                )
                self.stage_verify(docs)
            self.stages["verify"].data["route_retries"] = attempts
        if "export" in selected:
            self.stage_export(docs)
            self.stage_docs()
        return self.report(docs)

    def report(self, docs: dict[str, Any]) -> dict[str, Any]:
        stage_dict = {name: item.to_dict() for name, item in self.stages.items()}
        failed = [name for name, item in self.stages.items() if not item.ok]
        report = {
            "ok": not failed,
            "board": self.design.name,
            "version": self.design.version,
            "mode": self.mode,
            "project": docs,
            "stages": stage_dict,
            "failed_stages": failed,
        }
        path = self.out / "flow_report.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        report["report_path"] = str(path)
        return report


def diff_designs(old: BoardDesign, new: BoardDesign) -> dict[str, Any]:
    """按位号与网络名比对新旧设计，并校验冻结约束是否被破坏。"""
    old_refs = {item.ref: item for item in old.components}
    new_refs = {item.ref: item for item in new.components}
    added = sorted(set(new_refs) - set(old_refs))
    removed = sorted(set(old_refs) - set(new_refs))
    changed = []
    for ref in sorted(set(old_refs) & set(new_refs)):
        before, after = old_refs[ref], new_refs[ref]
        if (before.value, before.footprint, before.lcsc) != (after.value, after.footprint, after.lcsc):
            changed.append(
                {
                    "ref": ref,
                    "before": {"value": before.value, "footprint": before.footprint, "lcsc": before.lcsc},
                    "after": {"value": after.value, "footprint": after.footprint, "lcsc": after.lcsc},
                }
            )

    old_nets = {item.name: item.members for item in old.nets}
    new_nets = {item.name: item.members for item in new.nets}
    nets_added = sorted(set(new_nets) - set(old_nets))
    nets_removed = sorted(set(old_nets) - set(new_nets))
    nets_changed = sorted(
        name for name in set(old_nets) & set(new_nets) if old_nets[name] != new_nets[name]
    )

    locked_broken = []
    for key, value in (old.locked or {}).items():
        if key == "known_issues":
            continue
        if (new.locked or {}).get(key) != value:
            locked_broken.append({"key": key, "before": value, "after": (new.locked or {}).get(key)})
    for ref, comp in old_refs.items():
        if not comp.locked:
            continue
        after = new_refs.get(ref)
        if after is None:
            locked_broken.append({"key": f"component:{ref}", "before": comp.value, "after": None})
        elif (comp.value, comp.footprint) != (after.value, after.footprint):
            locked_broken.append(
                {"key": f"component:{ref}", "before": comp.value, "after": after.value}
            )

    board_changed = old.board_size_mm != new.board_size_mm
    if board_changed:
        locked_broken.append(
            {
                "key": "board_size_mm",
                "before": old.board_size_mm,
                "after": new.board_size_mm,
            }
        )

    return {
        "components": {"added": added, "removed": removed, "changed": changed},
        "nets": {"added": nets_added, "removed": nets_removed, "changed": nets_changed},
        "locked_broken": locked_broken,
        "board_size_changed": board_changed,
    }
