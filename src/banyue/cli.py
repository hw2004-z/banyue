"""banyue 命令行入口。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from .agent import BoardAgent, OpenAICompatibleModel
from .bsp import write_bsp
from .flow import FlowRunner, diff_designs
from .lceda import Envelope, LcedaCli, LcedaError
from .models import BoardDesign
from .report import generate_reports

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _print_envelope(envelope: Envelope) -> None:
    _print_json(envelope.to_dict())


def cmd_doctor(args: argparse.Namespace) -> int:
    _print_envelope(LcedaCli().doctor())
    return EXIT_OK


def cmd_open(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.exists():
        print(f"工程路径不存在: {path}", file=sys.stderr)
        return EXIT_ERROR
    envelope = LcedaCli().open_project(path, headless=args.headless)
    _print_json({"ok": True, "session": envelope.value, "value": envelope.value})
    return EXIT_OK


def cmd_sessions(_: argparse.Namespace) -> int:
    _print_envelope(LcedaCli().list_sessions())
    return EXIT_OK


def cmd_close(args: argparse.Namespace) -> int:
    _print_envelope(LcedaCli().close_session(args.session, destroy=args.destroy))
    return EXIT_OK


def cmd_invoke(args: argparse.Namespace) -> int:
    if bool(args.code) == bool(args.code_file):
        print("--code 与 --code-file 必须二选一", file=sys.stderr)
        return EXIT_ERROR
    if args.args:
        try:
            invoke_args = json.loads(args.args)
        except json.JSONDecodeError as exc:
            print(f"--args 不是合法 JSON: {exc}", file=sys.stderr)
            return EXIT_ERROR
    else:
        invoke_args = None
    envelope = LcedaCli().invoke(
        args.session,
        code=args.code,
        code_file=args.code_file,
        fn=args.fn,
        args=invoke_args,
        timeout_ms=args.timeout,
    )
    _print_envelope(envelope)
    return EXIT_OK


def cmd_design_validate(args: argparse.Namespace) -> int:
    try:
        design = BoardDesign.load(args.file)
    except (OSError, ValueError, KeyError) as exc:
        print(f"设计文件读取失败: {exc}", file=sys.stderr)
        return EXIT_ERROR

    issues = design.validate()
    errors = [item for item in issues if item.level == "error"]
    warnings = [item for item in issues if item.level == "warning"]
    failed = bool(errors) or (args.strict and bool(warnings))
    _print_json(
        {
            "ok": not failed,
            "board": design.name,
            "version": design.version,
            "counts": {"error": len(errors), "warning": len(warnings)},
            "issues": [item.to_dict() for item in issues],
        }
    )
    return EXIT_FAIL if failed else EXIT_OK


def cmd_bsp_gen(args: argparse.Namespace) -> int:
    try:
        design = BoardDesign.load(args.file)
        output = write_bsp(design, args.out)
    except (OSError, ValueError, KeyError) as exc:
        print(f"BSP 生成失败: {exc}", file=sys.stderr)
        return EXIT_ERROR
    _print_json(
        {
            "ok": True,
            "board": design.name,
            "version": design.version,
            "generated": [str(output)],
        }
    )
    return EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    try:
        design = BoardDesign.load(args.file)
        outputs = generate_reports(design, args.out)
    except (OSError, ValueError, KeyError) as exc:
        print(f"文档生成失败: {exc}", file=sys.stderr)
        return EXIT_ERROR
    _print_json(
        {
            "ok": True,
            "board": design.name,
            "version": design.version,
            "generated": [str(path) for path in outputs],
        }
    )
    return EXIT_OK


def cmd_flow_build(args: argparse.Namespace) -> int:
    try:
        design = BoardDesign.load(args.file)
    except (OSError, ValueError, KeyError) as exc:
        print(f"设计文件读取失败: {exc}", file=sys.stderr)
        return EXIT_ERROR

    mode = "reuse" if args.reuse else ("project" if args.project and not args.new else "new")
    stages = args.stage or ["project", "sch", "pcb", "verify", "export"]
    if args.stage:
        stages = ["project", *[item for item in stages if item != "project"]]
    runner = FlowRunner(
        design,
        args.out,
        project_path=args.project,
        mode=mode,
        session=args.session,
        exe=args.exe,
        layout=not args.no_layout,
        route=not args.no_route,
        project_name=getattr(args, "project_name", None),
    )
    report = runner.build(stages=stages)
    _print_json(report)
    return EXIT_OK if report["ok"] else EXIT_FAIL


def cmd_flow_revise(args: argparse.Namespace) -> int:
    try:
        old = BoardDesign.load(args.old)
        new = BoardDesign.load(args.new)
    except (OSError, ValueError, KeyError) as exc:
        print(f"设计文件读取失败: {exc}", file=sys.stderr)
        return EXIT_ERROR

    diff = diff_designs(old, new)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    diff_path = out / "design_diff.json"
    diff_path.write_text(json.dumps(diff, ensure_ascii=False, indent=2), encoding="utf-8")

    if diff["locked_broken"] and not args.force:
        _print_json(
            {
                "ok": False,
                "reason": "改版破坏了冻结约束，未进入 EDA 重建",
                "diff": diff,
                "diff_path": str(diff_path),
            }
        )
        return EXIT_FAIL

    mode = "new" if args.new_project else ("project" if args.project else "reuse")
    runner = FlowRunner(
        new,
        out,
        project_path=args.project,
        mode=mode,
        session=args.session,
        exe=args.exe,
        layout=not args.no_layout,
        route=not args.no_route,
        project_name=getattr(args, "project_name", None),
    )
    report = runner.build()
    report["diff"] = diff
    report["diff_path"] = str(diff_path)
    report["locked_broken"] = diff["locked_broken"]
    (out / "flow_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _print_json(report)
    return EXIT_OK if report["ok"] else EXIT_FAIL


def _make_model(args: argparse.Namespace) -> OpenAICompatibleModel | None:
    base_url = args.base_url or os.environ.get("BANYUE_LLM_BASE_URL", "")
    model = args.model or os.environ.get("BANYUE_LLM_MODEL", "")
    if not base_url or not model:
        return None
    return OpenAICompatibleModel(
        base_url=base_url,
        model=model,
        api_key=args.api_key or os.environ.get("BANYUE_LLM_API_KEY", ""),
        timeout=args.model_timeout,
    )


def _agent_flow_options(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "project_path": args.project,
        "mode": "project" if args.project else "new",
        "session": args.session,
        "exe": args.exe,
        "layout": not args.no_layout,
        "route": not args.no_route,
        "project_name": args.project_name,
    }


def cmd_agent_run(args: argparse.Namespace) -> int:
    report = BoardAgent(_make_model(args)).run(
        args.brief or "",
        args.out,
        design_path=args.design,
        template_path=args.template,
        execute=args.execute,
        flow_options=_agent_flow_options(args),
    )
    _print_json(report)
    return EXIT_OK if report["ok"] else EXIT_FAIL


def cmd_ui(args: argparse.Namespace) -> int:
    from .webui import serve

    serve(args.host, args.port, open_browser=not args.no_browser)
    return EXIT_OK


def cmd_agent_revise(args: argparse.Namespace) -> int:
    report = BoardAgent(_make_model(args)).revise(
        args.old,
        args.instruction,
        args.out,
        execute=args.execute,
        flow_options=_agent_flow_options(args),
    )
    _print_json(report)
    return EXIT_OK if report["ok"] else EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="banyue", description="板跃开发板Agent：设计、审计与固件同源生成"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser("doctor", help="探测 lceda-pro CLI 与会话状态")
    p_doctor.set_defaults(func=cmd_doctor)

    p_open = sub.add_parser("open", help="用 lceda-pro 打开工程并返回会话 ID")
    p_open.add_argument("path", help="工程路径（.eprj/.eprj2/.eprj3/.elib）")
    p_open.add_argument("--headless", action="store_true", help="无界面打开")
    p_open.set_defaults(func=cmd_open)

    p_sessions = sub.add_parser("sessions", help="列出 lceda-pro 会话")
    p_sessions.set_defaults(func=cmd_sessions)

    p_close = sub.add_parser("close", help="关闭会话")
    p_close.add_argument("session", help="会话 ID")
    p_close.add_argument("--destroy", action="store_true", help="同时关闭窗口")
    p_close.set_defaults(func=cmd_close)

    p_invoke = sub.add_parser("invoke", help="在会话内执行 JavaScript")
    p_invoke.add_argument("session", help="会话 ID")
    p_invoke.add_argument("--code", help="JavaScript 源码（函数体）")
    p_invoke.add_argument("--code-file", help="从文件读取 JavaScript 源码")
    p_invoke.add_argument("--fn", help="注册函数名，默认 run")
    p_invoke.add_argument("--args", help="JSON 对象参数")
    p_invoke.add_argument("--timeout", type=int, help="调用预算（毫秒）")
    p_invoke.set_defaults(func=cmd_invoke)

    p_design = sub.add_parser("design", help="设计模型操作")
    design_sub = p_design.add_subparsers(dest="design_command", required=True)
    p_validate = design_sub.add_parser("validate", help="校验设计模型 JSON")
    p_validate.add_argument("file", help="设计模型 JSON 文件")
    p_validate.add_argument("--strict", action="store_true", help="把 warning 视为失败")
    p_validate.set_defaults(func=cmd_design_validate)

    p_bsp = sub.add_parser("bsp", help="固件 BSP 生成")
    bsp_sub = p_bsp.add_subparsers(dest="bsp_command", required=True)
    p_bsp_gen = bsp_sub.add_parser("gen", help="生成 board_config.h")
    p_bsp_gen.add_argument("file", help="设计模型 JSON 文件")
    p_bsp_gen.add_argument("--out", required=True, help="输出目录")
    p_bsp_gen.set_defaults(func=cmd_bsp_gen)

    p_report = sub.add_parser("report", help="生成 WPS 可打开的 docx/xlsx/pptx")
    p_report.add_argument("file", help="设计模型 JSON 文件")
    p_report.add_argument("--out", required=True, help="输出目录")
    p_report.set_defaults(func=cmd_report)

    p_agent = sub.add_parser("agent", help="自然语言构想、变更与 EDA 的统一 Agent 入口")
    agent_sub = p_agent.add_subparsers(dest="agent_command", required=True)

    def add_agent_options(command: argparse.ArgumentParser) -> None:
        command.add_argument("--out", required=True, help="任务与产物输出目录")
        command.add_argument("--execute", action="store_true", help="校验通过后实际执行 EDA")
        command.add_argument("--base-url", help="OpenAI 兼容服务地址，或设 BANYUE_LLM_BASE_URL")
        command.add_argument("--api-key", help="模型 API Key，或设 BANYUE_LLM_API_KEY")
        command.add_argument("--model", help="模型名，或设 BANYUE_LLM_MODEL")
        command.add_argument("--model-timeout", type=float, default=180.0, help="模型超时秒数")
        command.add_argument("--project", help="已有 .eprj3 工程；缺省执行时新建工程")
        command.add_argument("--project-name", help="新建工程显示名")
        command.add_argument("--session", help="复用指定 EDA 会话")
        command.add_argument("--exe", help="lceda-pro 可执行文件路径")
        command.add_argument("--no-layout", action="store_true", help="跳过自动布局")
        command.add_argument("--no-route", action="store_true", help="跳过自动布线")

    p_agent_run = agent_sub.add_parser("run", help="从构想生成设计，可选执行全链路")
    p_agent_run.add_argument("brief", nargs="?", help="一句产品构想")
    p_agent_run.add_argument("--design", help="已有 design.json，跳过模型生成")
    p_agent_run.add_argument("--template", help="同架构参考 design.json")
    add_agent_options(p_agent_run)
    p_agent_run.set_defaults(func=cmd_agent_run)

    p_agent_revise = agent_sub.add_parser("revise", help="从变更说明生成新版设计并校验冻结项")
    p_agent_revise.add_argument("old", help="改版前 design.json")
    p_agent_revise.add_argument("instruction", help="自然语言变更说明")
    add_agent_options(p_agent_revise)
    p_agent_revise.set_defaults(func=cmd_agent_revise)

    p_ui = sub.add_parser("ui", help="启动本地网页界面（127.0.0.1）")
    p_ui.add_argument("--host", default="127.0.0.1", help="监听地址，默认仅本机")
    p_ui.add_argument("--port", type=int, default=8765, help="端口，默认 8765")
    p_ui.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    p_ui.set_defaults(func=cmd_ui)

    p_flow = sub.add_parser("flow", help="一条命令跑通原理图、PCB 与制造文件")
    flow_sub = p_flow.add_subparsers(dest="flow_command", required=True)

    p_build = flow_sub.add_parser("build", help="从 design.json 生成工程与制造文件")
    p_build.add_argument("file", help="设计模型 JSON 文件")
    p_build.add_argument("--out", required=True, help="输出目录")
    p_build.add_argument("--project", help="已有 .eprj3 工程路径；缺省时新建工程")
    p_build.add_argument("--project-name", help="工程显示名，缺省用设计名")
    p_build.add_argument("--new", action="store_true", help="新建工程（默认）")
    p_build.add_argument("--reuse", action="store_true", help="复用同名工程")
    p_build.add_argument("--session", help="复用指定的 lceda-pro 会话")
    p_build.add_argument("--exe", help="lceda-pro 可执行文件路径")
    p_build.add_argument("--no-layout", action="store_true", help="跳过自动布局")
    p_build.add_argument("--no-route", action="store_true", help="跳过自动布线")
    p_build.add_argument(
        "--stage",
        action="append",
        choices=["sch", "pcb", "verify", "export"],
        help="只跑到指定阶段，可重复",
    )
    p_build.set_defaults(func=cmd_flow_build)

    p_revise = flow_sub.add_parser("revise", help="改版：比对冻结项并在同一工程重建复验")
    p_revise.add_argument("old", help="改版前 design.json")
    p_revise.add_argument("new", help="改版后 design.json")
    p_revise.add_argument("--out", required=True, help="输出目录")
    p_revise.add_argument("--project", help="已有 .eprj3 工程路径")
    p_revise.add_argument("--project-name", help="工程显示名，缺省用新设计名")
    p_revise.add_argument("--new-project", dest="new_project", action="store_true", help="改版时新建工程")
    p_revise.add_argument("--force", action="store_true", help="冻结项被破坏时仍继续")
    p_revise.add_argument("--session", help="复用指定的 lceda-pro 会话")
    p_revise.add_argument("--exe", help="lceda-pro 可执行文件路径")
    p_revise.add_argument("--no-layout", action="store_true", help="跳过自动布局")
    p_revise.add_argument("--no-route", action="store_true", help="跳过自动布线")
    p_revise.set_defaults(func=cmd_flow_revise)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except LcedaError as exc:
        _print_json(
            {
                "ok": False,
                "error": {
                    "code": exc.code,
                    "message": str(exc),
                    "exit_code": exc.exit_code,
                },
            }
        )
        return EXIT_ERROR
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
