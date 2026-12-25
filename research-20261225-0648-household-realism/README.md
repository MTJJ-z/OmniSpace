# 合成家庭的真实性检验

研究主动感知中的一个窄问题。保留全屋采样，每晚只考察住户 P1 首次入卧后 30 分钟内会不会主动打开卧室空调，以及会选择什么模式和温度。所有家庭均为合成，未接入 Home Assistant、住户或真实设备。没有生成自动执行、授权或拒绝标签。

[研究结果](RESULTS.md) · [公开参照与适用范围](REFERENCES.md) · [实验协议](protocol.json) · [证据清单](evidence/manifest.json) · [本机离线交互图](runs/curves.html)

**适合用作压力测试。** 新版更接近公开实测的日内运行曲线，但低估持续炎热和晚间运行，冬季卧室温度偏差仍大。没有公开参照能直接验证“同一人连续 5 天入卧后开机”的真实比例。本研究不设产品阈值。

## 给算法实验的交接

[READY.json](runs/bridge/READY.json) 已发布 `household-realism-v1`。取清单目录下 `test/examples/H*.parquet`，H7001–H7512，512 户 × 365 日，共 186,880 行。每户 76 列，兼容原 `runs/year/examples`。家庭种子隔离，生成期间只做契约、结构与文件校验，本研究未用该批家庭调参、选择模型或评估真实性。参数与种子可查，隔离靠实验流程。先固定算法，再在每户内按时间回放。

```python
from pathlib import Path
import json
import pandas as pd

base = Path("runs/bridge")
meta = json.loads((base / "READY.json").read_text(encoding="utf-8"))
paths = sorted(base.glob(meta["glob"]))
assert len(paths) == meta["homes"]
person = pd.read_parquet(paths[0]).sort_values("day")
before = person[meta["before"]]
after = person[["day", *meta["after"]]]
for row in before.loc[before.eligibility == "eligible"].itertuples():
    ready = (after.start_ready >= 0) & (after.start_ready < row.tick)
    history = after.loc[ready, ["day", "start", "mode", "setpoint"]]
    features = {k: getattr(row, k) for k in meta["features"]}
    # 在这里用当前特征和已结算的历史作预测。当前结果留给离线评分。
```

- `day` 从 0 开始，各户起始季节可以不同。`tick` 为该户从起点起的绝对 10 分钟格，每天 144 格。每天保留一行，16:30–20:40 含两端，最多一次及时可见的首次入卧。没有及时事件时 `tick=-1`。先前状态不清等情况用 `eligibility` 排除，不补造第二次机会。
- 只有 `features` 指定的 64 列是当次候选特征。`indoor` 是决策时可见的卧室温度。其余决策前列为 `day`、`tick` 和筛选机会的 `eligibility`。当次 `label_status` 等 9 个结果字段全部隔离。输入时不能先用“标签已知”筛选当前机会。
- `start=1` 表示 `(tick, tick+3]` 内有可确认的 P1 自然开机。`mode=0` 制冷、`1` 制热，`setpoint` 为 16–30°C。确认未开记 `start=0`，无模式、设温。缺日志、其他人干预或没有机会等记空，不能填零。全屋设备原始模式编码与决策标签不同。
- 开机、模式和设温按 `0 <= start_ready < 查询 tick` 使用，正常结算在 `tick+7`。`duration`、`reach` 为分钟，须另等 `end_ready` 并检查可用性。保留原观察上限，长时运行可能右删失。具体判定直接复用 [labels.py](../research-20261225-0311-wholehome-learning/homelearn/labels.py)。
- 需要先开发或调试读入时，使用 [231 户新版分析集](runs/evaluation/revised/examples)，与留出集分开。另有 H0005、H0007、H0013 的 [全屋采样](runs/evaluation/revised/public/signals)、[操作事件](runs/evaluation/revised/public/events)、[决策前](runs/evaluation/revised/before)和[事后](runs/evaluation/revised/after)文件。`sealed/` 里的无噪声标签、偏好和日统计仅供模拟诊断。留出集不导出这些文件。

## 复现

从本目录在 PowerShell 运行。原研究 [README](../research-20261225-0311-wholehome-learning/README.md) 和 [RESULTS](../research-20261225-0311-wholehome-learning/RESULTS.md) 对应 `4893e81`。本目录只读其源程序、配置、现有环境及可选的原逐户表。`runs/` 为本机可再生输出，不提交原始采样、测试集、图表依赖或外部缓存。Git 中的 14 张 CSV 与程序摘要可独立校验。

```powershell
$py = '../research-20261225-0311-wholehome-learning/.venv/Scripts/python.exe'
& $py -B -m realism.report verify
& $py -B -m realism.bridge --workers 4
& $py -B -m realism.bridge --verify
```

若无上述 Python 环境，使用 Python 3.13 在本目录建立独立环境，后续命令使用新的 `$py`。

```powershell
py -3.13 -m venv runs/venv
$py = 'runs/venv/Scripts/python.exe'
& $py -B -m pip install --no-cache-dir numpy==2.2.6 pandas==2.2.3 scipy==1.15.3 pyarrow==27.0.0 psutil==7.2.2 duckdb==2.0.1 pytest==9.2.0
```

完整实验可以独立于留出集运行。只有 `weather_check --download` 在缺缓存时读取 NOAA 的三个公开站点文件。也可事先把[站点原文件](REFERENCES.md)放在 `runs/ghcn/`，省略 `--download`。

```powershell
& $py -B -m realism.evaluate --workers 4
& $py -B -m realism.hourly --workers 4
& $py -B -m realism.extract --workers 4
& $py -B -m realism.weather_check --download
& $py -B -m realism.replication --workers 5
& $py -B -m realism.report compare
& $py -B -m pytest --basetemp runs/pytest-repro
```

`compare` 从分户统计重建 `runs/reports/` 并逐表核对。`bridge` 遇到已有发布清单只校验，不覆盖。原逐户表若存在，原版重跑须与其完全一致。没有本机配对实验文件时，独立 SQL 重算的两个用例会跳过。

可选图形工具只读取汇总表。构建需要 Node.js，界面复核使用 Playwright 1.66.1 和已安装的 Chrome，可直接打开生成的 `runs/curves.html` 离线查看。

```powershell
npm.cmd install --prefix runs/chart --cache runs/nodecache --no-audit --no-fund --ignore-scripts --fetch-retries=0 --save-exact react@19.2.3 react-dom@19.2.3 recharts@3.8.1 esbuild@0.25.12
node curves/build.mjs
& $py -B curves/check.py
```

## 更换生成机制

[world.generate](realism/world.py) 返回完整信号、人工事件和独立潜变量。可分别更换[活动序列](realism/activities.py)、[气候与热响应](realism/climate.py)和空调行为，不需改动原研究。[采集及标签边界](realism/sampling.py)只将可见数据包送入原特征与标签流程。[连续窗口和未来评分](realism/behavior.py)只读逐日决策表。[独立参照](realism/benchmarks.py)另读群体诊断统计。

本次结果对应固定版本。变更生成机制后使用新的研究版本和输出位置，保留已发布样本与原检查记录。
