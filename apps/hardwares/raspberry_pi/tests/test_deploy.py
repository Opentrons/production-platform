from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from raspberry_pi import deploy


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    root = tmp_path / "controller"
    stage = root / ".upload.12345678"
    stage.mkdir(parents=True)
    shutil.copytree(Path(deploy.__file__).parent, stage / "raspberry_pi",
                    ignore=shutil.ignore_patterns("dist", "__pycache__", "tests"))
    (stage / "src").mkdir()
    monkeypatch.setattr(deploy, "UNIT", tmp_path / deploy.SERVICE)
    monkeypatch.setattr(deploy, "ENV_FILE", tmp_path / "controller.env")
    monkeypatch.setattr(deploy.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="tester"))
    monkeypatch.setattr(deploy, "health", lambda: {"job_status": "idle"})
    monkeypatch.setattr(deploy, "wait_ready", Mock())
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[:2] == ["systemctl", "show"]:
            return SimpleNamespace(stdout="loaded" if deploy.UNIT.exists() else "not-found")
        if command[:2] == ["sudo", "install"]:
            shutil.copyfile(command[-2], command[-1])
        if command[:2] == ["sudo", "cat"]:
            return SimpleNamespace(stdout=deploy.ENV_FILE.read_text(), returncode=0)
        return SimpleNamespace(returncode=0 if deploy.UNIT.exists() else 3)

    monkeypatch.setattr(deploy.subprocess, "run", run)
    monkeypatch.setattr(deploy.subprocess, "check_output", lambda *args, **kwargs: deploy.ENV_FILE.read_text())
    return stage, root, commands


def test_install_and_update_preserve_identity_and_mode(deployment, capsys):
    stage, root, commands = deployment
    deploy.deploy(stage, root, SimpleNamespace(mode="simulate", network="192.168.8.0/24", init_clone=False))
    config = deploy.ENV_FILE.read_text()
    assert "PARALLELISM_NETWORK=192.168.8.0/24" in config
    key = config.splitlines()[0].split("=")[1]
    assert len(key) == 64
    assert "User=tester" in deploy.UNIT.read_text()
    assert ["sudo", "systemctl", "enable", deploy.SERVICE] in commands
    assert ["sudo", "systemctl", "restart", deploy.SERVICE] in commands
    assert any(command[:4] == ["sudo", "install", "-m", "600"] for command in commands)
    deploy.deploy(stage, root, SimpleNamespace(mode="auto", network="", init_clone=False))
    assert "serve --simulate" in deploy.UNIT.read_text()
    deploy.wait_ready.assert_called_with(True)
    deploy.deploy(stage, root, SimpleNamespace(mode="live", network="", init_clone=False))
    assert "--simulate" not in deploy.UNIT.read_text()
    deploy.wait_ready.assert_called_with(False)
    assert deploy.ENV_FILE.read_text() == config
    assert key not in capsys.readouterr().out and key not in str(commands)


def test_clone_replaces_only_key_and_next_upload_preserves_it(deployment, capsys):
    stage, root, commands = deployment
    original = "0123456789abcdef" * 4
    settings = "PARALLELISM_NETWORK=192.168.8.0/24\nOTHER=unchanged\n"
    deploy.ENV_FILE.write_text(f"PARALLELISM_API_KEY={original}\n{settings}")
    deploy.UNIT.write_text("serve --simulate")
    deploy.deploy(stage, root, SimpleNamespace(mode="auto", network="", init_clone=True))
    updated = deploy.ENV_FILE.read_text()
    assert updated.startswith(settings)
    assert updated.count("PARALLELISM_API_KEY=") == 1 and original not in updated
    key = updated.split("PARALLELISM_API_KEY=")[1].strip()
    assert len(key) == 64
    deploy.wait_ready.assert_called_with(True)
    deploy.deploy(stage, root, SimpleNamespace(mode="auto", network="", init_clone=False))
    assert deploy.ENV_FILE.read_text() == updated
    output = capsys.readouterr().out + str(commands)
    assert original not in output and key not in output


@pytest.mark.parametrize("init_clone", [True, False])
def test_busy_controller_is_not_restarted(deployment, monkeypatch, init_clone):
    stage, root, commands = deployment
    deploy.UNIT.touch()
    monkeypatch.setattr(deploy, "health", lambda: {"job_status": "waiting_adjustment"})
    with pytest.raises(SystemExit, match="busy"):
        deploy.deploy(stage, root, SimpleNamespace(mode="auto", network="", init_clone=init_clone))
    assert not (root / "src").exists()
    assert ["sudo", "systemctl", "restart", deploy.SERVICE] not in commands


def test_active_without_health_is_not_success(monkeypatch):
    monkeypatch.setattr(deploy.subprocess, "run", Mock(return_value=SimpleNamespace(returncode=0)))
    monkeypatch.setattr(deploy, "health", Mock(side_effect=ConnectionRefusedError()))
    monkeypatch.setattr(deploy, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 1, 32]), sleep=Mock()))
    with pytest.raises(SystemExit, match="not ready"):
        deploy.wait_ready(False)
