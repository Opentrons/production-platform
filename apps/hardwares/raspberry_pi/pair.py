import getpass
import hashlib
import json
import os
import re
import shlex
import subprocess


SSH = ["ssh", "-T", "-o", "ConnectTimeout=8"]


def read_controller(host):
    command = [*SSH, "--", host]
    health = subprocess.check_output(
        [*command, "curl --noproxy '*' -fsS --max-time 4 http://127.0.0.1:8080/health"], text=True,
    )
    info = json.loads(health)
    if info.get("service") != "parallelism-automation" or not info.get("config_code"):
        raise SystemExit("Update the controller first with make raspberry-pi-upload PI_HOST=" + host)
    read_key = "grep '^PARALLELISM_API_KEY=' /etc/parallelism-controller.env"
    result = subprocess.run([*command, "sudo -n " + read_key], capture_output=True, text=True)
    if result.returncode:
        password = getpass.getpass(f"{host} sudo password: ")
        result = subprocess.run([*command, "sudo -S -p '' " + read_key], input=password + "\n",
                                capture_output=True, text=True, check=True)
    key = result.stdout.strip().removeprefix("PARALLELISM_API_KEY=").strip("'\"")
    code = "PI-" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()
    if not re.fullmatch(r"[!-~]{16,256}", key) or code != info["config_code"]:
        raise SystemExit("The running controller does not match its configuration. Registration stopped.")
    return key, code


def main():
    host = os.environ.get("PAIR_PI") or "pi@raspberrypi.local"
    password = os.environ.pop("PAIR_PASSWORD", "")
    server = os.environ["PAIR_SERVER"]
    root = shlex.quote(os.environ["PAIR_ROOT"])
    remote = f"cd {root} && PYTHONPATH=apps/backend/src .venv/bin/python -m modules.parallelism_registry"
    command = [*SSH, "-p", os.environ["PAIR_PORT"], "--", server, remote]
    environment = os.environ.copy()
    if password:
        command = ["sshpass", "-e", *command]
        environment["SSHPASS"] = password
    key, code = read_controller(host)
    stored = subprocess.check_output(command, input=key + "\n", text=True, env=environment)
    if stored.strip() != code:
        raise SystemExit("Registration could not be verified.")
    print(f"{host} → {server} · 配置码 {code} 已登记")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise SystemExit(f"Controller registration failed: {exc}") from None
