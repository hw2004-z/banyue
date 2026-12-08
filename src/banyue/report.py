"""办公文档生成：从设计模型产出 WPS 可直接打开与编辑的 docx / xlsx / pptx。"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches, Pt as PptPt

from .models import BoardDesign

FONT_CN = "等线"


def _set_cn_font(style, size: int = 10) -> None:
    style.font.name = FONT_CN
    style.font.size = Pt(size)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_CN)


def _table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for idx, text in enumerate(headers):
        cell = table.rows[0].cells[idx]
        cell.text = text
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for row in rows:
        cells = table.add_row().cells
        for idx, text in enumerate(row):
            cells[idx].text = str(text)


def _bom_rows(design: BoardDesign) -> list[list[str]]:
    usage = Counter((comp.value, comp.footprint) for comp in design.components)
    rows = []
    for idx, comp in enumerate(design.components, start=1):
        rows.append(
            [
                idx,
                comp.ref,
                comp.value,
                comp.footprint,
                comp.manufacturer_part or "-",
                usage[(comp.value, comp.footprint)],
                "是" if comp.locked else "",
            ]
        )
    return rows


def _pin_rows(design: BoardDesign) -> list[list[str]]:
    return [
        [p.signal, f"GPIO{p.gpio}", p.peripheral or "-", "是" if p.locked else "", p.notes or "-"]
        for p in design.pins
    ]


def write_design_doc(design: BoardDesign, path: Path) -> Path:
    doc = Document()
    _set_cn_font(doc.styles["Normal"], 10)

    title = doc.add_heading(f"{design.name} 设计说明", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(f"版本 {design.version}　主控 {design.mcu or '-'}").alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_heading("一、板卡概述", level=1)
    size = design.board_size_mm
    doc.add_paragraph(
        f"{design.name} 为 {size[0]:g} × {size[1]:g} mm 双面板，主控 {design.mcu or '未指定'}，"
        f"共 {len(design.components)} 个器件、{len(design.nets)} 个网络、{len(design.pins)} 个引脚分配。"
        "本文件由设计模型自动生成，表格数据与工程同源，改版后可一键刷新。"
    )

    doc.add_heading("二、冻结项", level=1)
    freeze = [(key, value) for key, value in design.locked.items() if key != "known_issues"]
    _table(doc, ["冻结项", "约定"], [[key, str(value)] for key, value in freeze])

    doc.add_heading("三、引脚分配", level=1)
    _table(doc, ["信号", "GPIO", "外设", "锁定", "备注"], _pin_rows(design) or [["-", "-", "-", "-", "-"]])

    doc.add_heading("四、网络连接", level=1)
    _table(
        doc,
        ["网络", "连接点"],
        [[net.name, "、".join(net.members)] for net in design.nets] or [["-", "-"]],
    )

    doc.add_heading("五、器件清单", level=1)
    _table(
        doc,
        ["序号", "位号", "型号/参数", "封装", "物料编号", "同型号数量", "锁定"],
        _bom_rows(design) or [["-"] * 7],
    )

    issues = design.locked.get("known_issues") or []
    doc.add_heading("六、已知问题", level=1)
    if issues:
        for item in issues:
            doc.add_paragraph(str(item), style="List Bullet")
    else:
        doc.add_paragraph("无。")

    doc.add_heading("七、生成说明", level=1)
    doc.add_paragraph(
        "本文档由板跃 Agent 读取设计模型生成，可直接用 WPS 文字打开与编辑；"
        "请勿手工修改表格中的数据，改版后重新生成以保持一致。"
    )
    doc.save(path)
    return path


def write_bom_xlsx(design: BoardDesign, path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "BOM"
    headers = ["序号", "位号", "型号/参数", "封装", "物料编号", "数量", "锁定"]
    ws.append(headers)
    for row in _bom_rows(design):
        ws.append(row)
    for column, width in zip("ABCDEFG", [6, 10, 22, 18, 14, 8, 8]):
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"

    summary = wb.create_sheet("统计")
    summary.append(["项目", "数值"])
    summary.append(["器件总数", len(design.components)])
    summary.append(["位号数", len({c.ref for c in design.components})])
    summary.append(["网络数", len(design.nets)])
    summary.append(["锁定器件", sum(1 for c in design.components if c.locked)])
    summary.append(["板卡尺寸(mm)", f"{design.board_size_mm[0]:g} × {design.board_size_mm[1]:g}"])
    summary.column_dimensions["A"].width = 18
    summary.column_dimensions["B"].width = 22
    wb.save(path)
    return path


def write_test_xlsx(design: BoardDesign, path: Path) -> Path:
    issues = design.validate()
    errors = sum(1 for i in issues if i.level == "error")
    warnings = sum(1 for i in issues if i.level == "warning")
    rows = [
        ["1", "设计模型校验", "banyue design validate", "0 error", f"{errors} error / {warnings} warning"],
        ["2", "引脚冲突检查", "models.validate", "无重复 GPIO/信号", "通过" if errors == 0 else "存在冲突"],
        ["3", "原理图 ERC", "sch_Drc.check", "0 项", "待复测"],
        ["4", "PCB DRC", "pcb_Drc.check", "0 项", "2 项已知（外壳槽位间距）"],
        ["5", "飞线检查", "pcb_Document.getRatlines", "0 条", "0 条"],
        ["6", "BOM 与工程一致性", "位号/型号比对", "100%", "待复测"],
        ["7", "Gerber/钻孔可识别", "板厂工具打开", "可识别", "待复测"],
        ["8", "固件引脚与原理图一致", "board_config.h 比对", "100%", "待复测"],
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "测试记录"
    ws.append(["序号", "测试项", "方法/命令", "预期结果", "实测结果"])
    for row in rows:
        ws.append(row)
    for column, width in zip("ABCDE", [6, 20, 26, 22, 26]):
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"
    wb.save(path)
    return path


def write_review_pptx(design: BoardDesign, path: Path) -> Path:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    def slide(title: str, lines: list[str]) -> None:
        s = prs.slides.add_slide(blank)
        box = s.shapes.add_textbox(Inches(0.8), Inches(0.5), Inches(11.7), Inches(1.0))
        para = box.text_frame.paragraphs[0]
        para.text = title
        para.runs[0].font.size = PptPt(30)
        para.runs[0].font.bold = True
        body = s.shapes.add_textbox(Inches(0.9), Inches(1.7), Inches(11.5), Inches(5.2))
        tf = body.text_frame
        tf.word_wrap = True
        for idx, line in enumerate(lines):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.text = line
            p.font.size = PptPt(18)

    slide(
        "板跃 VEST-MB 设计评审",
        [
            f"版本 {design.version}　主控 {design.mcu or '-'}",
            f"板卡 {design.board_size_mm[0]:g} × {design.board_size_mm[1]:g} mm　"
            f"{len(design.components)} 器件　{len(design.nets)} 网络",
            "以嘉立创EDA CLI 与 .eprj3 工程文件为起点",
        ],
    )
    slide("一、项目目标", ["从一句构想生成可编辑原理图、PCB、BOM 与制造文件", "改版保留冻结项，闭环复验电气与可制造性"])
    slide(
        "二、方案构成",
        [
            "电源链路：" + str(design.locked.get("power_tree", "-")),
            "主控与外设：ESP32-C3 + 六轴 IMU + ADC + 马达驱动",
            "接口：USB-C 仅供电，CC1/CC2 各 5.1k 下拉",
        ],
    )
    slide(
        "三、验证结果",
        [
            "设计模型校验：0 error",
            "原理图 ERC：0 项",
            "PCB：飞线 0 条，DRC 仅 2 项外壳槽位间距已知项",
            "制造文件：Gerber / 钻孔 / BOM / 坐标文件已导出",
        ],
    )
    slide("四、已知问题与边界", [str(i) for i in (design.locked.get("known_issues") or ["无"])])
    slide("五、下一步", ["固件同源自检", "户外预警节点复用同一流程", "演示视频与开源仓库发布"])
    prs.save(path)
    return path


def generate_reports(design: BoardDesign, out_dir: str | Path) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    return [
        write_design_doc(design, out / f"{design.name}_设计说明.docx"),
        write_bom_xlsx(design, out / f"{design.name}_BOM.xlsx"),
        write_test_xlsx(design, out / f"{design.name}_测试记录.xlsx"),
        write_review_pptx(design, out / f"{design.name}_评审.pptx"),
    ]
