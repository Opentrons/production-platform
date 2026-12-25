# Productions Hardwares

The `productions-hardwares` application contains the production hardware executable and all hardware-facing code:

- `src/devices`: device implementations
- `src/drivers`: serial, SSH, socket, sound, and protocol drivers
- `src/cli`: application entry points, argument parsing, prompts, and terminal UI
- `src/opentonrs_api`: robot HTTP, maintenance, protocol, and hardware-control APIs
- `src/gravimetric_testing`: gravimetric utilities
- `src/leveling_testing`: leveling test workflows, fixtures, models, and reports
- `src/modules_testing`: module diagnostics
- `src/resources`: packaged specifications, keys, and sounds
- `src/tools`: manual manufacturing utilities
- `raspberry_pi`: Raspberry Pi USB fixture drivers, leveling entry point, and deployment commands

```bash
uv run --package productions-hardwares productions-hardwares
make hardware
make hardware-test
make hardware-build
```

## Leveling and Jog OT3

The leveling menu writes Gantry, Z stage, 8-channel pipette, 96-channel pipette,
and Gripper parallelism results into one robot/day CSV report. Gantry leveling
also records the four gauge heights, their maximum difference, and Deck Slot.

Run the standalone maintenance jog from the main menu, alongside Leveling Test,
or directly:

```bash
uv run --package productions-hardwares productions-hardwares jog \
  --robot-ip 192.168.6.1 --mount left
```

Jog controls are `W/A/S/D` for X/Y, `I/K` for Z, `-/+` for step size, and
`Q` or Enter to return. The single-key reader supports Windows and macOS.

## Raspberry Pi 平行度测试

树莓派通过 USB 连接下位机，通过网络控制 OT3。上传代码：

```bash
cd apps/hardwares
make raspberry-pi-upload PI_HOST=pi@raspberrypi.local
make raspberry-pi-code PI_HOST=pi@raspberrypi.local
```

克隆工装首次接入使用 `make raspberry-pi-init PI_HOST=opentrons@新树莓派IP`，生成并登记新配对码。普通更新用 `raspberry-pi-upload` 保留原码。更多参数见 [树莓派部署说明](raspberry_pi/README.md)。
