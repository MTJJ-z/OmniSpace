# 只问一次，何时问

上轮两种策略的提问次数相同，触达的家庭、日期和剩余观察时长不同。本轮控制参与者和反馈窗口。全部为新生成的合成数据，不会发出真实询问、提醒或设备指令。可用[自包含笔记本](../../notebooks/OmniSpace-asking.ipynb) 在空目录独立复现。

## 复跑

在 `omnispace-v1` 下使用 Python 3.12 和 CPU。参考环境是 CPython 3.12.14。正式复验要用新的输出目录。想先做流程检查，可以运行 `python -m experiments.asking all --root runs/ask-small --pilot`，两组试跑种子与正式实验不同。

```sh
python -m venv .ml-ask
. .ml-ask/bin/activate
python -m pip install -r experiments/twins-requirements.txt scipy==1.18.1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python -m unittest -v experiments.test_asking experiments.test_asking_protocol
python -m experiments.asking dev --root runs/asking-local
python -m experiments.asking lock --root runs/asking-local
python -m experiments.asking plan --root runs/asking-local
python -m experiments.asking evaluate --root runs/asking-local
python -m experiments.asking verify --root runs/asking-local
```

`all` 可按顺序执行。进程中断后用同一版本的 `all` 续跑，已有文件只允许逐字节相同。`verify` 从已存统计和配对结果重算汇总，不打开最终输入与答复。跨机器比较 `scores/summary.json` 和 `selection.json` 内的 `selection`。计时由实际运行产生，因此包含计时文件的校验值会变化。校验可发现误改，目录所有者仍可重写文件。

## 解读边界

- 每批独立生成 2,560 户拟合、1,024 户校准和 768 户估计等待价值。每户两人。每位成员的过去七晚至少有两次本人手动折返，行为无法直接证明忘关。仅使用一次随机接触的结果训练，等待价值只用独立上下文。观察到的 72 小时确认事件可计数，未回复没有意愿、时机或打扰标签。
- 分别在更晚的日期与新家庭验证和评估。相同家庭的三次观察期相隔 140 天，超过本轮记忆期限。个人设置、询问、预算和撤销按副本隔离。四类后续评价单独生成，允许与个人设置冲突。
- 主要比较在第 1、4、7 天有约定机会的成员中进行。每个候选只在自己的模拟副本消耗一次机会，按本人确认且 72 小时后仍适用的设置计分。只表达“不要提醒”也计一次有效确认，目标仍可未知。确认当天所在周结束时的统计用于检查截断偏差。开放队列中允许零次，单独报告。
- `dev/summary.json` 的同户后续日期和新家庭等权。相对首次询问，若任一组明确负评率增幅超过 1 个百分点或已确认遗漏的漏报率增幅超过 2 个百分点，则不选。确认率相差不超过 0.3 个百分点时按预定顺序选择。三个意愿维度各自按验证 Brier 选择，相差不超过 0.0005 优先保留较简单的方法。所有门槛都是实验设置。
- `selection.json` 写入后才允许读取最终阶段的早期随机记录与评估上下文。`commitments.json` 核定所有候选的逐人选择和回退检查，之后才能合并最终答复。回退使用以前的随机记录，以已知的三分之一抽样概率加权，按家庭计算标准误。收益单侧下界、明确负评点估计、匹配数门槛见 [guard.py](guard.py)。只有过去已经显露的变化才有机会被识别。
- `scores/summary.json` 的 `household_95` 是固定五批数据、各批内整户配对重抽样 2,000 次的区间。`seed_t_95` 对五个独立批次的差异计算 t 区间。仅五次，不能保证覆盖其他生成机制。预测率的统计用共同随机机会，概率 0.5 的分类只用于度量，报告 Brier、十箱校准误差、误报和漏报。主动选时按等待价值执行。单次纯 Python 耗时在 `dev/<seed>/cost.json`，不含网络或界面。
- 已送达但未评价的接触，打扰情况未知。下界只含明确负评，上界把所有已送达但未评价都计作打扰。后续评价属于合成表态，尚无实物效果证据。只有本人明确保存、仍然适用、时机到达且现场允许才形成影子建议。预测头没有任何授权能力。
