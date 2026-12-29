import hashlib
import json
from types import SimpleNamespace

import pytest

from raspberry_pi import pair


def test_code_registration_over_ssh(monkeypatch, capsys):
    key = "device-key-for-pairing"
    code = "PI-" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()
    for name, value in {"PI": "tester@pi", "SERVER": "root@platform", "PORT": "22",
                        "ROOT": "/opt/production-platform", "PASSWORD": ""}.items():
        monkeypatch.setenv("PAIR_" + name, value)
    calls = []

    def output(command, **kwargs):
        calls.append(command)
        if "tester@pi" in command:
            return json.dumps({"service": "parallelism-automation", "config_code": code})
        assert "root@platform" in command and kwargs["input"] == key + "\n"
        return code + "\n"

    def read(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=f"PARALLELISM_API_KEY={key}\n")

    monkeypatch.setattr(pair.subprocess, "check_output", output)
    monkeypatch.setattr(pair.subprocess, "run", read)
    pair.main()
    result = capsys.readouterr().out
    assert code in result and key not in result and key not in str(calls)
    code = "PI-0000000000000000"
    with pytest.raises(SystemExit, match="does not match"):
        pair.read_controller("tester@pi")
