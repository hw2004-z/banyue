# 板跃 BoardYue · 硬件开发 Agent

> **从一句产品构想出发**，Agent 先把它拆成可校验的 `design.json`，再由一条命令驱动嘉立创EDA生成可编辑工程与制造文件，并在改版时比对冻结约束、闭环复验。
>
> 参赛话题：`#嘉立创EDA AI生态热身赛`　赛道：AI Agent（独立 Agent / Agent Skill / Workflow）
>
> 仓库地址：https://github.com/hw2004-z/banyue

## 这是什么

板跃是一个本地运行的工具型 Agent。它不另造数据格式，而是直接驱动 **嘉立创EDA专业版**：

- 用 CLI 建立无界面会话，新建工程并生成原理图（器件、网络、ERC）；
- 把原理图转到 PCB，画板框、自动布局、自动布线，跑 DRC 与飞线检查；
- 导出 Gerber、钻孔、BOM、坐标文件；
- 由同一份设计模型生成固件 `board_config.h` 与 WPS 可直接打开的 docx/xlsx/pptx；
- 改版时先比对冻结项，再在同一工程重建并复验。

Agent 的产物是**可回读、可继续编辑的工程文件本身**，不是一段建议文本。`banyue agent run` 接收自然语言构想，调用 OpenAI 兼容模型生成设计；`design.json` 校验、冻结项检查和 EDA 执行全部由本地确定性代码完成。模型响应、校验结果与任务报告均落盘，可重跑、可核验。

## 功能

| 命令 | 作用 |
| --- | --- |
| `banyue doctor` | 检查嘉立创EDA CLI 是否可用、版本与路径 |
| `banyue open <工程.eprj3>` | 以无界面会话打开工程 |
| `banyue sessions` / `banyue close` | 查看 / 关闭会话 |
| `banyue invoke <脚本.js>` | 在会话中执行 EDA JS API 脚本 |
| `banyue ui` | 启动本地网页界面（127.0.0.1:8765），可视化生成、改版与执行 |
| `banyue agent run "<构想>" --out <dir>` | 自然语言生成并校验设计；加 `--execute` 后继续执行全链路 |
| `banyue agent revise <旧.json> "<变更>" --out <dir>` | 自然语言改版，先校验冻结项，再加 `--execute` 重建复验 |
| `banyue design validate <design.json>` | 校验设计模型（GPIO 冲突、strapping、网络引用与引脚跨网冲突） |
| `banyue flow build <design.json> --out <dir>` | **全链路**：新建/复用工程 → 原理图 → 转 PCB → 板框/布局/布线 → ERC/DRC/飞线 → Gerber/BOM/坐标 + BSP/文档 |
| `banyue flow revise <旧.json> <新.json> --out <dir>` | 改版：比对器件/网络/冻结项，未破坏约束时在同一工程重建并复验 |
| `banyue bsp gen <design.json> --out <dir>` | 生成固件引脚头文件 `board_config.h` |
| `banyue report <design.json> --out <dir>` | 生成设计说明 docx、BOM xlsx、测试记录 xlsx、评审 pptx |

## 安装

要求：Windows、Python ≥ 3.11。

```powershell
cd <仓库目录>
python -m pip install -e .
```

只有 `doctor / open / invoke / flow` 和 `agent --execute` 需要本机安装 **嘉立创EDA专业版（含 CLI）**。自然语言生成还需要 OpenAI 兼容模型；下面案例 1–4 完全离线，不装 EDA、不配置模型也能跑。

### 图形界面

双击仓库根目录的 `start_ui.bat`，或在终端执行：

```powershell
banyue ui
```

默认打开 http://127.0.0.1:8765 ，只监听本机；**窗口关闭后页面就不能访问**。界面可填写构想或变更说明、勾选是否执行真实 EDA，并查看 ERC/DRC/飞线与产物路径；模型密钥只保存在进程内存中。评审可离线打开的实测成果页在 `deliverables/agent-demo/agent-demo.html`。

#### 零成本方案（学生 / 老师 / 零基础）

1. 安装 [Ollama](https://ollama.com/download)，执行 `ollama pull qwen2.5-coder:7b`；
2. 双击 `start_ui.bat`，展开「模型设置」，点「填入本地免费模型（Ollama）」；
3. 勾选「执行真实 EDA」，填写想做的东西，点「开始运行」。

嘉立创EDA专业版免费，模型在本机运行，整条链路不产生 API 费用。本地 7B 模型生成质量弱于云端大模型，重要项目建议用云端模型复核。使用中遇到问题或想提建议，可在 [Issues](https://github.com/hw2004-z/banyue/issues) 反馈。

## 五个可运行案例

案例均通过统一入口执行，也可用 `banyue` 命令替代 `python -m banyue.cli`。

### 案例 1：设计模型校验

```powershell
python -m banyue.cli design validate examples/vest_mb.design.json
```

预期结果：

```json
{ "ok": true, "board": "VEST-MB", "version": "0.1",
  "counts": { "error": 0, "warning": 0 }, "issues": [] }
```

验证点：20 个器件、19 个网络、7 个引脚分配无 GPIO 冲突，strapping 引脚未被占用。

### 案例 2：固件 BSP 生成

```powershell
python -m banyue.cli bsp gen examples/vest_mb.design.json --out build/case2
```

预期结果：生成 `build/case2/board_config.h`，且包含

```c
#define BANYUE_PIN_I2C_SDA 4
#define BANYUE_PIN_PAIR_KEY 3
#define BANYUE_PIN_COUNT 7
```

并有冻结约束注释（`board_size_mm`、`antenna_keepout_mm` 等），不含 `known_issues` 文档项。

### 案例 3：办公文档生成（WPS 可打开）

```powershell
python -m banyue.cli report examples/vest_mb.design.json --out build/case3
```

预期结果：产出 4 个文件，均为合法 Office 包（可被 WPS 打开）：

| 文件 | 预期 |
| --- | --- |
| `VEST-MB_设计说明.docx` | 4 张表，器件表 20 行 |
| `VEST-MB_BOM.xlsx` | `BOM` 与 `统计` 两个 sheet，BOM 20 行 |
| `VEST-MB_测试记录.xlsx` | 8 条测试项 |
| `VEST-MB_评审.pptx` | 6 页 |

### 案例 4：Agent 构想生成与离线编排

完全离线、直接复用已有设计：

```powershell
python -m banyue.cli agent run --design examples/vest_mb.design.json --out build/case4_agent
```

预期退出码 0，生成 `design.json` 与 `agent_report.json`；报告中 `status=planned`、`model.mode=provided`，不访问模型、不启动 EDA。

配置任一 OpenAI 兼容模型后，可直接输入构想：

```powershell
$env:BANYUE_LLM_BASE_URL="https://api.openai.com/v1"
$env:BANYUE_LLM_API_KEY="<你的密钥>"
$env:BANYUE_LLM_MODEL="<模型名>"
python -m banyue.cli agent run "做一块45×35mm的ESP32-C3呼吸训练主板，带IMU、呼吸带ADC、马达、两枚按键、RGB灯、USB-C供电和锂电池充电保护；板框与USB-C位置锁定。" --template examples/vest_mb.design.json --out build/case4_llm
```

自然语言改版：

```powershell
python -m banyue.cli agent revise examples/vest_mb.design.json "去掉外部ADS1115，呼吸带直连GPIO0" --out build/case4_revise
```

加 `--execute --project-name BANYUE-AGENT-DEMO` 会在设计校验通过后继续执行 EDA。模型原始响应、设计、校验项、改版差异和失败原因都会保存到输出目录；不加 `--execute` 不会修改硬件工程。

### 案例 5：从设计模型到可打样工程（全链路，需要 EDA）

```powershell
python -m banyue.cli flow build examples/vest_mb.design.json --out build/case4 --new --project-name BANYUE-CASE4
```

这一条命令依次完成：

| 阶段 | 动作 | 报告字段 |
| --- | --- | --- |
| project | 新建工程，拿到 Board/原理图页/PCB | `project.created=true` |
| sch | 放 20 个器件、按网络打 92 个网络标签、62 个未用引脚置 NC | `sch.erc.errors=0`、`sch.unresolved=[]` |
| pcb | 原理图转 PCB、画 45×35mm 板框、自动布局、自动布线 | `pcb.componentCount=20` |
| verify | ERC / DRC / 飞线复验 | `verify.ratlines.count=0` |
| export | Gerber/BOM/坐标/网表/PCB 信息 + BSP + docx/xlsx/pptx | `export.files` 5 个文件 |

预期退出码 0，关键断言：

```text
sch.erc.errors == 0
sch.unresolved == []
pcb.componentCount == 20
verify.ratlines.count == 0
export.files 包含 Gerber/BOM/PickAndPlace/Netlist/PCB_Info
```

只验证原理图与板框、跳过耗时的布局布线：

```powershell
python -m banyue.cli flow build examples/vest_mb.design.json --out build/case4-quick --new --project-name BANYUE-QUICK --stage sch --stage pcb --no-layout --no-route
```

改版复验（v0.2 去掉外部 ADS1115，呼吸带直连 GPIO0）：

```powershell
python -m banyue.cli flow revise examples/vest_mb.design.json examples/vest_mb_v02.design.json --out build/case5 --project "<案例4 生成的工程.eprj3>"
```

先输出 `design_diff.json`；若改动碰到 `locked` 中的板框、器件或约束，命令在进入 EDA 前就以退出码 1 拒绝，除非显式 `--force`。

一键跑完四个离线案例并自动断言：

```powershell
python scripts/run_cases.py
```

预期输出每个案例 `PASS`，最后 `4/4 passed`，退出码 0。

## 单元测试

```powershell
python -m unittest discover -s tests
```

当前 33 个测试全部通过，覆盖 Agent 生成/改版编排、设计模型校验、BSP 生成、办公文档结构、BOM 内容与改版差异/冻结项校验。

## 目录结构

```text
src/banyue/         agent.py(构想/改版编排与模型接入) lceda.py(CLI 封装)
                    models.py(设计模型) flow.py(全链路) js/(EDA 脚本模板)
                    bsp.py report.py cli.py
examples/           vest_mb.design.json（v0.1） vest_mb_v02.design.json（改版示例）
tests/              单元测试
scripts/run_cases.py 四个离线案例的自动执行与断言
references/         设计约束与已知问题记录
build/              生成产物（不入库）
```

## 交付样例

`deliverables/vest_mb/` 保存 VEST-MB 一次完整跑通的产物，可直接核验：

| 文件 | 说明 |
| --- | --- |
| `Gerber.zip` | 2 层 + 丝印/阻焊/钢网/板框 + PTH/NPTH/过孔钻孔 + 飞针测试 |
| `BOM.xlsx` / `PickAndPlace.xlsx` | EDA 导出的物料与坐标文件 |
| `Netlist.enet` / `PCB_Info.txt` | 网表与工程信息 |
| `VEST-MB_设计说明.docx` | Agent 生成的设计说明 |
| `VEST-MB_BOM.xlsx` / `VEST-MB_测试记录.xlsx` | Agent 生成的清单与测试记录 |
| `VEST-MB_评审.pptx` | Agent 生成的评审骨架 |

`deliverables/vest_mb_flow/` 保存 `banyue flow build` 从 `design.json` 新建工程的全链路产物：

| 路径 | 说明 |
| --- | --- |
| `project/` | 可继续编辑的 `.eprj3` 工程（原理图 + PCB） |
| `flow_report.json` | 各阶段结果：ERC 0、19 网络、20 器件、飞线 0、DRC 明细、导出清单 |
| `fab/` | 本次自动生成的 Gerber/BOM/坐标/网表/PCB 信息 |
| `firmware/board_config.h` | 与原理图同源的固件引脚头文件 |
| `docs/` | 自动生成的 docx/xlsx/pptx |

`deliverables/vest_mb_v02_flow/` 保存一次真实改版的产物：去掉外部 ADS1115、呼吸带直连 GPIO0。`design_diff.json` 记录删除 U3、5 个网络变化、冻结项破坏 0 项；重建后 ERC 0、飞线 0、19 器件、5 个制造文件，退出码 0。

## 验证指标

- 全链路一条命令退出码 0：ERC 0 error、飞线 0、20 器件全部转图并落位；
- 制造文件可被板厂工具识别；
- 固件引脚与原理图一致率 100%（同源于设计模型）；
- 冻结项在增量改版中零变化；
- 文档关键数据与工程一致率 100%，可在 WPS 中正常打开。

## 验收材料

- 演示视频分镜、口播稿与录制清单：[docs/演示视频脚本.md](docs/演示视频脚本.md)
- 多模型验证方法、统一任务与记录表：[docs/多模型验证记录.md](docs/多模型验证记录.md)
- 逐项验收对照：[docs/验收表.md](docs/验收表.md)

## 已知限制

- 自然语言生成依赖所配置的 OpenAI 兼容模型；模型输出只是候选设计，必须通过本地校验才能执行。测试使用可控模型替身，实际模型质量以 `agent_report.json` 与原始响应为准。
- 设计模型可带 `pcb_xy` / `pcb_rotation`（mil）布局约束；带了约束就按约束落位，不带则走自动布局。
- 自动布线后若仍有飞线，流水线会按网络自动补直线并重新复验；DRC 只放行 `locked.drc_allowlist` 里列出的规则类型。
- 原理图连通性用网络标签实现（标签直接落在引脚坐标），保证 ERC 0 error 与网表可复验，但不是手工风格的长导线；需要美观走线时可在 EDA 里继续编辑。
- J3 呼吸带与 M1 马达在系统库里用 2.54mm 2Pin 连接器符号占位（真实物料是软排线/马达），BOM 中已标注，选型确认后替换即可。
- PCB 当前保留 2 条 `Slot Region to Track`（USB_5V 与 J1 外壳槽位 0 / 4.6 mil）和 4 条 `Hole to Hole`（J1 封装孔距 8.4 mil < 默认 11.8 mil），均记录为已知项，打样前人工确认；
- 设计模型里声明了 `locked.known_issues` 或 `locked.drc_allowlist` 时，DRC 提示记录为不阻断项；没有声明时 DRC 非零会判定全链路失败。
- DFM 自动预检在 CLI 无界面会话不可用（`NOT_PRIVATE`），需人工复核；
- 高速/射频/高压仅做规则审计，不自动判定合规。

## 开发记录

仓库按赛事要求保留从立项起的连续提交。每个功能点对应独立 commit，提交信息格式：`feat:` / `fix:` / `docs:` / `test:`。
