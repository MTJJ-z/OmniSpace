# 两小时仍在取暖的独立实验

主实验在新家庭里遇到 31 个正例，按 0.5 判断时全部漏掉。这次复验使用独立的种子和额度，未读取原实验的最终输入。只做合成研究，不能把“可能还在开”解释为家人想关机或值得提醒。

## 从空目录复验

在 `omnispace-v1` 目录运行。只需 CPU。可先用 `python -m experiments.rare all --root runs/rare-check --pilot` 检查两批独立的小样本。使用 [自包含笔记本](../../notebooks/OmniSpace-rare.ipynb) 也可从头训练，不必上传仓库或个人数据。

```sh
python -m venv .ml-rare
. .ml-rare/bin/activate
python -m pip install -r experiments/twins-requirements.txt scipy==1.18.1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m unittest -v experiments.test_rare
python -m experiments.rare dev --root runs/rare-new
python -m experiments.rare lock --root runs/rare-new
python -m experiments.rare evaluate --root runs/rare-new
python -m experiments.rare verify --root runs/rare-new
python -m tools.freeze_rare --root runs/rare-new --out runs/rare-export
```

也可用 `python -m experiments.rare all --root runs/rare-another` 一次完成。每次复验用新目录。首次开封后禁止在该目录重做选择或评估，`verify` 只查来源、开发数据和报告。校验值用于发现误改。模型运行耗时会变，因此包含成本的锁定文件摘要也会变。比较复验结果时核对 `results.json` 的内容。

## 事先固定的比较

- 沿用 [合成时序协议](../README.md) 的发生过程和时间切分，重新生成五批家庭。每批 640 户用于训练和后续日期检验。另有两组各 224 户分别用于跨家庭验证和测试。训练、校准按时间顺序进行。种子见 `domains.py`。各批重新拟合，上一批权重不传给下一批。
- 输入只含已知观测与当时的分支。分路径模型用未来是否曾重开作辅助监督，预测时按估计的重开概率合并两种路径。不同模型的输入维度和成本保留在报告与代码中。树方法都使用 56 轮，分路径树拆成 18、19、19 轮。线性模型使用同一正则化系数。未使用未来答案计算门槛。
- 一种评估按 0.5 分类。另一种对每户每个完整七晚区间抽取一次离线复核。用校准段分数估算等待价值，递推式为 `V(0) = 0`，`V(n+1) = mean(max(p, V(n)))`。名额还在且分数达到剩余晚数对应的门槛就使用，否则等待。最后一晚必须使用。这是假设不同夜晚独立同分布的简化策略，不能直接用来决定是否打扰家人。
- 每次复核都记成本。复核命中率以所有已用名额为分母，精确率只看答案可核实的名额。漏报是未命中的全部已知正例。报告先在各批内计算比率，再按批平均。界面分解次数时显示合计数及其比率，和批均比率可能稍有不同。
- 同户与新户验证等权，先保留 Brier 距最低值不超过 0.00035 的候选，再按复核命中率择优。此容差是实验选择，没有家庭侧依据。配对区间按批次和整户重采样 2,000 次，未作多重比较校正。只有五批，跨家庭结果不代表跨生成机制或实物效果。
- 网页展示所有批次的汇总。带到个人回放时固定用第一批参数，只读本会话当前成员可见的片段，开播后的编辑不会改写开播记录。界面不会调用任何提醒或设备接口，故事本身没有完整两小时答案，无法当成新评估样本。
