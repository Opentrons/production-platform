import argparse
import asyncio
import sys
from ipaddress import IPv4Address
from pathlib import Path

from .leveling import TESTS, run_tests
from .usb_fixture import usb_ports


def main() -> int:
    parser = argparse.ArgumentParser(description="Raspberry Pi 平行度测试")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fixtures", help="列出 USB 串口，不发送命令")
    server = commands.add_parser("serve", help="启动平行度控制器 HTTP 和 UDP 发现服务")
    server.add_argument("--simulate", action="store_true")
    server.add_argument("--port", action="append", default=[], help="固定 USB 治具路径")
    test = commands.add_parser("test", help="执行单项平行度测试，all 仅限模拟")
    test.add_argument("--test", required=True, choices=(*TESTS, "all"))
    test.add_argument("--simulate", action="store_true")
    test.add_argument("--robot-ip", type=IPv4Address)
    test.add_argument("--robot-sn", type=str.strip)
    test.add_argument("--operator-name", default="")
    test.add_argument("--port", action="append", default=[], help="USB 串口路径，双治具分别指定")
    test.add_argument("--output-dir", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn
        from .server import create_app

        uvicorn.run(create_app(args.simulate, args.port), host="0.0.0.0", port=8080)
        return 0
    if args.command == "fixtures":
        ports = usb_ports()
        print("\n".join(ports) or "未发现 USB 串口")
        return 0 if ports else 1
    if args.test == "all" and not args.simulate:
        parser.error("各项实机测试需要更换治具，请逐项运行")
    if not args.simulate and not (args.robot_ip and args.robot_sn):
        parser.error("实机测试需要 --robot-ip 和 --robot-sn")
    if args.test == "z" and not args.simulate and not sys.stdin.isatty():
        parser.error("Z Stage 需要交互终端确认螺丝调节，请使用 ssh -t")
    status = asyncio.run(run_tests(
        args.test, str(args.robot_ip or "simulator"), args.robot_sn or "SIM-PI",
        args.operator_name, args.port, args.output_dir, args.simulate,
    ))
    print(f"{args.test}: {status}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
