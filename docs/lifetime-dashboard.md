# 老化验证动态看板

入口：主页 → 老化验证相关 → 老化验证工作台。
路由：`/production/aging-validation/dashboard`，独立于 Productions Testing 布局。

默认页现为“进度主页”，以紧凑列表直接展示已配置 Gripper / OT3 的本轮次数、百分比、阶段和预计完成时间。使用只读聚合接口 `/api/production/aging-validation/overview`，不依赖 Google 报告是否存在，也不增加设备采集或写表操作。每 30 秒刷新，页面重新可见时立即读取；局部来源失败时保留该类设备最后记录，样本超过 9 分钟后标为离线，保留按最后有效数据锚定的结束时间并注明离线估算。Gripper 复用观测锚点与速度／基准估算；OT3 优先使用最近 30 分钟的实际循环速度，样本不足时回退为固定 6.9 / 5.63 天的监控估算。循环编号达到目标不代表测试已结束。点击设备名称进入详细总览，原机器监控、脚本、下载、上传功能仍可访问。详细设计见 [进度主页](aging-progress-home-design.md)。
上传页面在 `/production/aging-validation/gripper-pmi-lifetime`。
OT3 数据下载已移至 `/production/aging-validation/ot3-download`；执行脚本位于 `/production/aging-validation/scripts`，共享“测试总览 / 执行脚本 / OT3 数据下载 / 数据上传”导航。
原测试数据菜单的下载入口已移除；旧链接 `/data/ot3-download` 自动跳转至新位置。
OT3 设备、远端目录与服务器子目录仍使用原有浏览器存储配置，下载仍保存至服务器 `LifetimeTestData`；下载后可切换“数据上传”选择相应服务器目录。
老化下载使用独立接口 `/api/production/aging-validation/ot3/devices/{ip}/files` 和 `/download`。
老化下载和实时监控使用老化专属 key 配置：本地 `PRODUCTION_PLATFORM_AGING_LOCAL_ROBOT_KEY_PATH`（默认优先 `~/.ssh/robot_key`）；服务器 `PRODUCTION_PLATFORM_AGING_SERVER_ROBOT_KEY_PATH`（默认复用服务器原有 `ROBOT_KEY_PATH`）。原手动上传的接口、SSH 配置和调用链不变。

## 执行脚本

原设备管理的 SSH COMMAND 实现为：`DeviceControlView.vue` → `robotApi.executeSshCommand` → `/api/robots/ssh-commands/execute` → `modules/robots/ssh_commands.py` → `OpentronsSshClient`。原功能支持多行命令、1～300 秒等待、`DATE / DATE_EPOCH / DATE_TIMEZONE` 变量、退出码/stdout/stderr/耗时；批量执行通过线程池逐设备汇总；自定义命令默认保存 MongoDB，开发环境可使用平台 SQLite 存储。它使用原 `ROBOT_KEY_PATH`，同步等待整个命令返回。

老化工作台新增独立“执行脚本”页面，后端位于老化专属 `/api/production/aging-validation/ot3/scripts`，复用老化的本地/服务器 key 解析，不调用或改动原执行命令、手动上传功能。设备选择读取已配置的监控设备，展示机器名称、IP、SN，也可手动添加 IPv4；一次最多 16 台，并发最多 4 台，逐台呈现结果和错误。`Ctrl / ⌘ + Enter` 执行。默认仅加载只读 `date`，不会在进入页面时执行任何命令。

支持直接编辑多行 shell 命令，以及常用只读命令、老化专用自定义模板的新增/编辑/删除。脚本库使用 `DATA_DIR/aging_scripts.sqlite3`，可用 `PRODUCTION_PLATFORM_AGING_SCRIPTS_DB_PATH` 改路径；模板在老化模块共享，与原设备管理命令库独立。执行结果仅本人可查，保存最近 100 条结果，每人页面展示最近 20 条。未完成请求使用目标设备锁防并发，保留结果期间同一账号、请求标识、IP 不重复执行；重复提交但修改命令/参数会被拒绝。

执行时注入北京时间 `DATE`、`DATE_EPOCH`、`DATE_TIMEZONE`，以及各设备的 `OT3_IP / MACHINE_NAME / GRIPPER_SN` 和页面选择的 `LIFETIME_PROGRESS`。变量用 shell 引号保护，多台设备使用各自的 SN。输出并发排空 stdout/stderr 后获取退出码，每路输出最多保留 200,000 字节，截断后仍排空通道，避免大量输出堵塞 SSH。等待超时关闭通道并保留已收到输出，但这不保证远端程序停止；页面明确提示不要直接把超时理解成测试失败或再次启动。

“启动 Gripper 寿命测试”模板与 OT3 预设使用相同交互：页面只显示一条只读的核心测试命令，修改参数后自动更新，无需再点击生成命令。根据已完成阶段和目标阶段计算本轮次数，默认从 0 开始。以 1/8 Lifetime 的 19,500 次为基准，0 → 1/4 需要 39,000 次，1/8 → 1/4 需要 19,500 次。执行前确认设备与核心命令，后台按确认时冻结的参数创建持久任务，并在设备任务目录生成 `runner.py`。防重复进程、启动锁、SN 校验、日志元信息和完成／失败记录均由后台辅助脚本负责，页面不再展示内嵌 Python 或多行包装命令。启动使用与 OT3 一致的 `nohup bash -lc` 登录环境，并将辅助脚本输出保存到任务目录的 `runner.log`。普通命令和自定义脚本仍走原 SSH 命令入口。

接口：`GET /scripts` 列出模板、`POST /scripts` 新建/更新模板、`DELETE /scripts/{id}` 删除模板、`POST /scripts/execute` 执行、`GET /scripts/history` 本人历史；继承平台登录与写请求 CSRF 校验，历史归属从认证用户获取，客户端不能指定其他账号。

验证：`uv run --package production-backend pytest -q apps/backend/tests/test_aging_scripts.py apps/backend/tests/test_ssh_commands.py`；前端 `node --experimental-strip-types scripts/check-aging-scripts.mjs`。测试通过模拟 SSH、仅做 shell 语法/引号校验，不启动实机寿命脚本。

## 数据上传

每台设备默认使用“直接上传 life”：填写 SN、阶段和模式，在设备卡片选择单个本地 CSV，或从已扫描的本地／服务器／OT3 CSV 中手动选取，不要求文件名符合规则，也不要求先添加文件夹。下一轮日期输入在未选文件时同样显示。切换“自动匹配 life / cap / force”后才使用下面的命名和批次匹配规则。直接模式将用户所选文件明确绑定到所填目标，后台仍保留数据目录访问范围和文件大小限制。

先添加电脑本地文件夹或从服务器 `LifetimeTestData` 选择目录，递归扫描其子目录。扫描仅读取名称、路径、大小和修改时间；服务器文件内容在选中上传时才读取，无需经过浏览器重新传输。
每个设备分组填写一次 SN、上传进度、测试模式；也可用“批量添加 SN”粘贴多个编号，选择新设备默认进度及下一轮时间，再按设备分别修改。
系统按以下规范匹配 CSV：`gripper_lifetime_test_run-..._SN-{SN}_progress-{进度}_life.csv`、`gripper_robot_sensor_check_run-..._SN-{SN}_progress-{进度}_cap.csv`、`gripper_robot_force_check_run-..._SN-{SN}_force_20_progress-{进度}_force.csv`。支持 force 字段在 SN 前或后，SN 完整匹配；`progress-1_4` 对应 `1/4 Lifetime`。类型由前缀与最后的类型后缀共同校验，不能通过 `force_20` 判断类型。
默认选择文件名 run 时间最新的同一批次，缺失类型不会从旧批次补齐；可选旧批次，或明确切换为“各类型分别取最新”。同批次重复候选需手动选定；三类未齐全时默认禁止提交，可逐设备勾选“仅上传已匹配文件”。本地和服务器目录可共同使用，重复服务器路径自动合并。
life 文件在非最终阶段需填写下一轮开始时间（北京时间）；右侧显示按相邻阶段计算的下一轮次数与预计天数。
手动上传 life 与 OT3_PMI 一样直接提交，不进行循环连续性、计划次数、文件内 SN 或本轮完成状态校验，也不显示 life 的校验／预览确认弹窗。直接模式按用户填写的设备 SN、寿命阶段和模式确定目标；自动匹配模式按文件名匹配。下一轮开始时间及结束时间计算保留。cap / force 的覆盖确认流程保留，自动任务仍保留原有结果确认和下载校验。
cap / force 仅上传测量数据，不推进寿命阶段。Cycles 和 N/O 列沿用现有表格内容。

右侧预览自动匹配的“进度-类型-SN”目标工作表。相同目标的多个文件会阻止提交，避免覆盖。
上传作为后台任务执行，浏览器轮询本地任务状态，不等待整个 Google 写入请求。浏览器可预提交两个文件；后端对同一 Google 文件串行写入（包括不同 SN），等待中的文件显示“待上传”；展示已写入行数与总行数。
“上传未完成文件”和单文件“重试”跳过已成功文件，并从失败任务已确认写入的行恢复。每个 SN/进度先上传 cap、force，成功后再上传 life；测量文件失败时暂停该设备 life，其他设备继续。
修改 SN、进度、模式或文件类型后，对应文件需重新上传；修改下一轮时间只重置 life 文件。
工作台内切换导航保留本次文件队列，刷新页面后需重新选择文件。

上传目标通过 `GET /api/production/aging-validation/gripper-pmi-lifetime/config` 读取服务端固定配置。
目录接口为 `GET .../folders?path=`、`GET .../folder-files?path=`，服务器路径限制在 `LifetimeTestData` 内，不跟随符号链接。`POST .../folder-upload-jobs` 会再次匹配文件名中的 SN、进度和类型；手动 life 读取提交时的文件内容，不因扫描后大小／修改时间变化而拒绝上传，其他类型仍要求扫描信息一致。OT3 手动 life 同样读取当前文件内容，保留路径访问和 32 MB 大小限制。单目录最多扫描 50,000 个条目、10,000 个 CSV。
看板可查看其他 Google 表格，上传始终使用服务端的 `GOOGLE_GRIPPER_PMI_SPREADSHEET_ID` 配置。

### 上传性能与恢复

Gripper 原始数据覆盖上传按 CSV 的实际列数设置目标网格，先缩减多余列再扩展行数，避免 Google 按旧的默认 26 列校验行扩容而触发整个工作簿单元格总量超限。原有分块写入与断点重试保留。若实际数据所需容量仍超限，先检查本工作簿中严格命名的历史 life 原始表（超过 10,000 行且超过 9 列），读取 J 列及之后整个网格的输入值、有效值、公式、备注和数据验证；仅确认全部为空且工作表未受保护时回收多余列。保留 A:I 全部原始数据及行数，不处理设备报告或 cap／force 表。释放空间后只重试一次扩容与原任务上传；无可安全释放空间时，保留明确的容量不足错误，供归档或分表处理。

- 每个文件读取一次表格元数据；创建源表时直接指定所需容量。
- 参考 `production.py` 使用单范围 `values.update`；保持 RAW 和数值转换。初始每块最多 800 行、128 KiB JSON、12,000 单元格，不再从 1.5 MB 大块试错。旧断点中的分块限制也会被收紧，保留已确认行数。
- 写入超时后直接减半行数与字节上限（最低 50 行、16 KiB），不先重复发送同一个大块。其他临时网络错误和 5xx 有最多 4 次单层尝试；429 单独退避 15/30/45 秒，并遵循 Retry-After（最多 60 秒）。
- 工作线程跨文件复用客户端和凭据，上传期间固定代理；只有真实连接故障才清理损坏连接，重复网络故障才考虑备用节点。显式指定参考代理时固定使用该代理，不切入平台节点池。
- 可设置 `PRODUCTION_PLATFORM_LIFETIME_GOOGLE_PROXY_CONFIG=/path/to/googledriver/google_proxy_config.json`，仅寿命上传读取其中的 `proxy`，不会修改进程代理环境变量或其他功能配置。显式代理不受 HTTP(S)_PROXY 环境变量覆盖；未设置时沿用平台代理。
- 单个配置目标使用一个后台工作线程；SQLite 原子任务认领也阻止多个后端进程同时写入同一个 Google 文件。日志记录每块行数、JSON 字节数、实际尝试次数、成功返回耗时及最终文件总耗时，方便实传对比；后台任务旧版本在重启前不会切换策略。
- 已确认的行保存在 `DATA_DIR/lifetime_uploads.sqlite3`，先写新数据，完成后清理旧尾部，最后更新报告阶段。重试不会先清空整表。
- 相同请求标识不会重复创建任务；同一目标工作表已有任务时禁止另一任务覆盖。后续其他任务替换过该目标时，旧任务重试会重写完整数据。
- SQLite 文件需位于后端可写、持久化的本地数据目录。成功后删除存储的文件内容；失败文件保留最多 7 天（提交新任务时清理）。单文件上限 32 MB，队列最多 8 项，文件存储总上限 256 MB。
- 进程异常退出后，首次初始化任务服务会标记中断任务为可重试。浏览器刷新会丢失当前文件队列和任务关联；已提交后台任务继续执行。
- 不支持运行中的任务取消；修改前端配置不会撤销已提交的后台任务。恢复期间不要直接编辑对应源表内容。

任务接口（继承平台登录和 CSRF 校验，任务仅所属账号可查看或重试）：
`POST /api/production/aging-validation/gripper-pmi-lifetime/upload-jobs`、
`GET /api/production/aging-validation/gripper-pmi-lifetime/upload-jobs/{id}`、
`POST /api/production/aging-validation/gripper-pmi-lifetime/upload-jobs/{id}/retry`。

本地验证命令：`node --experimental-strip-types scripts/check-aging-upload.mjs`（在 apps/web-ui 目录），以及
`node --experimental-strip-types scripts/check-aging-folder.mjs`，以及
`uv run --package production-backend pytest -q apps/backend/tests/test_google_sheet_upload.py apps/backend/tests/test_lifetime_upload_jobs.py apps/backend/tests/test_lifetime_upload.py`。

## 使用

输入 Google Sheets URL 或 ID，点击“加载数据源”。默认优先复用缓存；“同步 Google 数据”会绕过缓存读取最新数据，也可开启每 10 分钟自动同步。
Google 账号使用后端现有 `PRODUCTION_PLATFORM_GOOGLE_TOKEN_PATH` 或服务账号配置，账号必须有源表读取权限。
链接里的 gid 用于首次选中设备；仍会汇总整个文件中的设备。
可使用 `?source=<URL编码的Google表格链接>` 分享看板配置；浏览器也会记住最近加载的源表。

看板展示设备数、进行中设备数、全部阶段完成的设备数、累计 Cycles、累计小时、Stalls；
点击设备可查看阶段、时间、爪位移和各阶段 PMI 力/电容数据。

## OT3 实时运行

测试总览新增独立于 Google 数据源的“OT3 实时运行”面板。在“配置监控设备”输入机器名称与 IPv4 地址，点击“保存并监控”；也可点击“导入下载页设备”将当前浏览器之前配置的 OT3 名称/IP 导入。配置在服务器保存，多个登录用户共享，不会自动导入或启用未选定的设备。支持最多 32 台，可修改名称、暂停或移除监控；这些操作不停止 OT3 上的测试。

可在新增设备或每台设备配置行中手动填写 **机器名称、Gripper SN**。点击“保存”后生效并持久化，页面显示“来源：手动配置”；SN 留空恢复自动识别，机器名称留空恢复设备显示名称。手动 SN 绑定当前 session；尚未识别进程时等待首次采集绑定，后续进程重启或日志重置后需点击“确认本轮 SN”重新确认，避免把上一台 Gripper 的进度关联到新批次。接口或日志识别到不同 SN、重复 SN 时仍提示冲突，不自动合并。改名和暂停不会清除已保存的 SN；清除 SN 也不会修改 OT3 硬件条码。

后端每台 OT3 复用老化专属 SSH 连接，以约 3 分钟间隔增量读取 `/data/logs/gripper-lifetime-console.log`。初次读取最多 256 KiB 尾部，记录偏移和末尾校验片段，保留不完整行；处理覆盖、截断、轮转、重新连接以及 PID/启动时刻变化。读取 `/proc` 校验当前寿命测试进程与日志输出文件、`--cycles` 参数，不启动测试、不导入硬件测试模块。每 3 分钟随日志采集直接请求真实 `GET /instruments`（端口 31950）读取 `serialNumber`，不调用条码页面的开发模拟逻辑；HTTP 请求绕过环境代理，外部端口无法访问时通过 SSH 访问设备本机同一接口。若接口自身返回 502，优先回退至已验证当前进程输出日志中的 SN；日志也没有条码时显示待确认，不初始化硬件或重启服务。机器名称优先使用自定义配置；空名称或旧配置仅为系统 hostname 时，读取 `/etc/machine-info` 的 `PRETTY_HOSTNAME`（OT3 显示名称），不存在时回退至系统 hostname。

SN 支持从当前批次日志的 `Gripper SN: GRPV1220240529004`、`Gripper Serial Number = ...`、`gripper_serial_number: ...` 或包含 `_SN-{SN}_progress-...` 的输出文件名中识别。首次/升级采集长日志时额外读取最多 256 KiB 启动段一次，后续仍只读新增内容；不会每次扫描整个日志。日志文件与测试进程输出必须一致，PID/批次变化、日志覆盖或同一批次出现不同 SN 时会清除关联或提示冲突。设备接口可用时交叉校验；502 不再阻止可信日志 SN 参与报告匹配及阶段绑定，页面显示 SN 来源。没有 SN 的日志不推断条码。

进度按 `-> Starting Test Cycle 8713/39000` 解析为“正在执行 8,713 / 39,000，22.34%”。此行不表示第 8,713 次已经完成，最后一轮开始也不算整轮测试完成。初次读到的旧尾部不视为刚发生的进度；收到新的轮次变化后才标记运行中。超过 9 分钟无有效进度显示等待更新（慢循环可延长至 30 分钟）；9 分钟没有有效连接采样显示数据过期。明确的 `Lifetime Test Completed` / `Test Completed` 类结束行与 Traceback 分别显示日志完成和测试异常；未知结束格式或进程退出仅显示待确认，不自动判成功。

阶段优先从包含 `_progress-1_2_life.csv` 等信息的输出文件名识别，**不会仅根据 39000 推断 1/2 Lifetime**。日志没有阶段时，识别 SN 后选择本轮目标阶段并点击“绑定本轮”。绑定验证本轮目标次数（与 `progress_plan` 相同），固定到当前 session 与 SN；进程或批次改变后旧绑定不再生效。SN 只用完整条码匹配，不使用 API 对象 id 或部分字符串。重复 SN、日志与挂载 SN 不同、同一进程换 Gripper、多个寿命进程或输出文件不一致时提示冲突，不自动合并。

前端每约 30 秒读取服务器快照，隐藏标签页暂停轮询；后端继续采集。多人查看共用采集结果，SQLite 租约保证每个 IP 只有一个采集进程。后台启动时恢复已启用设备，关闭时释放连接。默认数据库为 `DATA_DIR/aging_live_progress.sqlite3`，可通过 `PRODUCTION_PLATFORM_AGING_LIVE_DB_PATH` 修改，部署时放在可写的持久化本地目录。服务器须能访问 OT3 的 TCP 22 和 31950。

实时卡片展示机器名称、IP、Gripper SN、当前阶段、轮次、更新时间、预计剩余天数、最近日志及采集期间进度曲线。预计剩余优先采用至少 30 秒的实际进度样本，样本不足时采用 19,500 次/4.09 天基准；日志延迟或停更时不再给出实时估算。建议启动命令使用 `python3 -u -m hardware_testing.scripts.gripper_lifetime_test ...` 避免输出缓冲；监控功能不修改现有启动命令。

同一 SN 唯一匹配且关联可信时，总览状态和阶段矩阵叠加实时运行信息。实时轮次不加到历史 Cycles，Google 公式、历史测量、阶段完成数和上传逻辑保持原样。日志完成只代表本轮结束事件，报告结果继续由原上传流程确认。没有配置实时监控的设备仍显示表格历史状态。

监控接口位于 `/api/production/aging-validation/ot3/monitor`：
`GET /` 获取快照、`PUT /devices` 保存名称/IP/启用状态及可选 `gripper_sn`、`session_id`（SN 字段省略保留原配置，空字符串清除）、`DELETE /devices/{ip}` 移除监控、`POST /devices/{ip}/stage` 绑定本轮阶段，继承平台登录权限和写请求 CSRF 校验。

验证：`uv run --package production-backend pytest -q apps/backend/tests/test_aging_live_progress.py`，前端 `node --experimental-strip-types scripts/check-aging-live.mjs`。

## 动态识别范围

后端从每个 GRID 工作表的 `A1:Q200` 预览识别表头，不依赖设备 SN、工作表名称或固定行号。
当前适配 Gripper 报告的 `Status / Lifetime / SN` 结构，以及代码中列出的中英文同义表头。
PMI 通过 `Lifetime Progress / Avg Force (N)` 表头识别。模板表和原始数据表不计入设备汇总。
超过 500 个工作表时返回明确错误；不支持任意无表头或不同业务结构的表格自动推断。
这是数据驱动的页面渲染，不生成或执行第三方表格中的代码，不调用模型。

每次最多批量读取 50 个范围，避免读取数万行原始 life 数据。后端使用 `DATA_DIR/lifetime_dashboard_cache.sqlite3` 持久化最近 32 个源表快照，默认有效期 600 秒，后端重启后仍可复用。
通过 `PRODUCTION_PLATFORM_LIFETIME_DASHBOARD_CACHE_SECONDS` 调整有效期（30～86400 秒），`PRODUCTION_PLATFORM_LIFETIME_DASHBOARD_CACHE_PATH` 可指定数据库位置。并发同步通过 SQLite 租约合并；刷新失败回退至上次成功数据，普通加载有 60 秒错误冷却，避免反复请求 Google。
浏览器按登录账号与表格 ID 保存最多 4 份快照，重新进入时先显示快照，再向后端确认缓存状态；不能将快照视为实时数据。页面展示缓存来源、读取时间和过期/失败状态。
老化文件上传成功后只让对应源表缓存失效，不自动读取 Google；下次打开总览或手动同步时更新。上传期间发生的缓存失效不会被并发同步覆盖。

总览 UI 包含设备数、累计 Cycles、累计小时和需关注设备卡片。设备列表支持 SN 搜索、状态筛选及排序；需关注包含异常/未知状态、停转记录或公式数据告警，不代表自动判断设备测试不合格。阶段矩阵和单设备报告继续显示真实表格数据，所有筛选均在已加载数据上完成，不触发 Google 请求。

### 图表呈现

- 状态环图统计全部设备，点击状态明细可筛选；设备阶段堆叠条形图跟随当前筛选、搜索和排序，默认展示前 8 台，可展开并滚动查看全部。分段表示各状态阶段数，右侧百分比为阶段完成率，不表示时间比例或循环完成率。
- 阶段矩阵按寿命进度排序，每格同时呈现状态和实际次数；固定设备列与表头，支持横向滚动，缺少的阶段显示“未配置”。
- 单设备趋势图可切换本轮 Cycles 与计划次数对比、输入力/平均力、平均/最大爪位移，以及 S0/S1 Air/Slot 电容。悬停查看数值，点击图例隐藏或显示系列，数据表保留完整记录。
- 趋势按阶段分类展示，不作为真实时间轴；测量纵轴按数据范围缩放。缺失值留空、不连线，真实 0 保留。相同阶段存在多条测量时不取任意一条或相加，图表留空并提示查阅数据表。
- 全部图表复用总览缓存，切换指标与交互不会请求 Google。趋势组件按需加载并随容器尺寸调整，离开页面释放实例。

## 指标口径

- 原始 Cycles 按各阶段记录求和，小时直接汇总 Hours；缺少 Hours 时从分钟或天数换算。
- 缺失值显示 `—`，不把缺失测量解释为 0；公式错误会显示告警。
- 阶段完成率：已完成阶段数 / 识别的阶段数。
- 循环进度：累计 Cycles / 最终寿命目标次数。
- 计划基准：1 Lifetime = 156,000 次；每 19,500 次预计 4.09 天。
- 各轮计划取相邻寿命进度的差值。估算结束时间 = 该轮开始时间 + 预计天数。
- 估算值与 Google 表内结束时间分开展示，不替换或写回公式和数据。
- PMI 表按阶段展示平均力、爪位移和 S0/S1 电容；无规格阈值时不自动判断产品合格与否。

接口：`GET /api/production/aging-validation/gripper-pmi-lifetime/dashboard?source=<URL或ID>&refresh=true`。
继承平台登录权限；所有 Google 操作为只读。


## 本轮自动下载和上传

执行脚本页选择标准寿命模板，配置阶段/参数，按需勾选“本轮完成后自动下载并上传”，勾选时可填写服务器子目录。勾选和未勾选都由后台辅助脚本启动与跟踪，并显示在“本轮执行任务”面板。未勾选时不访问 Google 表格、不下载和上传数据；仅在确认本轮成功退出后显示“测试完成（未自动上传）”。勾选时保留原有报告表启动前检查、结果校验及自动上传。后台根据冻结的标准参数生成独立任务，不执行页面展示字段中的自由命令。确认目标和参数后提交即可关闭浏览器；测试总览及脚本页每 30 秒展示本人任务状态。

每台机器一个持久任务，冻结 SN、名称、阶段、参数和目标表格 ID；相同请求不重复创建，活动任务锁定 IP 和 SN。启动前确认目标 SN 工作表可读，随后在 OT3 `/data/logs/aging-validation/<task_id>/` 写入专用包装脚本和原子状态文件。正常寿命测试仍输出到标准 console 日志，以兼容现有监控；结束后归档到任务目录。包装脚本保存进程身份、退出码及任务 ID，只有当前任务退出码为 0 才进入下载阶段。进度最后一轮开始、进程失联或未知退出不会被视为成功。

自动任务通过日志 `FILE PATH` / `FILE NAME` 找到该轮 life CSV，限定在 `/data/testing_data/gripper_lifetime_test` 内，不选择“最新目录”。分两次采样确认文件大小和修改时间稳定后，下载至 `LifetimeTestData/<子目录>/<SN>/<阶段>/<task_id>/` 的 `.part` 文件；比较远端重读校验值和本地 SHA256、检查 CSV 格式后原子落盘。单文件上限 32 MB，超限或文件不唯一进入“需要处理”，不截断上传。

上传复用现有持久分块任务，固定请求标识为自动任务 ID，记录上传任务 ID 供重启恢复。自动任务传入 `advance_next_stage=False`：只更新当前轮，不要求下一轮开始时间，也不会修改下一轮状态、Cycles 公式或 N/O 列；原手动上传默认行为保留。Google 缓存按原成功失效逻辑更新。

状态记录在 `DATA_DIR/aging_automation.sqlite3`，启动后恢复，租约过期后其他进程接管。启动请求不确定时只核对状态，不盲目重新启动。连接/下载异常按 1/5/15 分钟退避，超过限制暂停；上传错误最多自动恢复三次已有任务。可在“需要处理”状态重试当前步骤；“结束自动处理”不会停止 OT3 上的进程。Google 写入权限、token 或文件配置错误仍需处理后再重试；启动前的表格读取检查不等于写入权限保证。

本版只执行本轮 life，任务上传完成后不再采集该任务，不执行下一轮或 cap/force。现有设备常规监控开关独立。测试使用模拟 OT3 文件与 Google 上传队列验证完整流程，没有启动实机寿命测试或写入真实表格。
