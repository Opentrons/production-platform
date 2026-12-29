import argparse
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from ipaddress import IPv4Network
from urllib.request import ProxyHandler, build_opener


SERVICE = "parallelism-controller.service"
UNIT = Path("/etc/systemd/system") / SERVICE
ENV_FILE = Path("/etc/parallelism-controller.env")
HEALTH = "http://127.0.0.1:8080/health"


def health():
    with build_opener(ProxyHandler({})).open(HEALTH, timeout=2) as response:
        data = json.load(response)
    if not isinstance(data, dict) or data.get("service") != "parallelism-automation" or data.get("ok") is not True:
        raise ValueError("Unexpected service on port 8080")
    return data


def check_idle():
    if subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0:
        try:
            state = health().get("job_status")
        except (OSError, ValueError) as exc:
            raise SystemExit("Cannot verify controller is idle; deployment stopped") from exc
        if state not in {"idle", "succeeded", "failed", "cancelled"}:
            raise SystemExit(f"Controller busy ({state}); wait for the test to finish")


def environment(existing, network, *, init_clone=False):
    lines = existing.splitlines()
    if init_clone:
        lines = [line for line in lines if not line.startswith("PARALLELISM_API_KEY=")]
    keys = [line.partition("=")[2] for line in lines if line.startswith("PARALLELISM_API_KEY=")]
    if not keys:
        lines.append("PARALLELISM_API_KEY=" + secrets.token_hex(32))
    elif len(keys) != 1 or not re.fullmatch(r"[!-~]{16,256}", keys[0].strip("'\"")):
        raise ValueError("Check PARALLELISM_API_KEY in the existing service environment")
    if network or not any(line.startswith("PARALLELISM_NETWORK=") for line in lines):
        subnet = IPv4Network(network or "192.168.6.0/24")
        if not subnet.is_private or subnet.prefixlen < 24:
            raise ValueError("Expected a private /24 or smaller network")
        lines = [line for line in lines if not line.startswith("PARALLELISM_NETWORK=")]
        lines.append(f"PARALLELISM_NETWORK={subnet}")
    return "\n".join(lines) + "\n"


def install(content, destination, mode):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8") as source:
        source.write(content)
        source.flush()
        subprocess.run(["sudo", "install", "-m", mode, source.name, str(destination)], check=True)


def wait_ready(simulate):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0:
            try:
                data = health()
                if data.get("simulated") is simulate:
                    print(f"{SERVICE}: active, HTTP ready, device={data['device_id']}, simulated={simulate}")
                    return
            except (OSError, ValueError):
                pass
        time.sleep(1)
    subprocess.run(["systemctl", "--no-pager", "--full", "status", SERVICE])
    raise SystemExit(f"Controller not ready. Check sudo journalctl -u {SERVICE} -n 50")


def deploy(stage, root, args):
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10 or newer required")
    if not re.fullmatch(r"[/a-zA-Z0-9_. -]+", str(root)) or str(root) == "/":
        raise SystemExit("Use a dedicated install directory with a simple absolute path")
    user = pwd.getpwuid(os.getuid()).pw_name
    if user == "root":
        raise SystemExit("Deploy as a regular Raspberry Pi user with sudo access")
    subprocess.run(["sudo", "-v"], check=True)
    state = subprocess.run(["systemctl", "show", SERVICE, "-p", "LoadState", "--value"],
                           stdout=subprocess.PIPE, text=True).stdout.strip()
    if state not in {"loaded", "not-found"}:
        raise SystemExit(f"Cannot update unit in state: {state}")
    print("Updating" if state == "loaded" else "Creating", SERVICE)
    check_idle()
    previous = UNIT.read_text() if UNIT.exists() else ""
    simulate = args.mode == "simulate" or (args.mode == "auto" and "serve --simulate" in previous)
    existing = ""
    if ENV_FILE.exists():
        existing = subprocess.check_output(["sudo", "cat", str(ENV_FILE)], text=True)
    config = environment(existing, args.network, init_clone=args.init_clone)
    template = (stage / "raspberry_pi/parallelism-controller.service.in").read_text()
    unit = (template.replace("@RUN_USER@", user).replace("@WORKING_DIRECTORY@", str(root))
            .replace("@MODE@", " --simulate" if simulate else ""))
    python = str(root / ".venv/bin/python")
    subprocess.run([sys.executable, "-m", "venv", ".venv"], check=True)
    subprocess.run([python, "-m", "pip", "install", "-r", "raspberry_pi/requirements.txt"], cwd=stage, check=True)
    subprocess.run([python, "-B", "-c", "import uvicorn, raspberry_pi.server"], cwd=stage,
                   env={**os.environ, "PYTHONPATH": "src"}, stdout=subprocess.DEVNULL, check=True)
    check_idle()
    for directory in ("raspberry_pi", "src"):
        shutil.copytree(stage / directory, root / directory, dirs_exist_ok=True)
    install(config, ENV_FILE, "600")
    install(unit, UNIT, "644")
    for command in (["daemon-reload"], ["enable", SERVICE], ["restart", SERVICE]):
        subprocess.run(["sudo", "systemctl", *command], check=True)
    wait_ready(simulate)
    if args.init_clone:
        print("New pairing key installed. If registration fails, retry with make raspberry-pi-code.")
    elif not existing:
        print(f"New device key stored in {ENV_FILE}. Run make raspberry-pi-code to register this controller.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--network", default="")
    parser.add_argument("--init-clone", action="store_true")
    parser.add_argument("--mode", choices=("auto", "simulate", "live"), default="auto")
    args = parser.parse_args()
    stage = Path(__file__).resolve().parents[1]
    root = Path.cwd()
    if stage.parent != root or not re.fullmatch(r"\.upload\.[a-zA-Z0-9]{8}", stage.name):
        raise SystemExit("Use make raspberry-pi-upload")
    try:
        with (root / ".deploy.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            deploy(stage, root, args)
    finally:
        shutil.rmtree(stage)


if __name__ == "__main__":
    main()
