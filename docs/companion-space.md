# 伙伴空间与外观同步

栖团的设备存档决定收藏、游戏纪录、回忆与外观；CORE 专注档案独立结算。

## 配置与契约

固件启用 `CONFIG_PET_GROWTH_SYNC_ENABLED` 与 `CONFIG_PET_COMPANION_SYNC_ENABLED`（后者默认关闭，full 测试预设启用）；CORE 设置 `NEXUS_COMPANION_ENABLED=true`，配套运行已有 Broker 策略升级流程。标准 ACL 为 CORE 增加读取 `companion_status` / `appearance_acks`、写入 `appearance`，设备只访问自己的主题。Broker 消息限制至少 3072 字节。

主题均为 `nexus/v1/devices/{deviceId}/...`，QoS 1、非 retained。设备每15秒回传伙伴状态。schema 位于配套固件仓 `config/schemas/{companion-status,appearance-command,appearance-result}.schema.json`，目录版本1。设备未知目录/结构、过期、retained、跨设备、未拥有内容均拒绝，不改奖励数据。

HTTP GET `/api/v1/devices/{deviceId}/companion` 返回 enabled/online/fresh、设备快照和最近10次换装记录。管理员 POST 同路径 `/appearance`，参数为 UUID `requestId`、`expectedRevision` 和 `appearance {theme,outfit,slots:[a,b,c]}`。同一身份同参数重试幂等，身份复用不同参数冲突。

请求30秒有效，需设备启用、在线且90秒内状态、存档可写和版本匹配；断连后不继续排队。202只表示接收，pending/sent等待设备持久保存；applied才完成，rejected/expired明确失败，unconfirmed等待核对。丢失ACK可通过后续快照的持久命令身份与版本确认，不能仅凭外观相同确认。设备写失败不显示成功，不远程发币或解锁。有伙伴历史的设备只能停用。

## 换装错误码（2026-11-24）

400 不再把所有领域校验都折叠成 `invalid_request`。`ApiErrors` 只回传形如 `theme_locked` 的原因码（纯小写、至少一段下划线），其余异常消息（`NumberFormatException`、反序列化细节、裸英文单词等）仍折叠为 `invalid_request`，避免把实现细节漏给调用方。状态码未变，变的只是 `error` 字段从笼统值变精确值。

客户端可据此分支：`theme_locked` / `outfit_not_owned` / `furnishing_not_owned` 是内容未拥有，应提示回设备侧解锁，而不是让用户改输入；`invalid_appearance_request_id` / `invalid_furnishing_slot` / `invalid_companion_array` / `invalid_management_*` 是请求体不合法，应修正输入。版本与排队问题仍走 409：`appearance_revision_conflict`、`appearance_result_pending`、`idempotency_conflict`、`companion_offline`、`companion_readonly`。这些原因码由 `src/test/java/dev/nexus/core/web/ApiErrorsTest` 固定，改动前先看那个用例。

## 本地验证与边界（2026-11-24）

配套固件 `PET_HOST_SANITIZE=1 python3 tools/ci/test_companion_contract.py` 四项真实 C 服务/双槽逻辑、MQTT、PostgreSQL、HTTP 集成全部通过，含ACK丢失核对与重复命令不重复写。CORE `MAVEN_ARGS=-Dtest=CompanionFlowTest python3 tools/run_local.py test` 通过，独立执行时跨语言项按环境跳过；测试容器无真实库。`python3 tools/test_broker_policy.py` 4/4通过。固件完整主机回归及 full ESP-IDF 目标构建通过；构建中发现并修正私有网络函数误用。没有烧录、真实部署、真实消息或实物NVS验收。

## 控制台操作（PET-CONSOLE-01）

「伙伴」分为伙伴空间、衣橱与小舱、回忆与收藏、CORE 专注档案。页面内设备选择器支持服务端名称/ID搜索，手机端同样可用；切换设备后草案按设备隔离，刷新不覆盖已有草案。小舱提供三主题、六穿戴、六摆件和三摆放位预览，未拥有内容可看效果但不能应用，购买/领取仍在设备上完成。网页招手是本地预览互动，不发送设备指令。

管理员在线且有可写新鲜快照时才能应用；其他角色仍可预览。设备版本变化后加载最新外观再选择。提交结果不明确时保留同一请求身份供刷新核对或幂等重试；等待保存或结果不明确期间不另发新换装。页面草案保留至面板卸载，刷新整个网页会丢弃未提交草案。

角色采用与设备相同的瓷白/墨绿/薄荷配色和轮廓，网页SVG显示实际穿戴与摆件；呼吸、眨眼和本地招手均支持系统减少动态。三游戏纪录和最近8条设备里程碑只读显示，未校时时不编造日期。

验证：Vue类型与83个样式token检查、Vite构建通过。`python3 tools/run_local.py build` 全量196项测试0失败、6项按环境跳过；最终页面修改后再次检查构建并打包（`MAVEN_ARGS=-DskipTests python3 tools/run_local.py build`）通过。Playwright使用本机Chrome、隔离HTTP fixture与伙伴端点边界数据，验证1440×1000和390×844、在线/离线草案、CAS冲突、202等待与applied确认、回忆、原CORE专注入口、手机设备选择、键盘和减少动态；无页面运行异常。Browser插件未提供，采用现有Playwright依赖，未新增项目依赖。截图在 `/tmp/qitomo-desktop.png`、`/tmp/qitomo-mobile.png`，测试脚本 `/tmp/qitomo-browser.cjs`；页面测试不代表真实设备或部署验收。

## 摄入层未知字段容忍（2026-12-26，ARCH-O1）

设备经 MQTT 上报的管理类消息（`telemetry` / `companion_status` / `growth_status` / `ota_status` / `appearance_acks` / `config_acks` / `ota_acks` / `acks` / `state`）不再因未知字段整条拒收：`ManagementCodec.fields()` 把 required/optional 之外的键记入线程级旁路，可声明字段的类型、范围、枚举与缺失必填仍严格校验；未知键不落库（CORE 回写的规范化 JSON 只含已知字段），`CompanionCodec` 等仍按 schema 校验、不编造默认值。

- HTTP 入站请求保持原有契约：`POST devices/{id}/management/config-requests`、`POST devices/{id}/companion/appearance`、`POST ota/releases`、`POST devices/{id}/ota/deployments`（含 `reboot`）在控制器入口临时开启 `strictUnknown`，未知键仍 400 `unknown_management_field`。
- 摄入失败日志改记稳定原因码与定位信息：`MQTT input rejected: reasonCode=<领域码或 missing_field/type_mismatch/invalid_input/malformed_input> topic=... digest=<payload SHA-256 前 8 字节> type=<异常类>`，不落消息体与凭据。
- 未知字段留在审计与日志：`telemetry` 接受后若带未知键且含 `config`，向该设备最新一条 `device_config_requests` 写 `device_config_audit`（`actor=core`、`event=unknown_fields`、`detail=telemetry:<字段,列表>`），并输出 `telemetry/companion_status/growth_status/ota_status accepted with unknown fields: device=... fields=[...]` WARN 日志。
- 验证：`mvn -o -Dtest=DeviceManagementFlowTest,CompanionFlowTest,DeviceGrowthFlowTest,RemoteOtaFlowTest test` 29 项通过（4 项按环境跳过）；`DeviceManagementFlowTest.telemetryKeepsFirmwareSettingsFieldsAndRejectsBadOnes` 新增未知键遥测仍入库、未知键不落库断言；固件 `04` 契约 schema 的 `additionalProperties:false` 未改（未知字段容忍只作用于 CORE 摄入层）。无真实设备与部署验收。
