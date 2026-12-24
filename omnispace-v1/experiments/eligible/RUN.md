# 重跑等次数比较

本目录的 [协议](README.md) 在实现前固定。对比使用 [D2](../d2/README.md) 的五套冻结策略参数与新的模拟事件。只需要当前仓库，不能向设备或成员发消息。

在主仓的 `omnispace-v1` 下使用 Python 3.12，正式与试跑各用一个未使用的目录。

```bash
python3 -m venv .venv-eligible
source .venv-eligible/bin/activate
python -m pip install numpy==2.3.5 scipy==1.18.1 scikit-learn==1.8.0 threadpoolctl==3.8.0
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python -m unittest -v experiments.test_eligible
python -m experiments.eligible all --pilot --out runs/eligible-small
python -m experiments.eligible seal --out runs/eligible
python -m experiments.eligible plan --out runs/eligible
python -m experiments.eligible estimate --out runs/eligible
python -m experiments.eligible reveal --out runs/eligible
python -m experiments.eligible verify --out runs/eligible
```

中断后可从未完成的步骤续跑。`verify` 只核对文件和阶段指纹。要独立复算，请用 `python -m experiments.eligible all --out runs/eligible-again`，再对比 `diff -qr runs/eligible runs/eligible-again`。新旧目录必须使用相同代码和依赖版本。不同硬件可能出现浮点尾差。

- `version.json` 固定协议、源文件、五套权重的哈希与环境。每个步骤以 `locked-阶段名.json` 记录输入输出对应关系。`stream.npz` 仅有合格输入、抽签、时间、分组和拦截码。每个人结束后只填充 -1。`choices.npz` 在开封结果之前保存两套选择与共享预测。`log.npz` 是每个机会实际抽中的动作和结果。`hidden.npz` 只供最后的仿真核验。四个文件在各批次各组的子目录内。
- `observed.json` 是单分支估计。`calendar` 表示日历前四次复查。`eligible` 表示一直等到第四次通过复查。`by_four` 使用合格计数的同一规则，但只结算到第四次日历复查，不能在事后替换已经放弃的机会。一个人的两种决策若恰好选中同一时刻，对应同一条日志。`decision.json` 的三个判据只看 new 组的 eligible 结果，不产生控制授权。
- 各方式的 `arms.linear.vs_agent.effect` 以每位入组成员取暖时间减少量为单位，单位为分钟。`complaints` 以每人明确报告被打扰的次数计，`ceiling` 再把已送达未评价的次数计入上端。两者的差值各自比较同一口径。另有 `contrast.missing_range` 使用两端交叉相减并抵消相同机会，估计所有未评价可能值下两策略真实打扰率差的范围。沉默没有被训练成负标签。
- `simulation.json` 属于另行打开的模拟器留底。`truth` 与 `vs_agent` 包含全体入组成员。`unwelcome` 需要模拟送达且不欢迎。`missed` 以整个窗口内所有达到预设标准却未被选中的机会计数，一人可能有多个。`rare` 是来客子样本。日历口径与合格口径可见机会数不同，不能直接用漏报总数判断优劣。每组的观测期与计数方式都需一并报告。
