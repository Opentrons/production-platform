# Backend

The repository's only FastAPI service. It provides uploads, data analysis, robot control, test management, resources, Duro, SOP, and workflows.

The Python source is flat under `src/`: `app.py` is the service entry point, while `api/`, `core/`, and `modules/` are importable top-level packages. `api/router.py` aggregates the domain routers under `api/routers/`. Start Uvicorn with `app:app`.

```bash
make backend-dev
make backend-test
```

Runtime files live in `apps/backend/data/`.

Persistence rule:

- Non-simulating production (`PRODUCTION_PLATFORM_RUN_ENV=server`) -> MongoDB (`ProductionsMessage`) for workflows, version records, health, and other business documents.
- Development (`dev`, `local`, or `development`) -> separate MongoDB databases with an `_dev` suffix, including `ProductionsMessage_dev` and `ProductionsData2026_dev`. The suffix also applies to explicit database overrides and upload YAML database names; an existing `_dev` suffix is kept once. Upload jobs, retries, notifications, sessions, and other business documents are isolated even when development connects to the production MongoDB host.
- Development MongoDB connection failure -> SQLite under `db-storage/business/` when `PRODUCTION_PLATFORM_DEV_SQLITE_FALLBACK_ENABLED=true` (the default).
- Simulating -> SQLite under `db-storage/simulating/` with fixture data.

The development fallback is transient for the process and is selected during startup. It does not enable Simulating fixtures or simulated device scanning. Non-development environments still require MongoDB. Authentication storage remains independently controlled by `PRODUCTION_PLATFORM_AUTH_STORAGE`.

Production data stays in its existing databases; no records are copied to development. Restart existing development backends after upgrading so their schedulers use the isolated databases. This database isolation does not change Google Sheets/Drive or Slack destinations configured for explicit development uploads.

`db-storage/business/` may still hold regenerable caches (`duro_cache.sqlite3`, `sop_cache.sqlite3`). Legacy production sqlite files can be migrated with `apps/backend/scripts/migrate_sqlite_to_mongodb.py` then removed.

See [Platform authentication](docs/platform-authentication.md) for first-user and HTTPS deployment instructions.

### Test Versions

- Duro Version 子组件默认参与对比。勾选状态、App / 固件 / CommitHash ID 编辑值保存到 MongoDB `DuroVersionSettings`，按产品、版本父项和子组件分别保存；开发环境使用 `ProductionsMessage_dev`。MongoDB 不可用时接口返回 503，不将设置保存到本地缓存。
- `GET /api/test-versions/duro` 将设置应用到 Duro 目录副本；原始 Duro / SQLite 缓存不会被编辑。`PATCH /api/test-versions/duro/component-settings` 接收 `product_id`、`parent_id`、`component_id` 和待修改字段；`reset_versions: true` 恢复 Duro 当前值并保留勾选状态。
- 编辑后与 Duro 原值不一致的组件显示 `Updated`，悬停查看原值。版本对比使用已勾选组件的有效版本；取消勾选的测试项不参与对比，全部取消时状态为 `N/A`。
- Compare Setting 支持混选已勾选的 Duro 子项和手动输入的测试字段。规则按添加顺序保存 `duro_component_ids` 和对应的 `test_names`。手动字段以 `manual:` 加字段名作为标识，显示序号不参与存储。新增 Version 合并当前产品和版本组的有效规则，按标识去重。手动字段仅在同组内唯一匹配到 Duro 小节时使用该参考版本，否则显示 `TODO`。
- `POST /api/robots/version-records` 要求非空 `queried_by`（最多 120 字符），每个测试保存签名，并在条码记录保存最后查询人。新增 Version 支持选择在线设备或手动输入 IPv4 地址，根据 Duro 产品和版本父项自动识别采集类型。
- 版本采集和 `GET /api/robots/{ip}/versions/current` 默认使用 Flex HTTP。服务不可用或繁忙时返回 502 和 `detail.code=robot_http_unavailable`，用户确认后前端带 `use_ssh=true` 重试一次。SSH 从设备文件读取 API、测试版本和 Robot 条码，通过 CAN 读取固件并根据挂载位置、型号和序列号还原配件条码。未读到目标固件时不保存。CAN 不包含 rear_panel，该项显示 `N/A`。
- `1. Z STAGE SUBASSEMBLY TEST` 采集成功后始终返回 `requires_barcode=true` 和 `barcode_reason=z_stage`，由操作员输入被测 Robot 的条码后保存。HTTP 和 SSH 查询均适用。
- 若设备未返回产品条码，接口返回 `requires_barcode` 和一次性 `capture_id`，暂不写入历史。前端通过 `POST /api/robots/version-records/barcode` 提交 `capture_id` 和 `barcode`，复用原采集结果，标记 `barcode_source=manual`。待补录结果保留在当前服务进程内，最长 10 分钟、最多 256 条。重启、过期或被淘汰后须重新查询。
- 新增 Version 将 `duro_product_id`、`duro_parent_id` 成对保存在各测试项中。对比时在对应产品和父项下按测试小节名称匹配，使用同一小节的有效 API、固件和 Commit ID。缺失字段不从其他小节补齐。历史记录缺少产品和父项时，仅在同类型、同测试名的规则指向唯一产品和父项时使用参考值。
- Test Version 的 CSV 导出包含当前筛选列表、每行选中的测试及最后查询人。列表会读取全部分页；CSV 使用 UTF-8 BOM，处理引号、换行和公式字符。

缺陷分析助手新增“测试失败数据”：读取服务器 QC 失败 JSON/LOG/encoder CSV，保存共享返修确认与历史。配置、报告判定规则和 API 见 [测试失败数据](../../docs/test-failure-data.md)。

### OT3 系统镜像安装

- 设备管理 → 设备工作台 → **安装镜像**：选择设备 IP 和服务器镜像。
- **批量处理 → 安装镜像**：复用左侧多选 IP，最多 100 台，每次最多并行升级 4 台；各设备独立显示结果。
- **下载新版本**：填写 HTTP/HTTPS 下载链接（文件名须为 `ot3-system-版本.zip`，支持签名 query 参数），服务器下载到 `/opt/ot3-system`。ZIP 完整性、包内必需文件与设备型号校验通过后才加入列表；同名镜像不会覆盖。
- 使用 `src/modules/robots/upload_ot3_system.py`（由原上传脚本引入）完成上传、写入、提交、重启，依据镜像 `VERSION.json` 校验重启后的系统与 API 版本。已有设备更新会话不会被自动取消。
- 下载、安装均在后台运行，关闭页面不影响任务。写入阶段最长等待 30 分钟，重启最长等待 15 分钟；同一 IP 不允许重复排队。升级设备应处于空闲状态。
- 任务记录保存在 `db-storage/business/system-image-tasks`；服务重启后未完成任务标为中断，检查设备实际状态后再决定是否重试。此执行器与现有代码烧录模块一样要求单 API worker。
- 可通过 `PRODUCTION_PLATFORM_OT3_SYSTEM_DIR` 和 `PRODUCTION_PLATFORM_OT3_TASK_DIR` 配置镜像及任务目录。目录必须对后端服务用户可读写；本地开发可将镜像目录指向 `~/Downloads`。

API（继承平台登录及 CSRF 校验）：`GET /api/robots/system-images`、`GET /api/robots/system-images/tasks`、`POST /api/robots/system-images/install`（`ips`, `image`, `port`）、`POST /api/robots/system-images/download`（`url`）。
