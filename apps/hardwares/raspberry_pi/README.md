# 树莓派平行度控制器

树莓派通过 USB 连接治具，直接调用 OT3 HTTP 接口。复用电脑端的串口驱动、四项测试、点位补偿及 CSV 报告。支持本地命令行或平台远程控制，不能同时使用两种方式控制同一工位。

## 上传

在仓库根目录或 `apps/hardwares` 执行。树莓派需启用 SSH，安装 Python 3.10+、venv、tar，并确保登录用户有串口访问权限。首次安装依赖需要访问 Python 包源。

```sh
export PI_HOST=pi@raspberrypi.local
make raspberry-pi-upload
make raspberry-pi-fixtures
```

把 `PI_HOST` 换成实际用户名和主机名或 IP。默认在登录用户的家目录下创建 `productions-hardwares`，可通过 `PI_DIR` 指定其他可写目录，通过 `PI_PYTHON` 选择 Python。

上传命令按 `manifest.txt` 打包，先解包到临时目录，检查 `parallelism-controller.service` 和任务状态，安装虚拟环境依赖，再创建或更新服务，设置开机自启并重启。只有 systemd 为 `active` 且本机 HTTP 8080 的 `/health` 在 30 秒内返回正确模式，才报告成功。现有服务忙碌或无法确认空闲时会中止更新。若 8080 已有手动启动的服务，请先安全结束测试并关闭手动进程。

首次部署默认启动实机服务，不会自动开始测试。建议首次联调用 `PI_MODE=simulate`。后续上传保留现有模式、密钥、网段和报告。使用 `PI_MODE=live` 切回实机，`PI_NETWORK=192.168.6.0/24` 可指定网段。

如果 SSH 用户需要输入 sudo 密码，上传命令会分配终端并提示输入。树莓派用户需要有 sudo 权限，并加入 `dialout` 组：

```sh
sudo usermod -aG dialout "$USER"
```

上传后可检查服务：

```sh
make raspberry-pi-status PI_HOST=pi@192.168.6.39
```

## 初始化克隆工装

复制 SD 卡后，先确认新树莓派使用独立 IP，且没有测试正在运行。只在克隆机首次接入时执行（示例地址请替换成新树莓派的实际 IP）：

```sh
make raspberry-pi-init PI_HOST=opentrons@192.168.6.40
```

必须在命令行指定 `PI_HOST`。核对目标后输入 `yes`，命令会上传代码、替换克隆来的设备密钥、重启服务并向平台登记新配对码。默认保留原来的网段和实机/模拟模式，不改硬件 ID，也不删除原工装的登记信息。

每次初始化都会换码。若服务已启动但登记失败，只需执行 `make raspberry-pi-code PI_HOST=opentrons@192.168.6.40` 重试登记。后续代码更新使用 `make raspberry-pi-upload`，不要再次初始化。

## 接入 Productions Testing

1. 先更新平台前后端。在电脑执行以下命令上传并登记控制器。已有实机保留原模式；首次联调可追加 `PI_MODE=simulate`。

   ```sh
   make raspberry-pi-upload raspberry-pi-code PI_HOST=opentrons@192.168.6.39
   ```

2. 单独执行 `make raspberry-pi-code PI_HOST=opentrons@192.168.6.39` 可重复登记并显示同一个配置码。命令通过 SSH 读取设备密钥，核对运行中服务的配置码，再通过 SSH 将密钥传给平台登记程序。按提示输入树莓派 sudo 密码，不需要手工复制密钥、编辑环境变量或重启后端。服务器地址、用户、端口和路径复用根目录 Makefile 的 `REMOTE_*` 配置，使用 SSH 密钥登录服务器时设置 `REMOTE_PASSWORD=`。

   配置码由首次安装时生成的设备密钥派生。保留树莓派的 `/etc/parallelism-controller.env` 和服务器的 `apps/backend/data/parallelism-controllers.sqlite3`（权限 600），普通更新只需执行 `make raspberry-pi-upload`，不会改变配置码。请勿将同一密钥克隆到多台设备。旧控制器仍可使用 `PARALLELISM_CONTROLLERS` 固定 IP 配置。

3. 打开 **测试管理 → 平行度测试 → 发现设备**，选择对应配置码并点击 **重命名**，例如「8CH 工位 1」。别名对所有用户生效，留空保存恢复默认名称。下次可搜索别名选中控制器，IP 改变或重复登记不会影响别名。发现使用 UDP 4210 和 HTTP 8080，平台核验配置码和设备身份后才允许控制。联调时确认标有“模拟”后再启动测试。
4. 验证后运行 `make raspberry-pi-upload PI_HOST=pi@192.168.6.39 PI_MODE=live`。不要再手动启动第二个服务。平台和控制器使用相同的 `PARALLELISM_NETWORK`。控制器 HTTP 为明文，仅允许隔离工位网络中的平台访问。每个控制器只保留最后一次任务状态，重启后清空。

Z Stage 调节时监看右侧 C2 差值，达到 ≤ 0.030 mm 并确认手已离开后才点击继续。关闭网页不会取消任务；取消仅在控制器检查点生效，不是急停。

## 测试历史和汇总

在平台平行度测试页右上角点击时钟，可查看进行中的任务和历史测点。平台后端在页面关闭后仍会轮询已启动的任务。生产环境将结果保存到 MongoDB 的 `parallelism_history`，同一 Robot SN 同一项目启动复测即替换旧记录，实机和模拟分开保存。树莓派和平台均需更新；旧版控制器未回传的原始报告无法从测点推算补齐。

“原版 CSV”下载本次结束时树莓派生成的文件；“汇总 CSV”按条码组合各工位最新的 Z Stage、8CH、96CH 和 Gripper 数据。四项都已执行完成且测点和 CSV 校验通过时，才能手动上传。测量超差保留 FAIL，执行失败、中断或取消不能替代完整数据。Gantry 不属于这四项；含 Gantry 的原始模板仍遵循原有总判定规则。

上传使用平台 Google Drive 授权。可在后端配置 `PARALLELISM_DRIVE_FOLDER_ID` 指定文件夹，未设置则使用授权账号的默认目录。文件 ID 保存在 MongoDB 的 `parallelism_drive`，同条码复测后再次上传会更新对应文件。

## 命令行运行

`make raspberry-pi-fixtures` 仅列出 USB 串口。确认治具、机器人型号、工作区及急停状态后再执行单项实机测试，命令会触发机器人运动：

```sh
make raspberry-pi-run TEST=ch8 ROBOT_IP=192.168.6.15 ROBOT_SN=FLX... OPERATOR_NAME=Andy PI_PORTS="/dev/ttyUSB0 /dev/ttyUSB1"
```

- `z`、`ch8`：连接左右两个治具，通过 `GetMount` 识别方向。Z Stage 需要在交互终端确认调节。
- `ch96`、`gripper`：连接单个治具，不发送 `GetMount`。
- 仅当 USB 串口数与所需治具数完全一致时可省略 `PI_PORTS`。建议指定稳定的 `/dev/serial/by-id/...` 路径。运动前会检查 `GetVolt` 响应。
- 实测报告位于远端安装目录的 `testing_data/`。退出码 0 表示本次测试通过。CSV 沿用包含 Gantry 的总表规则，未做 Gantry 时整体可能仍为 PENDING。

## 离线验证

本地执行 `make raspberry-pi-test` 验证 USB 识别和四项模拟，`make raspberry-pi-build` 生成独立部署包 `raspberry_pi/dist/parallelism.tar.gz`。上传后也可在树莓派安装目录执行：

```sh
PYTHONPATH=src .venv/bin/python -m raspberry_pi test --test all --simulate
```

`all` 只允许模拟，报告写入 `simulation/testing_data/`。
