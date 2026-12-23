# OmniSpace · 隔离实验

在解压后的 `OmniSpace/omnispace-v1` 或主仓的 `omnispace-v1` 目录运行。Python 3.12+，体验无需安装其他依赖。保留同级 `ha-dev` 以读取 Mercado 样例。查询不连接 Home Assistant。

```sh
python start.py
```

在浏览器打开 [本地体验](http://127.0.0.1:3000/)。端口占用时用 `python start.py --port 4311`。按 Ctrl+C 退出。默认仅监听本机。服务无家庭账号和外部接口，不能作为公网服务。

1. 保留 22 ℃、无人，选择「授权自动」，点「开启洗澡模式」。点读数看来源，再点证据查看原始回报。
2. 切换「逐次确认」，用「改变现场」让家人进入，再同意制热。执行器应阻断发令。可测试取消、接管或超时。
3. 在「更多条件」中更改绑定、温度质量与跟踪时限。选「手动注入回报」后可逐项尝试网关、空调、室温三类回报。

播放期间时钟由后端推进，关闭视图也会运行到任务结束。暂停时钟可逐步推进。演示会话索引保存在本浏览器，SQLite 数据在 `.local`。可用「数据与边界」清除当前会话。重启服务会中断旧任务。收集的均为虚拟数据。应用只保存最近 12 次历史任务和当前任务。

## 复验

单元测试只依赖 Python。浏览器测试另需 `playwright==1.62.0` 和 Chromium，使用全新用户目录、临时数据库和独立测试进程。使用系统 Chromium 时可设置 `PLAYWRIGHT_EXECUTABLE_PATH`。

```sh
python -m omni.inspect_world room:master
python -m omni.inspect_world furniture:living-table
python -m unittest discover -s tests -v
python tools/browser.py --out runs/browser
```

房间、物品和注册设备以同一种只读方式查询。没有设备绑定的家具仍有身份。连通只能证明有通道，不能用于推断目的地或控制权限。样例中所有家庭、人员、观测和设备均为模拟数据，禁止用于无人值守或安全关键控制。

## 洗澡时准备卧室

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
