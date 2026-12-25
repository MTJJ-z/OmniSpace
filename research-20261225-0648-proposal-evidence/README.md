# 从第一次操作到第一次询问

在全屋合成采样上，研究如何提出、验证并询问一条卧室空调规则。所有运行均离线。没有使用私人家庭数据、真实设备、付费推理或外部上传。本文是研究原型，未改动产品、原研究或共享页面。

| 目的 | 入口 |
|---|---|
| 选算法、看失败和适用边界 | [结论与实测](RESULTS.md) |
| 对照第 5 天成功与误提的两户 | [逐日回放](replay.html)，直接在浏览器打开，保留旁边的 `evidence/traces.js` |
| 检查候选、证据、置信度与询问是怎样分开的 | [设计、文献和假设](METHODS.md) |
| 检查分组、门槛和锁定范围 | [协议](protocol.json) · [代码指纹](evidence/freeze.json) · [系数与选点](evidence/model.json) |
| 复核数字 | [结果表](evidence/tables/) · [来源、校验摘要和环境](evidence/measurements.json) |

## 只看仓库内结果

在本目录用 PowerShell 运行。使用相邻[原研究](../research-20261225-0311-wholehome-learning/README.md)的 Python 3.13 环境，`-B` 避免写入其缓存。基础依赖沿用原研究的 [pyproject.toml](../research-20261225-0311-wholehome-learning/pyproject.toml)，检查环境为 Windows 11、Python 3.13.13、CPU。无需模型权重。检出后可以在自己的独立环境安装相同版本，包入口会把相邻的原研究源码加入导入路径。

```powershell
$old = '..\research-20261225-0311-wholehome-learning'
$py = "$old\.venv\Scripts\python.exe"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
& $py -B -m proposal.archive
& $py -B -m pytest
& $py -B -m ruff check .
& $py -B -m ruff format --check .
# 可选，使用已安装的 Chrome 与 Playwright，网络关闭
& $py -B -m proposal.page_check
```

`archive` 校验锁定代码、模型、汇总文件和关键分母。`pytest` 使用构造样例，不需要原运行产物。浏览器检查覆盖 1240、390 和 320 像素宽度，验证切户、前后一天、键盘、刷新恢复和横向溢出。[回放生成器](proposal/traces.py)只读自然标签。页面为案例展示，选户有意同时包含成功和失败。

## 重评一个外部合成 examples 目录

```powershell
$external = '..\research-20261225-0648-household-realism\runs\bridge\test\examples'
& $py -B -m proposal.evaluate $external --name external-check --offsets 0 180
```

每户一个 `H*.parquet`，从第 0 天开始每天一行。必需字段为 `day tick indoor start_ready start mode setpoint`。缺失机制、时钟和可用时点须与[原标签器](../research-20261225-0311-wholehome-learning/homelearn/labels.py)一致。提供 `eligibility` 和 `label_status` 时使用原状态。只有最小字段时，输入方须先把不可用标签留空，保证有温度和入室时间即为有效快照。可选全屋字段见[白名单](proposal/panel.py)，缺失不会让附加条件成立。制热为 1，制冷为 0。标签成熟时间为 `tick + 7`，当日结束才更新。已知开机但目标不全可单列评分，跳过完整指令验证。外部接口不读取住户意愿、授权或模拟真值。

`--offsets` 指从哪些零基天数冷启动。默认只跑 0，至少需 180 天。`0 180` 需 360 天。较短数据可显式缩短 `--window` 至 1–120 天，另需保留 60 天随访，比较时注明窗口差异。结果写入 `runs/<name>/`。`offers.csv` 包含每户每种方法的一行，未提案也保留。`origin`、`day`、`born` 都从 1 计数，实际提案日为 `origin + day - 1`。`first` 是后续第一次可评分触发是否命中。`summary.csv` 的 `one` 与 `cap` 分别为每户一次、再限制最多 40% 家庭。已用 `--name bridge` 跑通 512 户保留集。

## 重跑完整实验

要求原机已有年度组、两批复验的 `examples`、原年度统计方案的 `households.csv` 及复验组的模拟器数据。另需兄弟研究的 [READY 清单](../research-20261225-0648-household-realism/runs/bridge/READY.json)。原始运行产物未进 Git。各组命令独立，缺少外部组时可先跑原组和压力测试。已有记录在 `evidence/`，常规重跑只写本目录 `runs/`。

```powershell
& $py -B -m proposal.train
& $py -B -m proposal.freeze
foreach ($g in @('repeat-standard','repeat-alternate','bridge')) {
    $examples = if ($g -eq 'bridge') { $external } else { "$old\runs\$g\examples" }
    & $py -B -m proposal.evaluate $examples --name $g --offsets 0 180
    & $py -B -m proposal.diagnostics --name $g --examples $examples
    if ($g -ne 'bridge') { & $py -B -m proposal.closed $g --size 500 }
}
& $py -B -m proposal.diagnostics
& $py -B -m proposal.verify
```

`train` 输出 `runs/fit/model.json` 和门槛扫描。已有冻结文件时，`freeze` 只检查原锁。独立评估总是使用仓库中的冻结模型。全部完成后，维护者可用 `& $py -B -m proposal.archive --record` 重新生成汇总与回放数据，这会要求拟合结果与冻结模型完全相同。改算法请在新实验路径独立锁定。

[核验脚本](proposal/verify.py)核对决策表指纹，并从 Parquet 列直接重算时间、证据数、后续命中、未开机、模式、设温误差与覆盖分母。此复算针对本次三批有开机就有设温的决策表。完整运行比对了 1,000 户旧基线的年度首次提案日和 3,000 组离线与模拟首提日期（前 120 天），复算了两个起点共 18,403 次离线提案及 105,535 个可评分后续触发。同一机会可被不同方法重复评分。

## 保持可替换

- [候选与追踪](proposal/learner.py)中的 `Generator.propose` 接受近期自然事实，返回固定 `Plan`。`Tracker.close` 每日最多推进一次，返回只含当时证据的 `Point`。
- [策略](proposal/policy.py)里的 `assess` 将证据映射到是否值得询问。增加评分器时保留 `Ask` 结构，与[离线评分](proposal/scoring.py)解耦。校准数据来自[开发分户](proposal/train.py)，不会在独立组更新参数。
- [闭环模拟](proposal/closed.py)是唯一接触合成潜在意愿的实验入口。外部决策表缺少这些信息，不能据此估算授权率。压力用例见[诊断](proposal/diagnostics.py)，配对重采样见[主分析](proposal/metrics.py)与[补充分析](proposal/uncertainty.py)。
