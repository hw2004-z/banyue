# EDA 设计参考资料

由板跃 Agent 项目维护，存放评审与设计过程中参考的官方资料。

## 立创EDA 官方 Wiki

### 差分信号与差分对布线
- 链接: https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/difference-pairs.html
- 页面更新: 2026-11-24
- 要点:
  1. 差分信号: 两根线传输振幅相等、相位相反的信号, 接收端取差值, 抗共模干扰、EMI 低、适合高速 (USB/HDMI/PCIe)。
  2. 命名: 差分对通常用 `+ / -`、`P / N` 标识, 布线引擎据此识别。
  3. 布局: 差分信号优先保证路径顺畅、尽量短; 匹配/上拉电阻对称摆放, 封装不大于 0603。
  4. 换层: 非必要不换层; 必须换层时在换层附近加回流地过孔。
  5. 差分对内部不得穿插其它走线。
  6. 等长: 同组差分对内长度误差一般不超过 ±5 mil; 间距满足 3W (3 倍线宽), 与平面距离小于 2H (2 倍间距); 在失长端/失长弯折处做等长补偿。

### 相关页面
- 特性阻抗: https://wiki.lceda.cn/zh-hans/design-production/pcb-design/knowledge-point/characteristic-impedance.html

## 已知问题记录（VEST-MB v0.1）

记录时间: 2026-12-08

### DRC 遗留项: Slot Region to Track ×2（已接受）
- 位置: J1（USB-C, TYPE-C-31-M-12）的两个金属化外壳定位槽, 槽心约 x=470.8 mil, y=-277.8 / -506.1 mil。
- 现象: USB_5V 两条引出线到槽位距离为 0 mil 与 4.6 mil, 要求 ≥6.5 mil。
- 影响: 电气连接与 Gerber 输出正常; 仅为外壳槽位与电源走线的间距提示, 不涉及网络错误。
- 处置: 本版接受为已知项。打样前人工确认; 若需彻底消除, 方案为把 J1 移到板右侧并旋转 90°（焊盘朝板内, 槽位落在连接器外侧）后重排。
- 备注: 已尝试的方案均不可取——J1 上移触发板边越界; 下移压 R1/R2; 全局 12 mil 间距导致 9 条网络未布通; 顶层/内层手工绕行与 GND、CC、3V3、EN、PROG 走线重叠。

### DFM 预检
- 当前 CLI 会话 `pcb_Dfm.getDfmAvailability()` 返回 `available:false, reason:NOT_PRIVATE`。
- 结论: 该版本不支持 DFM 自动预检, 打样前需在私有实例或人工按 6.5 mil 间距/0.2 mm 钻孔/0.15 mm 线宽复核。

### 当前制造数据
- Gerber: 2 层 + 丝印/阻焊/钢网/板框 + PTH/NPTH/过孔钻孔 + 飞针测试文件
- BOM、坐标文件、网表、工程信息均已导出至 `build/vest_mb/fab/`

## 本项目应用说明
- VEST-MB 当前版本无高速差分接口, 上述规则作为后续带 USB 高速/射频版本的约束模板储备。
- 约束模板落地位置: `src/banyue` 的设计规则与冻结项校验。
