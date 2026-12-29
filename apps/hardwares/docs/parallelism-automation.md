# 平行度自动化接口 v1

参见[树莓派部署与配对](../raspberry_pi/README.md)。测试平台负责发现设备和转发请求；树莓派负责测试顺序、OT3 HTTP、下位机 USB 串口及判定。
只在隔离的工位局域网使用。设备 HTTP 为明文；平台不要将密钥放入浏览器代码或 URL。

## 发现与参数

默认向 `192.168.6.255:4210` UDP 广播 `PARALLELISM_DISCOVERY_V1`。设备单播返回
`protocol=parallelism-discovery-v1`、`device_id`、`config_code`、`model`、`firmware` 和 `capabilities`。IP 取自响应源地址。
平台也可通过已知 IP 读取 HTTP 8080 的 `GET /health`、`GET /api/v1/device`、`GET /api/v1/leveling/profiles`（测试选项、点数、是否需要人工确认）。

| test | 点数 | 测量顺序 | 判定上限 |
| --- | ---: | --- | --- |
| z_leveling_test | 13 | 右 A1–D3，左 C2 | 0.25 mm |
| ch8_leveling_test | 4 | 右 A2/C1/C3，左 C1 | 0.25 mm |
| ch96_leveling_test | 10 | 左 Y、X 各 A2/C1/C3；Z 为 A2/D1/D3/C2 | X、Y 0.25 mm，Z 0.35 mm |
| gripper_leveling_test | 3 | 左 C2 的 X/Y/Z | 0.50 mm |

## 任务

平台使用签名请求，本地客户端通过 `X-Device-Key` 鉴权。启动前确认 OT3 型号、治具、行程、急停及工作区。
平台只选择树莓派内置测试路径，不允许指定坐标、速度或任意 OT3 命令。请勿自动重发启动请求。

```sh
base=http://192.168.6.42:8080/api/v1/leveling
curl -H "X-Device-Key: $PARALLELISM_API_KEY" -H "Content-Type: application/json" \
  -d '{"robot_ip":"192.168.6.15","test":"ch96_leveling_test","robot_sn":"FLX...","operator_name":"Andy","max_attempts":3}' \
  "$base/run"
```

必填：工位网段内的 OT3 IPv4 地址、测试名、条码。选填：操作员、每点最大尝试次数（1–3，默认 3）。
返回 HTTP 202 和 `job_id`，忙时 409，参数错误 422，鉴权失败 403。一次只运行一项，平台发起的任务由后端保存历史。

- `GET /api/v1/leveling/jobs/{job_id}`：建议每秒轮询。返回 `status`、`point_index`（从 0 开始）、`total_points`、`attempt`、`error` 和 `result`。
- Z 项先进入右 C2 的 `waiting_adjustment`。展示 `result.adjustment_diff_mm`，操作者调整螺丝、离开运动区域后发 `POST /api/v1/leveling/jobs/{job_id}/confirm`。差值大于 0.03 mm 时返回 409，不会自动继续。
- `succeeded` 表示流程完成，**不等于通过**。判定取 `result.passed`。每项 `result.measurements` 含 point、mount、direction、attempts、channels、adjusted_values、difference、tolerance、pass。
- `POST /api/v1/leveling/jobs/{job_id}/cancel` 请求停止后续步骤，**不能代替急停**。当前 OT3 请求可能仍在执行。终态 `failed` 或 `cancelled` 均需检查机械位置。
- 树莓派不会因网页关闭而自动停止。不要在运行中更换夹具。

## 本地客户端

在仓库根目录设置环境变量 `PARALLELISM_API_KEY` 后使用：

```sh
make -C apps/hardwares parallelism-discover
uv run --package productions-hardwares productions-hardwares parallelism --device-ip 192.168.6.42 --robot-ip 192.168.6.15 --robot-sn FLX... --test ch8_leveling_test --operator-name Andy
```

在无设备环境运行 `make raspberry-pi-test`，验证树莓派控制器和四项模拟测试。
