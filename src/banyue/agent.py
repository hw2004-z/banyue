"""板跃 Agent：把自然语言构想或变更请求接到可校验、可执行的硬件流水线。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .flow import FlowError, FlowRunner, diff_designs
from .lceda import LcedaError
from .models import BoardDesign


class AgentError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "AGENT_ERROR",
        stage: str = "agent",
        detail: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.detail = detail


@dataclass(frozen=True)
class ModelResponse:
    text: str
    model: str
    response_id: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


class OpenAICompatibleModel:
    """用标准库调用 OpenAI 兼容的 /chat/completions，不绑定模型厂商。"""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 180.0,
    ) -> None:
        if not base_url or not model:
            raise AgentError("模型需要 base_url 与 model", code="MODEL_NOT_CONFIGURED", stage="model")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "OpenAICompatibleModel | None":
        base_url = os.environ.get("BANYUE_LLM_BASE_URL", "").strip()
        model = os.environ.get("BANYUE_LLM_MODEL", "").strip()
        if not base_url or not model:
            return None
        return cls(
            base_url=base_url,
            model=model,
            api_key=os.environ.get("BANYUE_LLM_API_KEY", ""),
        )

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return self.base_url + "/chat/completions"

    def complete(self, system: str, prompt: str) -> ModelResponse:
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(
                {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0,
                    "stream": False,
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise AgentError(
                f"模型服务返回 HTTP {exc.code}: {detail}",
                code="MODEL_HTTP_ERROR",
                stage="model",
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise AgentError(
                f"模型调用失败: {exc}", code="MODEL_REQUEST_FAILED", stage="model"
            ) from exc

        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AgentError(
                "模型响应缺少 choices[0].message.content",
                code="MODEL_BAD_RESPONSE",
                stage="model",
            ) from exc
        if isinstance(content, list):
            content = "".join(
                str(item.get("text", "")) for item in content if isinstance(item, dict)
            )
        if not isinstance(content, str) or not content.strip():
            raise AgentError("模型返回了空内容", code="MODEL_EMPTY_RESPONSE", stage="model")
        return ModelResponse(
            text=content,
            model=str(payload.get("model") or self.model),
            response_id=str(payload.get("id") or ""),
            usage=payload.get("usage") if isinstance(payload.get("usage"), dict) else {},
        )


DESIGN_SYSTEM_PROMPT = """你是板跃 BoardYue 硬件设计 Agent。你的任务是把需求转成可被程序执行的 BoardDesign JSON。
只输出一个 JSON 对象，不要 Markdown，不要解释。顶层字段必须为：
name(string), version(string), mcu(string), board_size_mm([宽,高] 毫米),
pins([{signal,gpio,peripheral,notes,locked,allow_strapping}]),
components([{ref,value,footprint,manufacturer_part,locked,lcsc,search,sch_xy,pin_map,pcb_xy,pcb_rotation}]),
nets([{name,members:["REF:PIN"]}]), locked(object)。

规则：
1. 不编造器件参数、立创 C 号或价格；不确定的 lcsc/manufacturer_part 留空，search 填可核实的器件型号。
2. 每个网络连接点必须引用 components 中真实存在的 ref；同一 REF:PIN 不得属于多个网络。
3. locked 记录板框、接口位置、禁布区等不可随意变更的约束；locked.board_size_mm 必须与顶层一致。
4. ESP32-C3 的 GPIO2/8/9 是 strapping 引脚；关键输出不要占用，确需使用时设 allow_strapping=true。
5. sch_xy 使用 0.01 英寸坐标，pin_map 是逻辑引脚到库符号引脚的映射；未知可省略。
6. pcb_xy 使用 mil，只有输入明确给出布局约束时才填写。
7. pins 只放需要分配 GPIO 的片上信号，gpio 必须是 0-21 的整数或 "GPIOx" 字符串；3V3、5V、VBUS、GND、VBAT 等电源与地严禁写入 pins，只能出现在 nets 的连接点里。
8. 立创库常见引脚名必须按库原名填写，不要自造：TYPE-C-31-M-12 的 GND=A1B12/B1A12、VBUS=A4B9/B4A9、CC1=A5、CC2=B5、D+=DP1(A6)/DP2(B6)、D-=DN1(A7)/DN2(B7)、外壳=EH；AMS1117 的引脚为 VIN/VSS/VOUT/CE/NC；其余三脚稳压器统一用 VIN/VOUT/GND，不要臆造 CE/VSS；电阻、电容、LED 用 1/2。
9. 器件优先选立创基础库与通用封装（R0603、C0603、C0805、LED0603、SOT-23），search 给通用型号或封装；不要用冷门厂商料号当搜索词，否则库匹配会失败。
10. 设计必须自洽且可编辑；不能凭空保证 ERC/DRC 或制造合规，后续由 EDA 复验。"""


def extract_design_json(text: str) -> dict[str, Any]:
    """允许模型带代码围栏或短说明，但只接受完整设计对象。"""
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            payload, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if (
            isinstance(payload, dict)
            and isinstance(payload.get("components"), list)
            and isinstance(payload.get("nets"), list)
            and payload.get("name")
        ):
            return payload
    raise AgentError(
        "模型输出中没有完整的 BoardDesign JSON",
        code="MODEL_BAD_DESIGN",
        stage="model",
    )


def _error_payload(exc: Exception) -> dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "code": getattr(exc, "code", None),
        "stage": getattr(exc, "stage", "orchestration"),
        "message": str(exc),
        "detail": getattr(exc, "detail", None),
    }


class BoardAgent:
    """编排模型、设计校验、冻结约束与 EDA 执行；所有结论写入 agent_report.json。"""

    def __init__(self, model: Any = None, *, flow_factory: Any = FlowRunner) -> None:
        self.model = model
        self.flow_factory = flow_factory

    def _generate(self, system: str, prompt: str, out: Path) -> tuple[BoardDesign, dict[str, Any]]:
        if self.model is None:
            raise AgentError(
                "未配置模型。请设置 BANYUE_LLM_BASE_URL、BANYUE_LLM_MODEL、BANYUE_LLM_API_KEY，"
                "或传入 --design 使用已有设计。",
                code="MODEL_NOT_CONFIGURED",
                stage="model",
            )
        response = self.model.complete(system, prompt)
        (out / "model_response.txt").write_text(response.text, encoding="utf-8")
        design = BoardDesign.from_dict(extract_design_json(response.text))
        info = {
            "provider": type(self.model).__name__,
            "model": response.model,
            "response_id": response.response_id,
            "usage": response.usage,
        }
        return design, info

    @staticmethod
    def _validate(design: BoardDesign) -> list[dict[str, str]]:
        issues = [item.to_dict() for item in design.validate()]
        if not design.components:
            issues.append({"level": "error", "code": "AGENT_NO_COMPONENTS", "message": "设计没有器件"})
        if not design.nets:
            issues.append({"level": "error", "code": "AGENT_NO_NETS", "message": "设计没有网络"})
        if any(item["level"] == "error" for item in issues):
            raise AgentError(
                "设计校验失败，未进入 EDA",
                code="DESIGN_INVALID",
                stage="validate",
                detail=issues,
            )
        return issues

    @staticmethod
    def _save_design(design: BoardDesign, out: Path) -> Path:
        path = out / "design.json"
        path.write_text(json.dumps(design.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @staticmethod
    def _finish(report: dict[str, Any], out: Path) -> dict[str, Any]:
        path = out / "agent_report.json"
        report["report_path"] = str(path)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    def _execute_flow(
        self,
        design: BoardDesign,
        out: Path,
        flow_options: dict[str, Any],
    ) -> dict[str, Any]:
        runner = self.flow_factory(design, out, **flow_options)
        return runner.build()

    def run(
        self,
        brief: str,
        out_dir: str | Path,
        *,
        design_path: str | Path | None = None,
        template_path: str | Path | None = None,
        execute: bool = False,
        flow_options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        report: dict[str, Any] = {
            "ok": False,
            "kind": "build",
            "status": "running",
            "brief": brief,
            "execute": execute,
        }
        if brief:
            (out / "brief.txt").write_text(brief, encoding="utf-8")
        try:
            if design_path:
                design = BoardDesign.load(design_path)
                model_info = {"mode": "provided", "path": str(design_path)}
            else:
                if not brief.strip():
                    raise AgentError("请提供产品构想，或使用 --design", code="BRIEF_REQUIRED")
                prompt = f"产品构想：\n{brief.strip()}"
                if template_path:
                    template = Path(template_path).read_text(encoding="utf-8")
                    prompt += f"\n\n同架构参考设计（仅在需求一致时复用，不得照抄无关部分）：\n{template}"
                design, model_info = self._generate(DESIGN_SYSTEM_PROMPT, prompt, out)
            report["model"] = model_info
            report["validation"] = self._validate(design)
            report["design_path"] = str(self._save_design(design, out))
            report["board"] = design.name
            report["version"] = design.version
            if execute:
                flow = self._execute_flow(design, out, flow_options or {})
                report["flow"] = flow
                report["ok"] = bool(flow.get("ok"))
                report["status"] = "completed" if report["ok"] else "failed"
            else:
                report["ok"] = True
                report["status"] = "planned"
        except (AgentError, FlowError, LcedaError, OSError, ValueError, KeyError) as exc:
            report["status"] = "failed"
            report["error"] = _error_payload(exc)
        return self._finish(report, out)

    def revise(
        self,
        base_path: str | Path,
        instruction: str,
        out_dir: str | Path,
        *,
        execute: bool = False,
        flow_options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        report: dict[str, Any] = {
            "ok": False,
            "kind": "revise",
            "status": "running",
            "instruction": instruction,
            "base_design": str(base_path),
            "execute": execute,
        }
        (out / "change.txt").write_text(instruction, encoding="utf-8")
        try:
            base = BoardDesign.load(base_path)
            if not instruction.strip():
                raise AgentError("变更说明不能为空", code="INSTRUCTION_REQUIRED")
            prompt = (
                f"现有完整设计：\n{json.dumps(base.to_dict(), ensure_ascii=False)}\n\n"
                f"变更需求：\n{instruction.strip()}\n\n"
                "输出变更后的完整 BoardDesign JSON。除变更需求明确要求外，保留所有 locked 项、"
                "locked=true 的器件、板框和未涉及的连接；版本号按语义适度递增。"
            )
            design, model_info = self._generate(DESIGN_SYSTEM_PROMPT, prompt, out)
            report["model"] = model_info
            report["validation"] = self._validate(design)
            report["design_path"] = str(self._save_design(design, out))
            report["board"] = design.name
            report["version"] = design.version
            diff = diff_designs(base, design)
            diff_path = out / "design_diff.json"
            diff_path.write_text(json.dumps(diff, ensure_ascii=False, indent=2), encoding="utf-8")
            report["diff"] = diff
            report["diff_path"] = str(diff_path)
            if diff["locked_broken"]:
                raise AgentError(
                    "变更破坏了冻结约束，未进入 EDA",
                    code="LOCKED_CONSTRAINT_BROKEN",
                    stage="constraints",
                    detail=diff["locked_broken"],
                )
            if execute:
                flow = self._execute_flow(design, out, flow_options or {})
                report["flow"] = flow
                report["ok"] = bool(flow.get("ok"))
                report["status"] = "completed" if report["ok"] else "failed"
            else:
                report["ok"] = True
                report["status"] = "planned"
        except (AgentError, FlowError, LcedaError, OSError, ValueError, KeyError) as exc:
            report["status"] = "failed"
            report["error"] = _error_payload(exc)
        return self._finish(report, out)
