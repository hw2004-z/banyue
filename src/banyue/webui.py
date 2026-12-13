"""本地网页界面：把 agent run / revise 包装成可点击的单页应用。

只监听 127.0.0.1，不对外暴露；模型密钥仅保存在进程内存中，不写盘。
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .agent import BoardAgent, OpenAICompatibleModel
from .lceda import LcedaCli, LcedaError

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ANCHOR = ROOT / "deliverables" / "vest_mb_flow" / "project" / "BANYUE-CHAIN-3.eprj3"
MAX_JOBS = 20


class JobStore:
    """内存任务表；只保留最近的任务，避免无限增长。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(self, payload: dict[str, Any]) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "id": job_id,
                "status": "running",
                "started": time.time(),
                "elapsed": 0.0,
                "payload": {k: v for k, v in payload.items() if k != "api_key"},
                "report": None,
                "error": None,
            }
            while len(self._jobs) > MAX_JOBS:
                oldest = next(iter(self._jobs))
                self._jobs.pop(oldest)
        return job_id

    def finish(self, job_id: str, report: dict[str, Any] | None, error: str | None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job["status"] = "done" if report and report.get("ok") else "failed"
            job["elapsed"] = round(time.time() - job["started"], 1)
            job["report"] = report
            job["error"] = error
            job["payload"].pop("api_key", None)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            snapshot = dict(job)
            if snapshot["status"] == "running":
                snapshot["elapsed"] = round(time.time() - snapshot["started"], 1)
            return snapshot


STORE = JobStore()


def _resolve_path(value: str | None, default: str | None = None) -> Path:
    text = (value or default or "").strip()
    path = Path(text)
    if not path.is_absolute():
        path = ROOT / path
    return path


def _make_model(payload: dict[str, Any]) -> OpenAICompatibleModel | None:
    base_url = (payload.get("base_url") or os.environ.get("BANYUE_LLM_BASE_URL", "")).strip()
    model = (payload.get("model") or os.environ.get("BANYUE_LLM_MODEL", "")).strip()
    if not base_url or not model:
        return None
    api_key = payload.get("api_key") or os.environ.get("BANYUE_LLM_API_KEY", "")
    return OpenAICompatibleModel(base_url=base_url, model=model, api_key=api_key)


def _ensure_session() -> str:
    """执行前保证有可用的无界面会话；没有就用锚点工程开一个。"""
    sessions = LcedaCli().list_sessions().value or []
    alive = [item for item in sessions if item.get("headless") and item.get("status") == "alive"]
    if alive:
        return alive[0]["sessionId"]
    if DEFAULT_ANCHOR.is_file():
        return LcedaCli().open_project(DEFAULT_ANCHOR, headless=True).value["sessionId"]
    raise RuntimeError(
        "没有可用的 EDA 会话，且找不到锚点工程。请先执行 "
        "banyue open <工程.eprj3> --headless"
    )


def _execute_job(job_id: str, payload: dict[str, Any]) -> None:
    try:
        mode = payload.get("mode") or "run"
        out = _resolve_path(payload.get("out"), "build/ui_job")
        flow_options: dict[str, Any] = {"mode": "new"}
        if payload.get("execute"):
            flow_options["session"] = _ensure_session()
        if payload.get("project_name"):
            flow_options["project_name"] = payload["project_name"]

        agent = BoardAgent(_make_model(payload))
        execute = bool(payload.get("execute"))
        if mode == "revise":
            report = agent.revise(
                _resolve_path(payload.get("old")),
                payload.get("instruction") or "",
                out,
                execute=execute,
                flow_options=flow_options,
            )
        elif mode == "design":
            report = agent.run(
                "",
                out,
                design_path=_resolve_path(payload.get("design")),
                execute=execute,
                flow_options=flow_options,
            )
        else:
            template = payload.get("template")
            report = agent.run(
                payload.get("brief") or "",
                out,
                template_path=_resolve_path(template) if template else None,
                execute=execute,
                flow_options=flow_options,
            )
        STORE.finish(job_id, report, None)
    except (LcedaError, OSError, ValueError, RuntimeError) as exc:
        STORE.finish(job_id, None, str(exc))


_CACHE: dict[str, Any] = {"sessions": None, "error": "", "ts": 0.0}
_CACHE_LOCK = threading.Lock()


def _refresh_session_cache() -> None:
    try:
        sessions = LcedaCli().list_sessions().value or []
        count = len([s for s in sessions if s.get("status") == "alive"])
        with _CACHE_LOCK:
            _CACHE.update(sessions=count, error="", ts=time.time())
    except (LcedaError, OSError) as exc:
        with _CACHE_LOCK:
            _CACHE.update(sessions=None, error=str(exc), ts=time.time())


def _start_cache_thread() -> None:
    def loop() -> None:
        while True:
            _refresh_session_cache()
            time.sleep(20)

    threading.Thread(target=loop, daemon=True).start()


def _status() -> dict[str, Any]:
    model_ready = bool(os.environ.get("BANYUE_LLM_BASE_URL")) and bool(
        os.environ.get("BANYUE_LLM_MODEL")
    )
    with _CACHE_LOCK:
        sessions = _CACHE["sessions"]
        session_error = _CACHE["error"]
    return {
        "workspace": str(ROOT),
        "model_from_env": model_ready,
        "sessions": sessions,
        "anchor": str(DEFAULT_ANCHOR) if DEFAULT_ANCHOR.is_file() else "",
        "anchor_exists": DEFAULT_ANCHOR.is_file(),
        "session_error": session_error,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "BoardYueUI/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # 静默访问日志
        return

    def _send(self, status: int, payload: Any, content_type: str = "application/json") -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(
            payload, ensure_ascii=False
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(200, PAGE.encode("utf-8"), "text/html")
        elif parsed.path == "/api/status":
            self._send(200, _status())
        elif parsed.path == "/api/job":
            job_id = (parse_qs(parsed.query).get("id") or [""])[0]
            job = STORE.get(job_id)
            if job is None:
                self._send(404, {"error": "任务不存在"})
            else:
                self._send(200, job)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"error": f"请求不是合法 JSON: {exc}"})
            return

        if parsed.path == "/api/run":
            job_id = STORE.create(payload)
            threading.Thread(target=_execute_job, args=(job_id, payload), daemon=True).start()
            self._send(200, {"job_id": job_id})
        elif parsed.path == "/api/open":
            target = _resolve_path(payload.get("path"))
            if not target.exists():
                self._send(404, {"error": f"路径不存在: {target}"})
                return
            if os.name == "nt":
                os.startfile(str(target))  # noqa: S606
            self._send(200, {"ok": True, "path": str(target)})
        else:
            self._send(404, {"error": "not found"})


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>板跃 BoardYue · AI 硬件设计 Agent</title>
<style>
:root{
  --bg:#0d1117;--panel:#161b22;--panel2:#1c2430;--line:#263041;
  --text:#e6edf3;--muted:#8b98a9;--accent:#2f81f7;--cyan:#39d0d8;
  --ok:#3fb950;--warn:#d29922;--bad:#f85149;
}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#15304f 0%,var(--bg) 55%);
  color:var(--text);font:14px/1.6 "Segoe UI","Microsoft YaHei",system-ui,sans-serif;min-height:100vh}
header{display:flex;justify-content:space-between;align-items:center;gap:24px;
  padding:26px 40px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:16px}
.logo{display:grid;place-items:center;width:52px;height:52px;border-radius:14px;
  background:linear-gradient(135deg,var(--accent),var(--cyan));color:#06121f;font-weight:800;font-size:18px}
h1{margin:0;font-size:20px;letter-spacing:.5px}
.tagline{margin:2px 0 0;color:var(--muted);font-size:12.5px}
.status{display:flex;gap:10px;align-items:center;font-size:12px;color:var(--muted)}
.pill{padding:6px 12px;border:1px solid var(--line);border-radius:999px;background:var(--panel)}
.pill.on{border-color:rgba(63,185,80,.5);color:var(--ok)}
.pill.off{border-color:rgba(248,81,73,.4);color:#ff8b84}
main{display:grid;grid-template-columns:minmax(360px,520px) 1fr;gap:24px;
  padding:24px 40px 48px;align-items:start}
@media (max-width:1080px){main{grid-template-columns:1fr}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:22px}
.tabs{display:flex;gap:8px;margin-bottom:18px;background:var(--panel2);padding:5px;border-radius:12px}
.tabs button{flex:1;border:0;background:transparent;color:var(--muted);padding:9px 6px;
  border-radius:9px;cursor:pointer;font-size:13px;font-weight:600}
.tabs button.active{background:#243146;color:var(--text)}
label{display:block;margin-bottom:14px;font-size:12.5px;color:var(--muted)}
input,textarea{width:100%;margin-top:6px;background:#0f1620;color:var(--text);
  border:1px solid var(--line);border-radius:10px;padding:11px 12px;font:inherit;outline:none}
input:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(47,129,247,.15)}
textarea{resize:vertical}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media (max-width:560px){.row{grid-template-columns:1fr}}
.check{display:flex;align-items:center;gap:9px;color:var(--text);margin:6px 0 16px}
.check input{width:auto;margin:0}
details.model{border:1px dashed var(--line);border-radius:12px;padding:12px 14px;margin-bottom:16px}
details.model summary{cursor:pointer;color:var(--muted);font-size:12.5px}
details.model[open] summary{margin-bottom:12px;color:var(--text)}
.hint{color:var(--muted);font-size:11.5px;margin:4px 0 0}
.primary{width:100%;border:0;border-radius:11px;padding:13px;font-size:14px;font-weight:700;
  color:#06121f;background:linear-gradient(135deg,var(--cyan),var(--accent));cursor:pointer}
.primary:disabled{opacity:.55;cursor:not-allowed}
.result{min-height:320px}
.hidden{display:none}
.badge{display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border-radius:999px;
  font-size:12px;font-weight:700;border:1px solid var(--line)}
.badge.ok{color:var(--ok);border-color:rgba(63,185,80,.45);background:rgba(63,185,80,.08)}
.badge.bad{color:#ff8b84;border-color:rgba(248,81,73,.45);background:rgba(248,81,73,.08)}
.badge.run{color:var(--cyan);border-color:rgba(57,208,216,.45);background:rgba(57,208,216,.08)}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:12px;margin:18px 0}
.metric{background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:13px 14px}
.metric b{display:block;font-size:21px;line-height:1.2}
.metric span{color:var(--muted);font-size:11.5px}
.timeline{margin:16px 0 0;padding:0;list-style:none}
.timeline li{position:relative;padding:0 0 16px 22px;border-left:2px solid var(--line);color:var(--muted);font-size:12.5px}
.timeline li:last-child{border-color:transparent;padding-bottom:0}
.timeline li::before{content:"";position:absolute;left:-6px;top:3px;width:10px;height:10px;border-radius:50%;
  background:var(--accent)}
.timeline li.ok::before{background:var(--ok)}
.timeline li.bad::before{background:var(--bad)}
.timeline li b{color:var(--text);font-weight:600}
.paths{margin-top:16px;font-family:Consolas,monospace;font-size:11.5px;color:var(--muted);word-break:break-all}
.paths div{padding:7px 10px;background:#0f1620;border:1px solid var(--line);border-radius:8px;margin-top:6px}
.err{margin-top:14px;padding:14px;border-radius:10px;background:rgba(248,81,73,.08);
  border:1px solid rgba(248,81,73,.35);color:#ffb4ae;font-size:12.5px;white-space:pre-wrap}
pre{margin:14px 0 0;padding:14px;background:#0f1620;border:1px solid var(--line);border-radius:10px;
  max-height:340px;overflow:auto;font-size:11.5px;color:#b9c6d4}
.spinner{display:inline-block;width:14px;height:14px;border:2px solid rgba(57,208,216,.25);
  border-top-color:var(--cyan);border-radius:50%;animation:spin .9s linear infinite;vertical-align:-2px}
@keyframes spin{to{transform:rotate(360deg)}}
.actions{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap}
.ghost{border:1px solid var(--line);background:var(--panel2);color:var(--text);
  border-radius:9px;padding:9px 14px;font-size:12px;cursor:pointer}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="logo">板跃</div>
    <div>
      <h1>BoardYue Agent · AI 硬件设计</h1>
      <p class="tagline">以嘉立创EDA CLI 与 .eprj3 工程文件为起点 · 释放 AI 创造力 · 突破硬件开发边界</p>
    </div>
  </div>
  <div class="status" id="status"><span class="pill">正在检测本机环境…</span></div>
  <a class="badge" href="https://github.com/hw2004-z/banyue/issues" target="_blank" rel="noopener">反馈建议</a>
</header>

<main>
  <section class="panel">
    <div class="tabs" id="tabs">
      <button data-mode="run" class="active">构想生成</button>
      <button data-mode="revise">自然语言改版</button>
      <button data-mode="design">已有设计</button>
    </div>

    <div id="form-run">
      <label>产品构想
        <textarea id="brief" rows="5" placeholder="做一块45×35mm的ESP32-C3呼吸训练主板，带六轴IMU、呼吸带ADC、马达驱动、两枚按键、状态灯、USB-C供电与锂电池充电保护；板框和USB-C位置锁定，天线净空15mm。"></textarea>
      </label>
      <label>同架构参考设计（可选）
        <input id="template" value="examples/vest_mb.design.json">
      </label>
    </div>

    <div id="form-revise" class="hidden">
      <label>改版前设计<input id="old" value="examples/vest_mb.design.json"></label>
      <label>变更说明
        <textarea id="instruction" rows="4" placeholder="去掉外部ADS1115，呼吸带直连GPIO0"></textarea>
      </label>
    </div>

    <div id="form-design" class="hidden">
      <label>设计文件<input id="design" value="examples/vest_mb.design.json"></label>
    </div>

    <div class="row">
      <label>输出目录<input id="out" value="build/ui_job"></label>
      <label>工程名<input id="project_name" placeholder="BANYUE-UI-DEMO"></label>
    </div>

    <label class="check"><input type="checkbox" id="execute"> 执行真实 EDA（需要本机嘉立创EDA专业版）</label>

    <details class="model">
      <summary>模型设置（DeepSeek 等 OpenAI 兼容服务）</summary>
      <div class="row">
        <label>服务地址<input id="base_url" placeholder="https://api.deepseek.com/v1"></label>
        <label>模型名<input id="model" placeholder="deepseek-v4-pro"></label>
      <p class="hint">推荐 deepseek-v4-pro 或 deepseek-chat；不要用 deepseek-reasoner，推理模型容易输出超长、JSON 格式崩坏。智谱推荐 glm-5.3-flash 或 glm-5.4，glm-4-flash 上下文太小会报 500。</p>
      </div>
      <label>API Key<input id="api_key" type="password" placeholder="sk-..."></label>
      <p class="hint">留空则读取 BANYUE_LLM_* 环境变量。密钥只在本进程内存中使用，不写盘、不进报告。</p>
      <button type="button" class="ghost" id="deepseekModel">填入 DeepSeek（云端）</button>
      <button type="button" class="ghost" id="zhipuModel">填入智谱 GLM（有免费模型）</button>
      <button type="button" class="ghost" id="localModel">填入本地免费模型（Ollama）</button>
      <p class="hint">先安装 Ollama 并执行 <code>ollama pull qwen2.5-coder:7b</code>，再点上面的按钮；模型名以 <code>ollama list</code> 为准。</p>
    </details>

    <button class="primary" id="run">开始运行</button>
  </section>

  <section class="panel result" id="result">
    <div style="color:var(--muted);font-size:13px">
      提交任务后，这里会显示阶段进度、ERC/DRC/飞线结果和产物路径。
    </div>
  </section>
</main>

<script>
const $ = (id) => document.getElementById(id);
let mode = 'run';
let jobId = null;
let pollTimer = null;

document.querySelectorAll('#tabs button').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#tabs button').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    mode = btn.dataset.mode;
    $('form-run').classList.toggle('hidden', mode !== 'run');
    $('form-revise').classList.toggle('hidden', mode !== 'revise');
    $('form-design').classList.toggle('hidden', mode !== 'design');
  });
});

function esc(value) {
  return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

async function post(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  return res.json();
}

function renderStatus(info) {
  const el = $('status');
  const model = info.model_from_env
    ? '<span class="pill on">模型：环境变量已配置</span>'
    : '<span class="pill">模型：在左侧填写</span>';
  let eda = '<span class="pill">EDA 状态：检测中</span>';
  if (info.sessions === 0) {
    eda = '<span class="pill off">EDA 会话：未开启</span>';
  } else if (info.sessions > 0) {
    eda = '<span class="pill on">EDA 会话：' + info.sessions + ' 个</span>';
  }
  el.innerHTML = model + eda;
}

async function refreshStatus() {
  try {
    const info = await (await fetch('/api/status')).json();
    renderStatus(info);
    if (!info.model_from_env) {
      document.querySelector('details.model').open = true;
      if (!$('base_url').value) $('base_url').value = 'https://api.deepseek.com/v1';
      if (!$('model').value) $('model').value = 'deepseek-v4-pro';
    }
  } catch (err) {
    $('status').innerHTML = '<span class="pill off">本机服务未响应</span>';
  }
}

function metric(label, value) {
  return '<div class="metric"><b>' + esc(value) + '</b><span>' + esc(label) + '</span></div>';
}

function renderJob(job) {
  const box = $('result');
  const report = job.report;
  if (job.status === 'running') {
    box.innerHTML =
      '<div class="badge run"><span class="spinner"></span> 运行中 · ' + job.elapsed + 's</div>' +
      '<ul class="timeline">' +
      '<li class="ok"><b>接收任务</b>：已保存构想与参数</li>' +
      '<li><b>生成与校验</b>：模型出力 → 本地规则校验</li>' +
      '<li><b>执行</b>：' + (job.payload.execute ? '调用嘉立创EDA 建工程、原理图、PCB、复验、导出' : '未勾选执行，只做规划') + '</li>' +
      '</ul>' +
      '<p class="hint">首次调用模型或 EDA 时耗时较长，页面会自动刷新结果。</p>';
    return;
  }
  if (!report) {
    box.innerHTML =
      '<div class="badge bad">执行失败</div>' +
      '<div class="err">' + esc(job.error || '未知错误') + '</div>';
    return;
  }

  const ok = report.ok === true;
  const flow = report.flow || {};
  const stages = flow.stages || {};
  const verify = (stages.verify && stages.verify.data) || {};
  const erc = verify.erc || {};
  const drc = verify.drc || {};
  const ratlines = verify.ratlines || {};
  const placed = (stages.sch && stages.sch.data && stages.sch.data.placed) || [];
  const files = (stages.export && stages.export.data && stages.export.data.files) || [];
  const policy = verify.policy || {};

  let html = '<div class="badge ' + (ok ? 'ok' : 'bad') + '">' +
    (ok ? (report.status === 'completed' ? '已完成 · 真实 EDA 产物已生成' : '规划完成 · 已通过校验') : '失败') +
    '</div>';

  html += '<div class="metrics">' +
    metric('板卡', report.board || '-') +
    metric('版本', report.version || '-') +
    metric('设计校验', (report.validation || []).length === 0 ? '0 error' : (report.validation || []).length + ' 项提示') +
    metric('运行耗时', job.elapsed + 's') +
    (flow.ok !== undefined ? metric('器件', placed.length || ((stages.pcb && stages.pcb.data && stages.pcb.data.componentCount) || 0)) : '') +
    (flow.ok !== undefined ? metric('ERC', (erc.errors || 0) + ' error') : '') +
    (flow.ok !== undefined ? metric('飞线', (ratlines.count || 0) + ' 条') : '') +
    (flow.ok !== undefined ? metric('DRC 阻断', (policy.drc_blocking || []).length + ' 项') : '') +
    (flow.ok !== undefined ? metric('制造文件', files.length + ' 个') : '') +
    '</div>';

  if (report.model) {
    const m = report.model;
    html += '<div class="paths"><div>模型：' + esc(m.model || m.provider || m.mode || '-') +
      (m.response_id ? '　response_id: ' + esc(m.response_id) : '') + '</div></div>';
  }

  if (report.error) {
    html += '<div class="err">' + esc(report.error.code || report.error.type) + '：' +
      esc(report.error.message) + '</div>';
  }

  html += '<ul class="timeline">';
  const order = [['project', '新建工程'], ['sch', '原理图'], ['pcb', 'PCB 与布局布线'], ['verify', 'ERC / DRC / 飞线复验'], ['export', '制造文件导出'], ['docs', 'BSP 与办公文档']];
  order.forEach(([key, label]) => {
    const stage = stages[key];
    if (!stage) return;
    html += '<li class="' + (stage.ok ? 'ok' : 'bad') + '"><b>' + label + '</b>：' +
      (stage.ok ? '通过' : '未通过') + '</li>';
  });
  if (report.diff) {
    html += '<li class="ok"><b>改版差异</b>：新增 ' + (report.diff.components.added || []).length +
      ' 器件，移除 ' + (report.diff.components.removed || []).length +
      '，冻结项破坏 ' + (report.diff.locked_broken || []).length + '</li>';
  }
  html += '</ul>';

  const paths = [];
  if (report.design_path) paths.push('设计：' + report.design_path);
  if (report.report_path) paths.push('报告：' + report.report_path);
  if (report.diff_path) paths.push('差异：' + report.diff_path);
  (files || []).forEach((f) => paths.push('产物：' + f));
  if (paths.length) {
    html += '<div class="paths">' + paths.map((p) => '<div>' + esc(p) + '</div>').join('') + '</div>';
  }

  html += '<div class="actions"><button class="ghost" id="openOut">打开输出目录</button>' +
    '<button class="ghost" id="rawToggle">查看原始报告</button></div>' +
    '<pre id="raw" class="hidden">' + esc(JSON.stringify(report, null, 2)) + '</pre>';

  box.innerHTML = html;
  const openBtn = $('openOut');
  if (openBtn) {
    openBtn.addEventListener('click', () => post('/api/open', { path: $('out').value }));
  }
  $('rawToggle').addEventListener('click', () => $('raw').classList.toggle('hidden'));
}

async function poll() {
  if (!jobId) return;
  try {
    const job = await (await fetch('/api/job?id=' + jobId)).json();
    renderJob(job);
    if (job.status === 'running') {
      pollTimer = setTimeout(poll, 1200);
    } else {
      jobId = null;
      refreshStatus();
    }
  } catch (err) {
    pollTimer = setTimeout(poll, 2000);
  }
}

$('deepseekModel').addEventListener('click', () => {
  $('base_url').value = 'https://api.deepseek.com/v1';
  $('model').value = 'deepseek-v4-pro';
  $('api_key').focus();
});

$('zhipuModel').addEventListener('click', () => {
  $('base_url').value = 'https://open.bigmodel.cn/api/paas/v4';
  $('model').value = 'glm-5.3-flash';
  $('api_key').focus();
});

$('localModel').addEventListener('click', () => {
  $('base_url').value = 'http://127.0.0.1:11434/v1';
  $('model').value = 'qwen2.5-coder:7b';
  $('api_key').value = '';
});

$('run').addEventListener('click', async () => {
  const payload = {
    mode: mode,
    brief: $('brief').value,
    template: $('template').value,
    old: $('old').value,
    instruction: $('instruction').value,
    design: $('design').value,
    out: $('out').value,
    project_name: $('project_name').value,
    execute: $('execute').checked,
    base_url: $('base_url').value,
    model: $('model').value,
    api_key: $('api_key').value
  };
  if (mode === 'revise' && !payload.instruction.trim()) {
    alert('请填写变更说明');
    return;
  }
  if (mode === 'run' && !payload.brief.trim()) {
    alert('请填写产品构想，或切换到「已有设计」');
    return;
  }
  const btn = $('run');
  btn.disabled = true;
  btn.textContent = '任务提交中…';
  try {
    const result = await post('/api/run', payload);
    if (result.error) {
      alert(result.error);
      return;
    }
    jobId = result.job_id;
    $('result').innerHTML = '<div class="badge run"><span class="spinner"></span> 已提交，准备执行…</div>';
    poll();
  } finally {
    btn.disabled = false;
    btn.textContent = '开始运行';
  }
});

refreshStatus();
</script>
</body>
</html>
"""


def serve(host: str = "127.0.0.1", port: int = 8765, *, open_browser: bool = True) -> None:
    _start_cache_thread()
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        print(f"无法监听 {host}:{port}：{exc}")
        print("端口可能已被占用；请关闭旧窗口后重试，或用 --port 换一个端口。")
        return
    url = f"http://{host}:{port}"
    print(f"板跃 BoardYue 图形界面已启动：{url}")
    print("按 Ctrl+C 停止。")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
