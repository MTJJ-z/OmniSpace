# 从同一家人的生活合成全屋报文

[主要发现和未通过项](RESULTS.md) · [五晚样例](evidence/temperature_examples.csv) · [按设备检查收件](evidence/channels.csv) · [按家庭重排晚间记录](evidence/calendar.csv)

先模拟每个成员在家的一年，再计算设备运行、邻室环境变化和网关能收到的消息。研究只检验合成数据的时序与可观测性。没有采集真实住户数据、接入家庭网关、下发控制、训练模型或设定方案推送阈值。

## 先看两户

在仓库中保留同级的 [0311](../research-20261225-0311-wholehome-learning/) 和 [0648](../research-20261225-0648-household-realism/) 目录。用 PowerShell 进入本目录。测试环境为 Windows 11 x64、CPython 3.13.13。

```powershell
py -3.13 -m venv .venv
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m pip install -r requirements.txt
& $py -B -m familytrace.reproduce verify
& $py -B -m view.nights
```

打开 `runs/five-nights.html`，先看网关，再切到“核对模拟真值”。下半页可以改变连续晚数，比较互换晚间记录后还剩多少户、多少段日期。页面由已提交的表生成，离线可用。它含有模拟操作人，只用于审计。

## 数据边界

以最新 Z 组为例，单户可观测输入只有 `runs/variation/public/study/Z0030/` 下的两个文件。每户的安装清单独立，跨户按通道名对齐。这里的 `public` 表示模拟网关可见，文件仅在本机。

| 文件 | 读法 |
| --- | --- |
| `channels.json` | 数组下标从 0 开始，元素仅含通道名 `name` 和单位 `unit`。缺少该项表示这户没有这条通道。 |
| `packets.parquet` | 每行一条到达的消息。`received_s` 是从这户实验开始计的收件秒数，`channel` 指向清单，`device_s` 是设备时钟，`value` 是读数。按收件顺序回放。 |

同一时刻可能有多条消息。没有收到新消息时，记录最后一次读数的年龄并允许未知。旧消息、掉线或跨通道晚到都可能改变判断。[字段与排序检查](familytrace/contract.py) · [只用收件的晚间提取](familytrace/observer.py)

**用于核对的材料必须分开。** 排除各组的 `private/`、`runs/diagnostics/`、`observation_audit/`、`pre_start/`、所有 HTML、`evidence/` 和用于生成的配置与种子。它们可以直接或间接揭示人、活动、反例和未来。保留 0648 的 H7001–H7512 隔离。此次实验没有读取或使用这些保留户。

## 复现实验

| 正式组 | 合成家庭 × 365 天 | 外部可见报文目录，相对 `runs/` | 对照 |
| --- | ---: | --- | --- |
| H | 231 | `public/paired/` | [与 0648 配对](protocol.json)，相同家庭和室外输入 |
| R | 128 | `public/replication/` | 同一协议，新种子 |
| X | 192 | `followup/public/check/` | [补餐、烹饪中断与家庭用机差异](followup.json) |
| W | 128 | 只做用水诊断 | [连续出水、暂停、流量](water.json) |
| Y | 160 | `integrated_by_person/public/audit/` | [备餐、攒衣、洗澡交接与插座断电](integrated.json) |
| Z | 192 | `variation/public/study/` | [用餐延迟、家务选择与多人调温](variation.json) |

正式组共 1,031 个年度家庭，376,315 户日。五组导出 903 户、329,595 户日、626,016,713 条报文。每户只导出最终实验条件下的观测。对照条件、开发组 D/K/J/P、[早期中断的 148 户](evidence/incomplete.json)都不重复计数。旧的 `runs/integrated/` 是失败留档，Y 组使用表中的更正目录。

```powershell
& $py -B -m familytrace.reproduce rebuild --list
& $py -B -m familytrace.reproduce rebuild --workers 4
```

[复现入口](familytrace/reproduce.py)按依赖顺序运行。默认 1 个进程，最多 4 个并发任务。完整重建需要数 GB 本机空间。首次在 `runs/rebuilt/` 下准备独立副本，只复制源文件、配置、冻结凭据、失败凭据和上游汇总基准，无需已有报文。中途停止后可用相同命令续跑。若输入变化，换用干净的仓库副本，避免与旧结果混用。

- `verify` 核对当前目录的源文件指纹、各组汇总关系、表摘要并运行测试。只持有仓库文件也能执行。
- `packets` 在此基础上逐户核对 9 个运行分区的原始产物，需在持有完整 `runs/` 的研究目录中执行。
- `rebuild` 完成生成和上述检查后逐文件比对新旧证据。仅对两份汇总中的运行环境字段作例外处理，兼容文本换行差异。原研究目录的证据保持不变。

## 查看 12 段生活回放

本机已有完整产物时在对应研究目录执行以下命令。新重建的结果位于 `runs/rebuilt/research-20261225-0727-family-traces/`。浏览器依赖仅用于构建和检查界面。生成后的页面不联网。

```powershell
npm install --prefix runs/chart --no-save --no-audit --no-fund esbuild@0.25.12 d3-scale@4.0.3 d3-shape@3.2.1
node view/build.mjs
& $py -B -m view.nights
```

`runs/replay.html` 可逐分钟回放门口、厨房、浴室、客厅和卧室的片段。切换到“仅看网关”后观察静默、延迟和读数过期。可选的 [回放检查](view/check.py)与[五晚检查](view/check_nights.py)需要 Chrome 及 Python Playwright。

## 从哪里替换模块

| 改动目标 | 入口 | 需要保持的边界 |
| --- | --- | --- |
| 家庭日程、分工与中断 | [生活轨迹](familytrace/life.py)、[饮食](familytrace/dining.py)、[家务](familytrace/housework.py)、[洗澡交接](familytrace/handover.py) | 连续时间、房间连通、同一人的活动互斥 |
| 电器阶段、热湿与颗粒物 | [负荷](familytrace/devices.py)、[房屋](familytrace/building.py)、[调温反馈](familytrace/reconsider.py) | 同一条轨迹驱动负荷和环境，停机后允许残余影响 |
| 实际装机与采样 | [传感器](familytrace/sensors.py)、[断电](familytrace/exposure.py)、[导出](familytrace/contract.py) | 不导出住户身份、活动标签、准确人数或未来读数 |
| 事后检验 | [开机与调温](familytrace/receiptcheck.py)、[环境](familytrace/environment.py)、[重排](familytrace/calendarcheck.py) | 先用可见消息确定候选，再用模拟记录核对 |

现有冻结文件保护已报告的实验。变更生成行为时另设协议和输出目录，保留原对照。
