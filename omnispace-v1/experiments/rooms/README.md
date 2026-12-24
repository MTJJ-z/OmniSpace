# 两间浴室的取暖预测

打开[动手试](http://127.0.0.1:3000/#study/rooms)，切掉 A 功率到取暖的一条边，再恢复完整图。试把「观测条件」切到另一种回路。改成「典型状态」后，换用电路不能影响任何一个模型的输出。切到「2 小时」再核对片段 1，应显示无法核实。

这里的 16 个片段按当前可见情境挑选，使用单独的合成家庭流。每种方法只加载第一个种子的参数。一个片段上的成功或失败不代表留出组的效果。用户改过的读数只是临时假设，不能用原片段的答案打分。模型、校验记录和网页均不拥有控制权。

## 从空目录复现

[自包含笔记本](../../notebooks/OmniSpace-rooms.ipynb)内置主实验源码，可在已有依赖的本地内核顺序执行。命令行方式在 `omnispace-v1` 下执行。以下为 Linux、CPython 3.12 和 CPU 版 PyTorch。训练期间保持源码和运行环境不变。首次运行只需安装一次依赖。

```sh
python -m venv .ml
. .ml/bin/activate
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.9.1
python -m pip install -r experiments/requirements.txt
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python -m unittest discover -s experiments -t . -p 'test_rooms*.py' -v
python -m experiments.rooms all --pilot --root runs/demo-only
```

正式实验另用空目录。每个阶段成功后再运行下一步。`all` 可在同一目录校验已完成的步骤并继续。若只想检查完成的归档，用 `verify`。未完成的单个候选会重训。试跑和正式实验的目录不可互用。

```sh
python -m experiments.rooms seal     --root runs/two-rooms
python -m experiments.rooms dev      --root runs/two-rooms
python -m experiments.rooms lock     --root runs/two-rooms
python -m experiments.rooms plan     --root runs/two-rooms
python -m experiments.rooms evaluate --root runs/two-rooms
python -m experiments.rooms verify   --root runs/two-rooms
```

要从中断处继续，用 `python -m experiments.rooms all --root runs/two-rooms`。要交错计时并检查与标准库实现的一致性，在实验目录外另写结果。下面两条命令会核验同一份锁定记录，第二条还会逐项检查示例、22 种遮挡及权重。导出到新目录不会影响正在使用的参数。

```sh
python -m experiments.rooms.serving --root runs/two-rooms --out runs/two-times.json
python -m experiments.rooms.showcase --root runs/two-rooms --timings runs/two-times.json --output runs/two-gallery
```

本地服务使用[归档入口](../../omni/room_archive.py)中固定的清单摘要。`data/rooms` 只含参数、聚合评估、独立片段及其核验。训练器与服务分离，浏览器也不接受外部模型地址或本地文件路径。计时是验证集上的补测，机制和推断框架不同会显著影响逐条耗时。计时包含概率校准，不包括读取文件、编码特征、页面传输和绘制。

## 预先规定的读法

- [合成家庭](families.py)只模拟安静分支，目标为 A 浴室当前通常状态与未来 10 秒、5 分钟、30 分钟和 2 小时的开关。中途可以关停或重新开启。没有得到核验的时刻不上损失。时点概率不能解释成人的意图、提醒价值或自动化权限。
- [观测](inputs.py)按采样时刻生成，按可见性和当时绑定还原到 23 个语义通道。每个通道取 15 分钟前、8 分 30 秒前、2 分 30 秒前、此刻四帧。设备或房间变更发生在 5 分钟前。旧设备的历史值不跨绑定补入。数值、时间和缺测状态在典型任务中对两间浴室的取暖和功率全部遮住。每个视角重新建立隐状态。
- [电路](meter.py)和[配对处理](panels.py)仅更换可见证据。用电量由实际采样时的设备负载合成。相同的功率也可能来自干燥或共用插座。多回路训练按整户抽取，替换概率为 32%，不增加样本。非原始电路下的「取暖缺报，电表可读」「原回路共线」按原观测分组，不能把分组当成干预后的状态。
- [模型](net.py)用完全相同的输入通道。Entity 把通道分开，Object 按设备合并。两者都保留同一台设备的信息。成对的固定、可学习和动态关系网络使用匹配的训练参数量和更新日程。轻量基线共享记录和校准分区，计算量另报。图中传递的是统计信息，边的方向和权重不能证明因果。
- [选择](selection.py)以验证集五项 Brier 均值为准。常规和低功率共线按 65% 和 35% 合成，同户和新户、各独立种子等权。间歇供电仅作最终压力测试。无论谁优胜都保留一个可学习图做诊断。最终分数不用于重新选模。
- [遮挡](../../omni/room_graph.py)中单边屏蔽只影响一个方向，成组遮挡同时减少节点和边。每次重新归一化。全断仍保留目标本身。只检查已声明的候选组，不把多次单边结果相加。精简方案必须通过[误差、分组、漏报、规模和计时门槛](design.py)，只作影子比较。恢复完整图无需重训，换机或误差升高后应重新检查。计时受系统负载影响，不同机器可能得到不同的精简决定。
- [评分](metrics.py)报告固定 50% 阈值下的误报和漏报、十箱校准误差，以及每种子、每组约 10% 的等额复核。复核按全组预测分数分配，末位同分按比例平分，未知仍占名额。分组可以重叠。各时距的描述性统计合并样本，综合误差按种子等权。整户重采样保留所有夜晚，跨种子另报 t 区间。多项比较未经多重校正。
- [封存](ledger.py)与[评分程序](holdout.py)在打开第一个结果文件前验证所有预测的批次、来源与内容。散列校验用于发现错配和意外修改，不保证有本地写权限的人无法篡改整个目录。定时、文件摘要和运行路径无须逐字节相等，可对照笔记本导出的模型参数指纹及开发、留出概率指纹。
