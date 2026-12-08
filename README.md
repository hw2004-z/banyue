# 板跃 BoardYue · 硬件开发 Agent

> **以嘉立创EDA CLI 与 `.eprj3` 工程文件为起点**，把「构想 → 生成 → 打样 → 调试 → 交付」串成一条可追溯流水线。
>
> 参赛话题：`#嘉立创EDA AI生态热身赛`　赛道：AI Agent（独立 Agent / Agent Skill / Workflow）
>
> 仓库地址：https://github.com/hw2004-z/banyue

## 这是什么

板跃是一个本地运行的工具型 Agent。它不另造数据格式，而是直接驱动 **嘉立创EDA专业版**：

- 用 CLI 建立无界面会话，打开 `.eprj3` 工程；
- 在工程里写网络、放器件、连导线、跑 ERC/DRC、布局布线；
- 导出 Gerber、钻孔、BOM、坐标文件；
- 由同一份设计模型生成固件 `board_config.h` 与 WPS 可直接打开的 docx/xlsx/pptx。

Agent 的产物是**可回读、可继续编辑的工程文件本身**，不是一段建议文本。

## 功能

| 命令 | 作用 |
| --- | --- |
| `banyue doctor` | 检查嘉立创EDA CLI 是否可用、版本与路径 |
| `banyue open <工程.eprj3>` | 以无界面会话打开工程 |
| `banyue sessions` / `banyue close` | 查看 / 关闭会话 |
| `banyue invoke <脚本.js>` | 在会话中执行 EDA JS API 脚本 |
| `banyue design validate <design.json>` | 校验设计模型（GPIO 冲突、strapping 引脚、网络与引脚一致性） |
| `banyue bsp gen <design.json> --out <dir>` | 生成固件引脚头文件 `board_config.h` |
| `banyue report <design.json> --out <dir>` | 生成设计说明 docx、BOM xlsx、测试记录 xlsx、评审 pptx |

## 安装

要求：Windows、Python ≥ 3.11。

```powershell
cd <仓库目录>
python -m pip install -e .
```

只有 `doctor / open / invoke` 这些实时操作需要本机安装 **嘉立创EDA专业版（含 CLI）**；下面三个案例完全离线，不装 EDA 也能跑。

## 三个可运行案例

三个案例均通过统一入口执行，也可用 `banyue` 命令替代 `python -m banyue.cli`。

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

一键跑完三个案例并自动断言：

```powershell
python scripts/run_cases.py
```

预期输出每个案例 `PASS`，最后 `3/3 passed`，退出码 0。

## 单元测试

```powershell
python -m unittest discover -s tests
```

当前 18 个测试全部通过，覆盖设计模型校验、BSP 生成、办公文档结构与 BOM 内容。

## 目录结构

```text
src/banyue/         lceda.py(CLI 封装) models.py(设计模型) bsp.py cli.py report.py
examples/           vest_mb.design.json（VEST-MB 设计模型）
tests/              单元测试
scripts/run_cases.py 三个案例的自动执行与断言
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

## 验证指标

- 制造文件可被板厂工具识别；
- 固件引脚与原理图一致率 100%（同源于设计模型）；
- 冻结项在增量改版中零变化；
- 文档关键数据与工程一致率 100%，可在 WPS 中正常打开。

## 已知限制

- PCB 当前保留 2 条 `Slot Region to Track` 提示（USB-C 外壳槽位与 USB_5V 间距 0 / 4.6 mil），记录为已知项，打样前人工确认；
- DFM 自动预检在 CLI 无界面会话不可用（`NOT_PRIVATE`），需人工复核；
- 高速/射频/高压仅做规则审计，不自动判定合规。

## 开发记录

仓库按赛事要求保留从立项起的连续提交。每个功能点对应独立 commit，提交信息格式：`feat:` / `fix:` / `docs:` / `test:`。
