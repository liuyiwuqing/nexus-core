# bridge-fixture

CORE 集成测试（`InboxFlowTest`）使用的 NEXUS Mac Bridge 测试固件快照。

- 来源：工作区独立工程 `mac-bridge/bridge.py`（2026-11-10 版，246 行，仅标准库）。
- SHA-256：`133b6b4b4088d906eb5501c8ed5e4f8e4433ee872477e0cdf94ff16486655eb2`。
- 用途：CI 只检出 CORE 本仓时，`InboxFlowTest` 仍能启动真实 Bridge 子进程（`--config`、`--database`、`--port 0`），不依赖同级 `../mac-bridge` 目录；正式 Mac Bridge 仍由独立工程维护，本文件不进入生产包。
- 更新：`mac-bridge/bridge.py` 变更后同步复制本文件并更新上面的 SHA-256；本地也可用环境变量 `NEXUS_BRIDGE_SCRIPT` 指向真实工程脚本运行同一测试。
