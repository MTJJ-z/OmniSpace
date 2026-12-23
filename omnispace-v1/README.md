# OmniSpace · 隔离实验

从主仓的 `omnispace-v1` 目录运行。Python 3.12+ 即可读取 `ha-dev` 的 Mercado 样例，查询不连接 Home Assistant。

```sh
python -m omni.inspect_world room:master
python -m omni.inspect_world furniture:living-table
python -m unittest discover -s tests -v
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
