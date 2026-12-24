# OmniSpace · 隔离实验

在解压后的 `OmniSpace/omnispace-v1` 或主仓的 `omnispace-v1` 目录运行。Python 3.12+，使用内置 SQLite 的 JSON 函数，体验无需安装其他依赖。保留同级 `ha-dev` 以读取 Mercado 样例。查询不连接 Home Assistant。

```sh
python start.py
```

在浏览器打开 [本地体验](http://127.0.0.1:3000/)。端口占用时用 `python start.py --port 4311`。按 Ctrl+C 退出。默认仅监听本机。服务无家庭账号和外部接口，不能作为公网服务。

1. 保留 22 ℃、无人，选择「授权自动」，点「开启洗澡模式」。点读数看来源，再点证据查看原始回报。
2. 切换「逐次确认」，用「改变现场」让家人进入，再同意制热。执行器应阻断发令。可测试取消、接管或超时。
3. 在「更多条件」中更改绑定、温度质量与跟踪时限。选「手动注入回报」后可逐项尝试网关、空调、室温三类回报。
4. 「逐次确认」开启后暂停时钟，在「改变现场」选「同刻占用冲突」。点「查看冲突读数」核对采样与到达时间。直接同意应被执行器拦截。下一次重复操作，在同意前再选「再测为无人」，确认时仍须满足原来的全部条件。
5. 打开[回报顺序实验](http://127.0.0.1:3000/#bedroom/probe)，按引导授权这次模拟。给独立温度计加入「同刻冲突」，再让设备回报 26 ℃。此时仍缺独立测温。选择温度计「顺序到达」，核对同一任务的完成依据和发令次数。

卧室播放期间时钟由后端推进，关闭视图也会运行到任务结束。暂停时钟可逐步推进。演示会话索引保存在本浏览器，SQLite 数据在 `.local`。可用「数据与边界」清除当前会话。连续 48 小时没有操作的会话会过期，轮询不会延长保留时间。重启服务会中断旧任务。收集的均为虚拟数据。应用只保存最近 12 次历史任务和当前任务。

在同一个浏览器的两个标签页打开此应用。在一页清除后，另一页应收起旧内容，点击「重新进入」才进入新会话。已保存到电脑的下载文件需自行清理。页面不能替用户回收已经下载、截屏或离线保存的副本。禁用本地存储时，各页面只在内存中保留会话索引，其他页面需要分别清除。支持 Web Locks 时并发首次打开只申请一个会话。缺少 Web Locks 时同时首次加载可能多申请一个未使用的空会话，它会在 48 小时后过期。

在卧室和回放页点「空间对象」，用「客厅茶几」查找无设备绑定的家具，用 HA 地址或注册 ID 查找探头。观测页显示房间或用电对象的综合判断，展开可核对各来源的原始值和时间。关系与绑定页使用同一时刻的快照，刷新后才读取新状态。在回放第 600 秒模拟换机，对比第 599 秒和第 600 秒的浴霸注册身份与取暖读数。

## 七晚回放与模型实测

打开 [七晚回放](http://127.0.0.1:3000/#replay)。拖动时间，或按前后按钮逐点查看。点「改变现场」可制造缺测、读数冲突、有人用水或接管。修改后的本晚不再接续故事里的关停。可用「还原本段修改」撤掉本晚当前绑定下的编辑。模拟换机从当前时刻生效，回看之前的时刻仍能查到旧设备。新绑定的当晚取暖、换气和干燥均待回报，取暖分路须重新核实。重置回放才会清除换机记录。

1. 周一点「保存当前判断」，再点「核对预测」。逐步走到 21:30 才能核对这次自行关闭。周五的合成提示截断静默观察，周日只有睡前补记，无法核实关停时刻。
2. 点「看完七晚」，进入第二周。模拟询问一次，次日补答并勾选本人确认。周三开播时距洗完已 6 分钟，周四为 2 分钟。可选择「这次不用」，或到点复查。影子建议只留在界面，不对外发送。
3. 点成员按钮可更换身份、设置提问预算、撤销或清除个人记忆。点「H-07 证据」独立比较送达、未答和次日评价。例子中的时间、设备回报和家庭均为合成数据。
4. 在「成员与记忆」点「核对并导出回放」，或点页底的「导出回放记录」。预览按所选成员、回放时刻与设备绑定生成。回到补答之前应只看到问题，切到未知身份只保留共享观测。导出前会核对版本，其他页面改动导致旧预览失效时请重新打开。成员切换只用于模拟，不能验证使用者身份。这里的 JSON 用于本地复核，清除会话无法收回已下载的副本。卧室任务记录单独导出。
5. 在 [模型实测](http://127.0.0.1:3000/#study) 选择候选、任务和家庭分组。可把模型或部分遮挡带回当前回放。模型不能更改事实、权限和实际分支。
6. 打开[两小时专题](http://127.0.0.1:3000/#study/rare)，查看取暖持续或中途重开的预测。切到 0.5 门槛，看漏报怎样变化。再对照每户每七晚一个名额的离线复核。在七晚回放中改变取暖状态，再回来比较各模型当前的估计。晚些时候的改动不能倒写开播判断。专题不会发送提醒。独立划分、封存和复跑见[实验协议](experiments/rare/README.md)。
7. 在[问一次，选哪天？](http://127.0.0.1:3000/#study/asking) 比较同一成员的两个独立分支。片段 1 从第 4 天推进到第 5 天，查看迟到的答复。点「此刻撤销」，再点「第 12 天」核对建议是否消失。点「改现场」可让某次机会身份不明。试验仅在当前片段内重算，网址保留进度和选择，未写入七晚的个人记忆。切到[同预算比较](http://127.0.0.1:3000/#study/asking/results/test_new/trees) 查看新家庭与规律逆转时的结果。抽样与口径见[选时协议](experiments/asking/README.md)。
8. 打开[两间浴室](http://127.0.0.1:3000/#study/rooms)，在片段 1 核对 10 秒后和两小时后的取暖状态。换电路、模拟换机，或比较 Entity 和 Object 切断一条边、移除整个 B 浴室后的变化。选择「典型状态」时两间浴室的取暖和功率都应隐藏。另见[留出结果](http://127.0.0.1:3000/#study/rooms/results/test_new/main/trees_varied/macro/all/on10s)、[成组遮挡](http://127.0.0.1:3000/#study/rooms/masks/test_new/all/second_room/trees_varied)及[训练与复验](experiments/rooms/README.md)。

在第二周选择「对照夜」，保存开播预测，推进到本晚末尾。检查两段取暖是否都计入时长、设备定时是否与本人操作分开。对照夜不进入第一周统计。各时刻的传感器读数、连续开关变化和额外对照均为模拟。人工修改会中断后续故事，未走过的分支不打分。

「保存的判断」每位成员最多保留 24 条，含改现场和换模型前的判断。核对只使用当前回放时刻已可见的结果，按原预测计算概率平方误差和时长绝对误差。若在后来的时点才保存，超过本晚覆盖范围的目标会跳过。个人选择的判断可重复回看，不能用来比较模型泛化能力。

可直接使用随包参数和最终评估摘要，无需训练。完整复验见 [合成时序协议](experiments/README.md) 和 [自包含训练笔记本](notebooks/OmniSpace-study.ipynb)。开封后的分数只用于报告，后续新实验须另留新的测试家庭和时间。

## 21:05 的一次提醒尝试

在[试验页](http://127.0.0.1:3000/#study/d2)选一个片段，先看现场再做选择。每组四次独立机会，共有一次模拟尝试名额。选择后先显示原记录抽到的分支，走到 72 小时再主动揭晓两条模拟路径。点「改变现场」可暂停或模拟换机。网址保留本次练习的进度，不写入模拟家庭。

- 片段 001 对比两种策略，留意预测和模拟结果不一致的地方。选择「这次不提醒」也不会改写已读未答的历史分支。
- [片段 004](http://127.0.0.1:3000/#study/d2/play/4/-/4319/quiet/open/linear/agent/0/0) 再向前走一分钟，核对迟到的答复，回退后应重新显示未答。
- 在[策略实测](http://127.0.0.1:3000/#study/d2/results/test_new/linear/agent/effect/72)切换均值差、校正估计和模拟留底。机会受阻组的尝试次数不等。再看[评价与缺测](http://127.0.0.1:3000/#study/d2/feedback/test_new/linear/agent/effect/0)，比较当时与 72 小时后的未知人数。

[实验方案与命令](experiments/d2/README.md)和[独立笔记本](notebooks/OmniSpace-d2.ipynb)使用与 H-07 相同的固定等待时间。H-07 十条示意分支没有随机覆盖，不能用于估计提醒效果。新生成的合成试验用已知选择概率对照安静和一次尝试，先看实际抽到的单一分支，再核验模拟器中的两种可能结果。两小时累计取暖可以直接比较，家人是否欢迎只看明确答复。试验不改变七晚回放的偏好，也没有对外发送通道。

等次数对比复用五套固定参数。可按[运行说明](experiments/eligible/RUN.md)对照日历前四次与合格前四次，检查相同尝试次数需要多长时间。阻断条件始终优先，所有结果只用于合成研究。

## 复验

单元测试只依赖 Python。浏览器测试另需 `playwright==1.62.0` 和 Chromium，使用全新用户目录、临时数据库和独立测试进程。使用系统 Chromium 时可设置 `PLAYWRIGHT_EXECUTABLE_PATH`。

```sh
python -m omni.inspect_world room:master
python -m omni.inspect_world furniture:living-table
python -m omni.inspect_world --scene bedroom room:master
python -m omni.inspect_world --scene replay --offset 599 --replaced-at 600
python -m omni.inspect_world --scene replay --offset 600 --replaced-at 600
python -m unittest discover -s tests -v
python -m tools.bedroom_matrix > bedroom-matrix.json
python tools/probe_browser.py --out runs/probe-browser
python tools/export_browser.py --out runs/export-browser
python tools/browser.py --out runs/browser
python tools/race_browser.py --out runs/fast-click
python tools/cursor_browser.py --out runs/cursor-browser
python tools/session_browser.py --out runs/session-browser
python tools/clock_browser.py --out runs/clock-browser
python tools/proof_browser.py --out runs/proof-browser
python tools/replay_browser.py --out runs/replay-browser
python tools/binding_browser.py --out runs/binding-browser
python tools/verification_browser.py --out runs/verification-browser
python tools/objects_browser.py --out runs/objects-browser
python tools/lab_browser.py --out runs/lab-browser
python tools/core_browser.py --out runs/bed-browser
python tools/order_browser.py --out runs/order-browser
python tools/feedback_browser.py --out runs/feedback-browser
python tools/types_browser.py --out runs/types-browser
python tools/cyd_browser.py --out runs/cyd-browser
python tools/moves_browser.py --out runs/moves-browser
python tools/signals_browser.py --out runs/signals-browser
python tools/rare_browser.py --out runs/rare-browser
python tools/asking_browser.py --out runs/asking-browser
python tools/d2_browser.py --out runs/d2-browser
python tools/rooms_browser.py --out runs/rooms-browser
```

房间、物品和注册设备以同一种只读方式查询。没有设备绑定的家具仍有身份。连通只能证明有通道，不能用于推断目的地或控制权限。样例中所有家庭、人员、观测和设备均为模拟数据，禁止用于无人值守或安全关键控制。

## 隔离 HA 实验

打开 [隔离实验](http://127.0.0.1:3000/#lab)。在「加湿闭环」切换场景，点「起点」后按步前进。原始值分为虚拟采样、HA 变化、采集收到和提交可见。命令只在实验台单独记录。斜纹表示状态未知，旧读数不能证明命令是否生效。切到「茶几换灯」对照第 2 和第 4 轮，查看原始记录里的区域绑定与设备位置。此处是隔离 HA 实测的回放，模拟器不持有 HA 账户。

[卧室复核](http://127.0.0.1:3000/#lab/bed) 逐步显示计划、模拟发令、网关回执、空调的模式与设定值、独立室温。可在下拉框选择「空调移走再移回」或「回报迟到」，点开记录查看授权失效与时间边界。记录中的读数由虚拟设备注入，无法证明空调的实际升温能力。

在[发令后的回报](http://127.0.0.1:3000/#lab/bed/feedback/late_temp/3)选择任一证据。对照采样时刻、HA 更新时间和首次可见时间，逐步回看 28 个情形。到期后任务不读取新值，实验台另存的迟到记录只用于核验。切到[同一脚本的版本对照](http://127.0.0.1:3000/#lab/bed/feedback/compare/late_temp)查看 M21 与修订版分别运行的 15 组边界情形。两次实验都在命令送达后先读取一次，中途改变条件，最后再读取一次。短试验中的等待不视为失败。

在[采样顺序盲测](http://127.0.0.1:3000/#lab/bed/order)点「随机盲测」。先看当前读数，再按采样和 HA 更新时间判断，最后对比两次复核。要直接对照，可切换[旧值迟到](http://127.0.0.1:3000/#lab/bed/order/motion-late-1/1)和[重新采样](http://127.0.0.1:3000/#lab/bed/order/motion-fresh-1/1)。三种设备各八种条件，五轮乱序。只比对虚拟接收器收到的命令，刻意安排的边界比例不能推断实际误报率。用 `python -m tools.verify_order data/order.json` 核对归档和实验组件指纹，重新采集时用下方 `ha_order` 命令。

[字段复核](http://127.0.0.1:3000/#lab/types)展示同一 HA 实例的 23 个虚拟实体、25 个通道。点条形去掉设备类别、统计类型或单位。完整字段能识别 17 个通道的类型，其中 16 个有当前值。只用领域和属性能识别 2 个。未改变识别数的统计类型仍有用途，累计电量不能当瞬时功率。此处不根据实体名推断用途，也不能据此建立授权。

点[订阅变化](http://127.0.0.1:3000/#lab/types/stream/2)，在占用探头被改成门磁后逐步复查。只读端重连后会等类别恢复，并等到新采样才再次判断占用。另看[制热复核第 12 组](http://127.0.0.1:3000/#lab/types/checks/12)，即使界面覆盖成占用，注册来源仍是门磁。所有 15 组都返回 off，6 组因类别不符拦截，6 组因授权期间版本变动拦截，仅 3 组正对照各接收 1 条虚拟命令。为测独立防线，实验台在规划跳过的 6 组中也刻意提交了确认请求。样本是人为构造的边界条件。用 `python -m tools.verify_types data/types.json` 离线核对。

在[浴室信号第 21 步](http://127.0.0.1:3000/#lab/signals/21/bench)核对持续用水和湿度变化。点击左侧「水流」查看采样、HA 变更、收到、交给本地日志和提交时间。第 26 步断连，第 35 步水流通道移出授权范围，第 37 步移回，等到第 38 步才有新读数。第 48 步实验端模拟本人明确开启，第 49 步接收端收到一条命令，实际制热效果未知。切换[只读采集](http://127.0.0.1:3000/#lab/signals/49/room)，相同浴室观测看不到上述任务和命令。相邻截点时距不同。可用 `python -m tools.verify_signals data/ambient.json` 离线核对归档，单独复跑用下方 `ha_signals` 命令。撤权试验使用另一份临时授权，只保留计数。

复跑采集需完整主仓、Linux、Mosquitto、libturbojpeg、FFmpeg 和独立 Python 环境。版本按 `../ha-dev/examples/first_room/requirements.txt`。本次使用 CPython 3.14.10、Core 2026.12.2 和 Mosquitto 2.0.22。建议使用一次性、无外网的测试主机。额外的 Python 限制只约束 Python 套接字，不能约束所有原生进程。HA 的可选分析和市场组件可能因禁网报错。下列命令从 `omnispace-v1` 执行。输出应指定到新路径。

```sh
python -m pip install -r ../ha-dev/examples/first_room/requirements.txt
PYTHONPATH="$PWD/tools/offline" python -m tools.ha_capture --out runs/ha-air.json
```

该实验仅在新建临时目录启动本机 Core 和 MQTT。运行器驱动虚拟场景，采集连接使用独立的 `system-read-only` 身份。按状态事件冻结快照，每条事件都重传一次，检查重复排除。回放时用只读 SQLite 重建并检查样本数、证据和游标。没有输入现存家庭地址或令牌的选项。

完整的换灯、加湿、重启和只读采集复跑另需 Node 24、Chromium 和 Node 版 Playwright。以下在新的 Linux 原生环境运行，使用本次已离线重建过的 Python 依赖版本。命令只在新目录安装测试依赖，运行器复制临时工作树，避免覆盖旧的浏览器证据。安装依赖需要缓存或包源，复验不需要公网。

```sh
uv venv --python 3.14.10 .venv-ha
uv pip install --python .venv-ha/bin/python -r tools/offline/requirements-linux-py314.txt
uv pip check --python .venv-ha/bin/python
npm install --prefix runs/lab-node --ignore-scripts --no-audit --no-fund playwright@1.62.1
PYTHONPATH="$PWD/tools/offline" NODE_PATH="$PWD/runs/lab-node/node_modules" PLAYWRIGHT_EXECUTABLE_PATH="$(command -v chromium)" .venv-ha/bin/python -m tools.ha_baselines --out runs/core-first
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_bed --out runs/bed-core.json
python -m tools.verify_bed runs/bed-core.json
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_feedback --out runs/feedback-new.json
python -m tools.verify_feedback runs/feedback-new.json
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_order --rounds 5 --out runs/order-new.json
python -m tools.verify_order runs/order-new.json
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_types --out runs/types-new.json
python -m tools.verify_types runs/types-new.json
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_signals --out runs/ambient-new.json
python -m tools.verify_signals runs/ambient-new.json
```

卧室实测约 11 分钟。只在临时 HA 目录加载测试组件，授权和执行复核相互独立，命令限于本机一次性 MQTT 主题。逐次确认和反馈窗口均为 60 秒。每次新任务单独建连，重启只保留已开始的任务标记。测试程序在临时配置中核验 HTTP 只绑定本机端口后才予以确认，以免 Core 在五分钟后自动回滚重启。只读账号尝试控制的两条拒绝属于测试内容。`--quick` 或 `--accelerated` 仅供开发排错，无法通过完整核验。用 `python -m tools.verify_bed data/bed-core.json` 可在运行包中单独验证归档。

`runs/core-first` 包含基线报告、浏览器证据、只读订阅记录和新生成的 `lab.json`。若要在本机查看，可把生成的文件放进一份全新解压的运行包，替换这份副本的 `omnispace-v1/data/lab.json`，再启动服务。不要覆盖已有实验的原始证据。

用 `python -m tools.verify_feedback data/feedback.json` 和 `python -m tools.verify_pairs data/feedback-contrast.json` 离线复核回报与版本对照。单独复跑版本对照时，解压 M21 的隔离实验包至单独目录。把下方 `BASE` 设为其中的 `omnispace-v1` 绝对路径。两个实验均使用当前目录的同一份驱动，只传入脚本，不从当前目录导入基线的实现。输出路径须未占用。

```bash
ROOT="$PWD"
BASE=/path/to/M21/OmniSpace/omnispace-v1
PY="$ROOT/.venv-ha/bin/python"
mkdir -p runs
(cd "$BASE" && PYTHONPATH="$BASE/tools/offline" "$PY" - --out "$ROOT/runs/paired-old.json" < "$ROOT/tools/result_pairs.py")
PYTHONPATH="$ROOT/tools/offline" "$PY" - --out "$ROOT/runs/paired-new.json" < tools/result_pairs.py
python -m tools.verify_pairs runs/pairs.json --create runs/paired-old.json runs/paired-new.json --baseline "$BASE"
```

如果已有同版本的换灯与加湿基线报告，可按以下命令重新核验并生成可回放数据。随包的 `data/lab.json` 保留本次记录，重跑的随机设备 ID 和墙钟时间会不同。

```sh
python -m tools.freeze_lab --relation baseline/relation.json --air baseline/air/air.json --capture runs/ha-air.json --out runs/lab.json
```

## CYD 网关隔离复验

打开[回执超时](http://127.0.0.1:3000/#lab/cyd/10)，在「HA 所见」与「实验台」之间切换，点击列表中的红外发射，再向后走一步，查看迟到回执。位置按检查点排列，时间从实验进程启动算起。实验台的未送达记录不进入 HA 视角。

另看[换房复验](http://127.0.0.1:3000/#lab/cyd/moves/1)。三组独立比较先读 HA、先扣留配置回执、不指定先后。柱高是本轮首条记录至 HA 读到就绪的时长。点击柱子查看原始时间、配置版本和拦截证据。实验台在三组中都扣留了回执，不能将出现次序当成故障概率。下面的 `ha_moves` 命令按组重复 20 次并自动校验，使用未占用的输出文件。

用 `python -m tools.verify_gateway data/cyd-core.json` 可以直接在运行包核对 22 个检查点。重新运行链路需要上述 HA 环境、完整主仓和锁定子模块或含网关源码的实验包。实验包另附 ArduinoJson 6.21.5 头文件与许可。使用 Linux 和支持 C++17 的 g++，编译和运行都不访问现有家庭。

```sh
headers="$PWD/../third_party/ArduinoJson-6.21.5/src"
# 主仓可改用从相同版本源码包解压的 src 绝对路径
python -m tools.cyd_host --headers "$headers"
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_gateway --headers "$headers" --out runs/cyd-new.json
python -m tools.verify_gateway runs/cyd-new.json
PYTHONPATH="$PWD/tools/offline" .venv-ha/bin/python -m tools.ha_moves --headers "$headers" --rounds 20 --out runs/cyd-moves-new.json
```

此实验单独加载 `integrations/ha-quanyu-zhilian` 的 0.3.3 集成。临时账号通过 HA 原有配置流程绑定虚拟网关，另一账号仅观察状态。设备端直接编译 `firmware/cyd/src` 中的消息、会话、组件描述、指示灯和红外分派代码。网络用回环 MQTT 与主机进程管道替代板载网络，按测试步骤注入遥测。输出由进程计数，未验证 GPIO、电波或物理设备。实验中静默失效和回执超时均按实际时间等待。

本次只读取离线红外码库的搜索结果及首项详情。红外指令只使用一组固定合成输入，未测试具体品牌或空调制热码。收到发射回执后仍无法判断空调状态。断开时发出的命令即使后来读到对应状态，也只保留结果未知。后续测试操作有独立请求，程序不会补发上一条命令。

## 洗澡时准备卧室

可以先选择「授权自动」，再切回「仅观察」，打开「更多条件」只改跟踪时限。保存期间，启动和更多条件暂时不可用。等当前授权显示「仅观察」后，开启洗澡模式应跳过控制。场景表单只提交改过的字段。若在另一页改了授权，旧版本提交会被服务端拒绝。进行中的任务仍可取消或手动接管。

`python -m omni.demo` 表示明确开启一次洗澡模式。默认仅观察。以下命令都只在各自的模拟家庭中运行，省略 `--json` 可读简要时间线。

```sh
python -m omni.demo --permission auto --json
python -m omni.demo --permission confirm --answer confirm --advance 5
python -m omni.demo --permission auto --occupancy unknown
python -m omni.demo --permission auto --response temperature_only
python -m omni.demo --permission auto --response cold
```

每条虚拟指令等同于本机账本中的一次追加。没有可执行该账本的外部进程。网关输出、红外发射、空调模式及设定值回报、独立温度观测是不同证据。手动接管或取消后不重启同次任务，已经发出的指令不能撤回。到期提醒只记本地事件。

演示采用合成的复温曲线。默认 22 ℃，启用自动制热后以每分钟一次的独立观测检查是否进入舒适区。使用 `--minutes` 调整跟踪时限不会改变升温速度。

## 同观测、反意图的成对试验

可直接在 Colab 或 Jupyter 打开 `notebooks/OmniSpace-twins.ipynb`，使用 CPU 全部运行。笔记本从源码生成，在空目录独立执行。不挂载 Drive，不读真实资料。也可以在隔离 Python 环境中用同一份脚本复验。

```sh
python -m pip install -r experiments/twins-requirements.txt
python -m unittest experiments.test_twins
python -m experiments.twins
python tools/notebooks.py --name twins --execute
```

`runs/twins.json` 包含每个种子的合成普通家庭、成对压力测试结果与记忆消融。配对组只检查观测是否足以区分二元意图，不参与后续世界模型的选择。两户历史和当前输入逐项相同，标签相反。未知按 0.5 强制分类仅用于评分。真实产品保留未知，不能据此推断提醒价值或取得权限。脚本会断言无记忆方法逐对给出相同预测，反向测试会故意注入标签来检验拦截。

## H-07 本地采集和只读复盘

```sh
python -m omni.check_h07 --case helpful
python -m omni.check_h07 --case all > h07.json
```

命令先把合成信号写入独立的临时 SQLite 文件，再以 `mode=ro`、`query_only` 重建决策。没有连接设备或通知服务的入口。白名单限定家庭内代号、房间、通道、用途和有效期。命令中的十个分支分别生成独立样例。它们是刻意设置的对照，不能拼成一段真实轨迹来估计提醒的因果效应。

- `omni/journal.py` 接受枚举与规范化的观测。按注册来源和事件 ID 去重。无 ID 的事件保留疑似重复标记。队列溢出、断连和重启可记录缺口。入库不会延长采样有效期。
- `omni/ingress.py` 只接受隔离实验的白名单状态字段。HA 上报时间不能充当实物采样时间。
- `omni/replay.py` 给出决策游标、当时有效的拓扑和可见观测。状态预测、目标和策略用途的输出分离。提醒一旦送达，无干预窗口在这里截断。
- 解除某一用途的授权会阻止该用途继续读取，并把登记的派生产物标为待复核。撤回全部授权会清除该作用域的事件和内存队列，保留最小禁用标识及复核清单。同一进程内已打开的各采集队列一起清空。其他进程在下一次写入或提交队列时重新检查授权，无法跨进程即时清除内存。离线副本不受此删除机制控制。实验不采集真实家庭资料。

设计依据参见 [采集层](https://chatgpt.com/space/page_e690d1f8c60881918f5d52fb87273ab4)、[特征工程](https://chatgpt.com/space/page_4dc821fdde8881919a5cd0bbc004a50e) 和 [七晚推演](https://chatgpt.com/space/page_ef748d2bf2d08191a0f7c3a989d70c82)。
