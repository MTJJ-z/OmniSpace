# OmniSpace · 隔离实验

从主仓的 `omnispace-v1` 目录运行。Python 3.12+ 即可读取 `ha-dev` 的 Mercado 样例，查询不连接 Home Assistant。

```sh
python -m omni.inspect_world room:master
python -m omni.inspect_world furniture:living-table
python -m unittest discover -s tests -v
```

房间、物品和注册设备以同一种只读方式查询。没有设备绑定的家具仍有身份。连通只能证明有通道，不能用于推断目的地或控制权限。样例中所有家庭、人员、观测和设备均为模拟数据，禁止用于无人值守或安全关键控制。
