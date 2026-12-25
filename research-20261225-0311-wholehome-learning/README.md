# 全屋采样与单设备学习

先读 [15 条数据能学到什么](RESULTS.md)。本目录是一套独立的合成实验。它从家庭传感读数和手动指令中学习，在用户批准后才在模拟器中执行卧室空调规则。没有接入 Home Assistant、真实家庭、设备或外部推理服务。

| 想做的事 | 入口 |
|---|---|
| 直接核对实验数字 | [结果表](evidence/measurements/)与[检查清单](evidence/measurements/manifest.json)，检出仓库即可查看 |
| 逐户看全屋采样和批准过程 | 本机运行产物 [完整版](runs/explorer/index.html)，须保留同级 `data` 目录 |
| 在别处打开一份网页 | [便携版](runs/explorer/portable.html)，保留全部汇总，年度、盲测各内置 3 户 |
| 对照原始采样、系统看到的值及用户决定 | [H0484 的 5 天](runs/year/extracts/H0484/statistics/2c483135d2/) |
| 检查实验范围 | [首次盲测](configs/holdout.json)和[独立家庭复验](replication/protocol.json) |

`runs/`、`.weights/` 和 `.venv/` 只保存在运行机器上。Git 记录源码、锁定配置和汇总证据。HTML 使用本地文件，在支持 `DecompressionStream` 的现代浏览器中直接打开。网页中的模拟真值需单独显示，学习接口不会读取它。研究中的 `oracle` 仅作单独标记的诊断对照。

## 在 Windows 上复现

从本目录运行 PowerShell。只校验仓库内结果表时，用系统 Python 3.13 执行 `py -3.13 -m homelearn.reports.archive check` 即可，无需模型或数据文件。

### 不下载权重的小规模演示

```powershell
py -3.13 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -e .
& $py -m homelearn.reproduce demo --workers 2
```

12 户各跑 365 天。会生成采样、提取有效机会、核对标签、比较统计方法和传统模型、验证推送与采用，并写出 [版本库](runs/demo/loops/statistics/registry.sqlite)。这条命令检查整个流程是否畅通。正式比较看年度、盲测和两组复验。

### 固定环境、真实 TabPFN 和全量实验

```powershell
& $py -m pip install -r requirements-win-py313.txt
& $py -m pip check
& $py -m homelearn.reproduce preflight
& $py -m homelearn.models.weights
& $py -m pytest
& $py -m homelearn.reproduce demo --with-tabpfn --workers 1
& $py -m homelearn.reproduce all --workers 3
& $py -m homelearn.view.qa
& $py -m homelearn.reports.archive package
& $py -m homelearn.reports.archive verify-zip
```

- 本次环境为 Windows 11、Python 3.13.13、CPU。依赖见[版本清单](requirements-win-py313.txt)。全量运行需预留数小时和磁盘空间，建议至少留出 25 GB。本地浏览器检查另需 Chrome，安装了 Edge 时可用 `--browser msedge`。
- 权重命令首次联网获取 [TabPFN v2 分类](https://huggingface.co/Prior-Labs/TabPFN-v2-clf)与[回归](https://huggingface.co/Prior-Labs/TabPFN-v2-reg)检查点。[来源、提交号和 SHA-256](homelearn/models/weights.py)固定。预测本身离线运行。若只有基本依赖和 pytest，可执行 `& $py -m pytest -m "not weights"`。
- `all` 可依次拆成 `primary`、`additional`、`render`、`verify`。中断后用同一命令继续。已完成分户先校验再复用。`preflight` 先检查三份历史锁和检出字节。改实验请另起一份工作目录和新的试验名，保留原协议和已完成的盲测。
- `verify` 从源文件和逐户结果重算并核验。`archive package` 导出本机 `runs/OmniSpace-15.zip`，内含源码、测试、便携网页、示例、结果表、协议及校验清单。解压后从 `runs/explorer/portable.html` 打开，分组汇总在 `reports/`。完整逐户原始数据、全量网页数据包、解释器和权重保留在运行机器上。`archive collect` 只生成 `runs/measurements/`。仅在主动更新仓库证据时才运行 `archive record`。耗时与本地 Git 版本会随机器和检出变化。

### 只看某户的原始数据

```powershell
& $py -m homelearn.reports.example --cohort year --home H0484 --plan statistics --days 27 55 244 245 261
```

天数从 1 开始。`baseline_readings.csv` 是无自动化时的原始采样，`baseline_at_decision.csv` 是同一组数据按采样与到达时间还原的决策快照，`simulated_response.csv` 单列执行后重算的温度和功率。`proposal_evidence.csv` 的权重是时间衰减前的基础权重。查看其他家庭时，用 `--cohort blind`、`--home H0001` 等替换相应参数。

### 换一次用户选择

在“方案记录”中切换三种回答，或运行下列命令，对某个实际出现过更新提案的日期生成分支。

```powershell
& $py -m homelearn.reports.branches year --home H0484 --day 244
```

输出在 `runs/year/exploratory/custom/H0484/244/`。程序重放此前的同一段历史，仅替换这一天的答复，随后继续用原来的住户模型。它会检查分支前动作完全相同，并要求选回原答复时整年轨迹与原实验一致。

### 单独复查大模型的特征提议

正式复现直接使用[已冻结的特征方案](configs/recipes.json)。生成特征的 100 户试验组与年度、盲测、复验分开。要重新生成提议，在独立副本中先准备好 `pilot` 数据，再运行下列命令。下载 [Qwen3-1.7B Q8_0](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF) 和 [llama.cpp CPU](https://github.com/ggml-org/llama.cpp/releases/tag/b13710) 需要网络，模型运行在本机。

```powershell
& $py -m homelearn.generate pilot
& $py -m homelearn.prepare pilot
& $py -m homelearn.agent.assets
& $py -m homelearn.agent.discover
& $py -m homelearn.agent.novel
```

核对 `runs/agent/transcripts/` 下的结构化输入和提议。`homelearn.agent.export` 会写入 `configs/recipes.json`，只在准备新协议的副本上执行。原机打包可追加 `--include-agent`，它会核对提议与冻结配置的对应关系。

## 插拔边界

| 要调整的部分 | 先看这里 |
|---|---|
| 虚拟家庭、住户偏好、设备与采样故障 | [模拟世界](homelearn/world/)、[采集](homelearn/ingest.py)、[公开数据入口](homelearn/storage.py) |
| 决策时能看见什么、哪些天可作标签 | [双时间检查](homelearn/observations.py)、[时序标签](homelearn/labels.py)、[数据核验](homelearn/audit.py) |
| 大模型提议、特征计算和表达式范围 | [字段表](homelearn/features/catalog.py)、[受限表达式](homelearn/features/formula.py)、[独立筛选](homelearn/agent/discover.py) |
| 更换预测模型或时间窗口 | [预测器契约](homelearn/contracts.py)、[注册入口](homelearn/models/registry.py)、[窗口与采样](homelearn/studies/windows.py) |
| 方案、置信度和用户选择 | [方案接口与门槛](homelearn/service/types.py)、[证据](homelearn/service/evidence.py)、[版本状态机](homelearn/service/engine.py) |
| 独立核验与查看结果 | [模拟反馈](homelearn/sandbox/)、[逐项复算](homelearn/reports/integrity.py)、[离线回放](homelearn/view/) |

待办保留单设备方案与一系列关联操作的对照。本轮的采样范围覆盖全屋，获批规则只控制一台卧室空调。
