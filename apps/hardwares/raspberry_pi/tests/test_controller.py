import csv
import os
from pathlib import Path
import subprocess
import sys


HARDWARE = Path(__file__).resolve().parents[2]


def test_standalone_simulation(tmp_path):
    archive = tmp_path / "controller.tar.gz"
    subprocess.run(["make", "raspberry-pi-build", f"PI_ARCHIVE={archive}"], cwd=HARDWARE, check=True)
    subprocess.run(["tar", "-xzf", archive], cwd=tmp_path, check=True)
    files = [path for path in tmp_path.rglob("*") if path.is_file() and path != archive]
    template = tmp_path / "raspberry_pi/parallelism-controller.service.in"
    assert template in files and (tmp_path / "raspberry_pi/deploy.py") in files
    assert all(path == template or path.suffix == ".py" or path.name in {"requirements.txt", "leveling_config.json"}
               for path in files)
    assert not (tmp_path / "src/opentonrs_api/testing_data_files.py").exists()
    subprocess.run(
        [sys.executable, "-m", "raspberry_pi", "test", "--test", "all", "--simulate"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": "src"}, check=True, timeout=20,
    )
    report, = (tmp_path / "simulation/testing_data").glob("*.csv")
    with report.open(newline="") as source:
        results = {row[1]: row[2] for row in csv.reader(source) if row and row[0] == "0"}
    for test in ("z", "ch8", "ch96", "gripper"):
        assert results[f"{test}_leveling_test"] == "PASS"
    assert not (tmp_path / "testing_data").exists()
