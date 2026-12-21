# 第三期 · HA 空间孪生面板

2026-12-15。使用 HA 管理员侧栏的空间孪生（/quanyu-space-twin）。按 TWO_ROOMS.md 建立双房或运行下列一次性实验。选房间后从图或列表点墙、门和物件。选桌子填底面中心 XYZ 米、尺寸和绕 Y 角度，保存并回读。设备沿用 HA 名称和区域，点击实体进入 HA 详情。温度显示原生来源。无几何的物件仍在列表中。图中点标记仅代表位置。普通用户无面板和读写权。

## 复现

从 ha-quanyu-zhilian 根运行 `wsl.exe -e bash examples/first_room/verify.sh --two --ui`。在 FIRST_ROOM.md 的实验环境外，还需 WSL 能调 Windows node.exe，Node 可解析 Playwright，安装 Chromium 或指定 PLAYWRIGHT_EXECUTABLE_PATH。过程见 examples/first_room/verify_core.py 与 tests/house_browser.cjs。临时配置完成本地用户创建后标记引导步骤完成，避免可选外部集成。仅对实验实例确认随机回环端口。浏览器通过登录页登录，密码一次性从标准输入传递。标准输出为运行 JSON，截图写入 docs/house-ui。模拟灯单独反馈，未接现场。

## 验收

- house-ui/ui.json 记录首轮，house-ui/repeat.json 的 environment、UI.sources 记录复测版本摘要，过程见同名 log。共门两侧和共墙按同一 ID 点击，见 door.png。
- UI.edit、UI.restart 以浏览器实际像素中心逆变换到米制平面，和另一次 WebSocket 查询比较，容差 0.001 m。桌中心 XZ 从 (−1.5, 0.5) 到 (−2.1, 0.5)，灯从 (−1.7, 0) 到 (−1.6, 0.3)。保存、浏览器刷新和进程重启均相符，见 saved.png。图示精度不代表现场精度。
- X=10 越界写入被拒，图和持久定义保留。可选 expected 在 Store 锁内校验，过期提交被拒。J.guest_get_set 记录非管理员读写拒绝。离线缺测见 missing.png。设备详情见 detail.png，原生开灯后反馈见 UI.feedback。
- 复测将旧住宅通过 HA 管理员接口写入，再由同一侧栏加载 24 组 r4 家具，点击客厅并检查三角形和浏览器异常，见 UI.residential 和 residential.png。结束后恢复双房。
- 续期断点为第 9.2 节湿度和门窗观测。当前为双房二维编辑，初次模型导入仍需管理员；旧住宅保留原三维入口。
