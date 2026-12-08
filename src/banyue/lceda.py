"""lceda-pro 命令行客户端封装。

只用官方 CLI（同一可执行文件同时提供 GUI 与 CLI），不依赖任何网关或 WebSocket。
每条命令都返回统一 JSON 信封：{ok, value, error, logs, durationMs}。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_EXE = r"D:\立创EDA\立创EDA安装目录\lceda-pro\lceda-pro.exe"

CFA_HINT = (
    "lceda-pro 没有返回 JSON。最常见原因是 Windows 受控文件夹访问拦截了 "
    "lceda-pro 写入 Documents\\LCEDA-Pro（Defender 事件 1123）。"
    "请把 lceda-pro.exe 加入「允许应用通过受控文件夹访问」后重试。"
)


class LcedaError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        exit_code: int | None = None,
        stdout: str = "",
        stderr: str = "",
        envelope: "Envelope | None" = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.envelope = envelope


@dataclass
class Envelope:
    ok: bool
    value: Any = None
    error: dict[str, Any] | None = None
    logs: list[Any] = field(default_factory=list)
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "value": self.value,
            "error": self.error,
            "logs": self.logs,
            "durationMs": self.duration_ms,
        }

    @classmethod
    def from_payload(cls, payload: Any) -> "Envelope":
        if not isinstance(payload, dict) or "ok" not in payload:
            raise ValueError("返回 JSON 不是 CLI 信封")
        return cls(
            ok=bool(payload.get("ok")),
            value=payload.get("value"),
            error=payload.get("error"),
            logs=list(payload.get("logs", [])),
            duration_ms=int(payload.get("durationMs", 0) or 0),
        )


def extract_json(text: str) -> Any | None:
    """从可能混有日志的 stdout 中取出最后一个 JSON 对象。"""
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None


def resolve_exe(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("BANYUE_LCEDA_EXE")
    if env:
        return env
    found = shutil.which("lceda-pro")
    if found:
        return found
    if Path(DEFAULT_EXE).is_file():
        return DEFAULT_EXE
    raise LcedaError(
        "找不到 lceda-pro。请安装嘉立创EDA专业版，或设置 BANYUE_LCEDA_EXE 指向可执行文件。"
    )


class LcedaCli:
    def __init__(self, exe: str | None = None, timeout: float = 180.0) -> None:
        self.exe = resolve_exe(exe)
        self.timeout = timeout

    def _run(self, args: list[str], *, timeout: float | None = None) -> Envelope:
        cmd = [self.exe, *args]
        kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout or self.timeout,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            proc = subprocess.run(cmd, **kwargs)
        except subprocess.TimeoutExpired as exc:
            raise LcedaError(
                f"lceda-pro 命令超时（{args[0]}，{exc.timeout:.0f}s）", code="TIMEOUT"
            ) from exc
        except OSError as exc:
            raise LcedaError(f"无法启动 lceda-pro: {exc}", code="SPAWN_FAILED") from exc

        payload = extract_json(proc.stdout)
        if payload is None:
            detail = (proc.stderr or proc.stdout or "").strip()
            message = CFA_HINT if not detail else f"{CFA_HINT}\n原始输出: {detail}"
            raise LcedaError(
                message,
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        try:
            envelope = Envelope.from_payload(payload)
        except ValueError as exc:
            raise LcedaError(
                f"无法解析 CLI 信封: {exc}",
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            ) from exc
        if not envelope.ok:
            err = envelope.error or {}
            raise LcedaError(
                str(err.get("message") or "lceda-pro 命令失败"),
                code=str(err.get("code") or "UNKNOWN"),
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                envelope=envelope,
            )
        return envelope

    # --- 命令封装 ---------------------------------------------------------
    def doctor(self) -> Envelope:
        return self._run(["doctor"])

    def open_project(self, path: str | Path, *, headless: bool = False) -> Envelope:
        args = ["open", "--path", str(path)]
        if headless:
            args.append("--headless")
        return self._run(args)

    def list_sessions(self) -> Envelope:
        return self._run(["session", "list"])

    def close_session(self, session: str, *, destroy: bool = False) -> Envelope:
        args = ["session", "close", "--session", str(session)]
        if destroy:
            args.append("--destroy")
        return self._run(args)

    def invoke(
        self,
        session: str,
        *,
        code: str | None = None,
        code_file: str | Path | None = None,
        fn: str | None = None,
        args: dict[str, Any] | None = None,
        timeout_ms: int | None = None,
    ) -> Envelope:
        if (code is None) == (code_file is None):
            raise ValueError("code 与 code_file 必须二选一")
        cmd = ["invoke", "--session", str(session)]
        if code is not None:
            cmd.extend(["--code", code])
        else:
            cmd.extend(["--code-file", str(code_file)])
        if fn is not None:
            cmd.extend(["--fn", fn])
        if args is not None:
            cmd.extend(["--args", json.dumps(args, ensure_ascii=False)])
        if timeout_ms is not None:
            cmd.extend(["--timeout", str(int(timeout_ms))])
        return self._run(cmd)
