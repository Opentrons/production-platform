from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from modules.uploads.handler.parsers.csv_common import parse_operator_kind
from modules.uploads.handler.product_catalog import (
    get_oem_type_from_text,
    get_upload_config_key,
    get_upload_config_key_from_metadata,
    get_upload_handler_config,
)
from modules.uploads.handler.uploaders.common import UploadCommonMixin
from modules.uploads.handler.uploaders.spreadsheet_uploader import SpreadsheetUploader

UPLOAD_CONFIG_DIR = (
    Path(__file__).resolve().parents[1] / "src" / "modules" / "uploads" / "handler" / "configs"
)
CONFIG_NAMES = ["upload_debug.yaml", "upload_production.yaml"]
GRIPPER_KEY = "gripper_update_assembly_qc"
TEMPLATE_ID = "1LH82dCtNWpYfItDntB5uVEnX_0wLkoQk3WDf9C238Rk"
TRACKER_ID = "1uUQz8RUBAB5GklEpdvsEFCFkCLqKTXN2HeNMjrFOVWc"


def col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def num(s: str) -> int:
    n = 0
    for c in s:
        n = n * 26 + ord(c) - 64
    return n


def load_entry(config_name: str, key: str = GRIPPER_KEY) -> dict:
    data = yaml.safe_load((UPLOAD_CONFIG_DIR / config_name).read_text(encoding="utf-8"))
    return data[key][0]


# Headers captured read-only from the live sheets on 2026-12-10.
# Template row 3 B:AQ; tracker row 3 M:BB (Opentrons / Milipore / BD diagnostic block).
TEMPLATE_HEADERS_B_AQ = (
    "Link,SN,OperatorName,Commit Hash,Firmware Version,Test Results,Faliures,MOUNT,PROBE,"
    "WIDTH,FORCE,0.3-50,0.4-50,0.67-50,No-Probe,Probe-Deck,Probe-Difference,Results,"
    "No-Probe,Probe-Deck,Probe-Difference,Results,x,z,Results,10N,15N,20N,Results,"
    "10N,15N,20N,Results,5N,15N,20N,Results,5N,10N,15N,20N,Results"
).split(",")
TRACKER_HEADERS_M_BB = (
    "Link,SN,OperatorName,Commit Hash,Firmware Version,Test Results,Faliures,MOUNT,PROBE,"
    "WIDTH,FORCE,0.3-50,0.4-50,0.67-50,No-Probe,Probe-Deck,Probe-Difference(>7),Results,"
    "No-Probe,Probe-Deck,Probe-Difference(>7),Results,x(<=2),z(<=2),Results,10N,15N,20N,"
    "Results,10N,15N,20N,Results,10N,15N,20N,Results,5N(±40%),10N(±20%),15N(±20%),"
    "20N(±20%),Results"
).split(",")


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_gripper_assembly_qc_config_basics(config_name):
    entry = load_entry(config_name)
    assert entry["ifcopytemplate"]["default"] == TEMPLATE_ID
    assert entry["csv_target_sheet_name"] == "CSV"
    assert entry["result_cell"] == "!G4:G4"
    assert entry["total_result_cell"] == "!G4:G4"
    assert entry["ifcopydata"][0]["summary_source_sheet_name"] == "Template"
    assert entry["ifcopydata"][0]["failures"] == "!H4:H4"
    assert entry["ifcopydata"][0]["copyRange"] == ["!B4:AQ4"]
    assert entry["ifpaste"][0]["pastefileid"] == TRACKER_ID
    assert entry["ifpaste"][0]["pastelineRange"] == {"star": "M", "end": "BB"}
    assert entry["allowed_oems"] == ["Opentrons", "Millipore", "BD"]
    assert list(entry["oem"]) == ["Opentrons", "Millipore", "BD"]
    assert "temporary_empty_result_default" not in entry


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_gripper_handler_config_and_key_resolution(config_name):
    handler = get_upload_handler_config(GRIPPER_KEY)
    assert handler.tracker_sheet_name_template == "{oem} Gripper Unit Track - V1.6"
    assert handler.sheet_link_mode == "set"
    assert handler.tracker_data_start_row == 4
    assert handler.summary_link_cell == "B4"
    assert get_upload_config_key("Gripper", "assembly_qc") == GRIPPER_KEY
    assert get_upload_config_key_from_metadata(
        {"test_tag": "GRPV1320261206003", "test_name": "gripper-assembly-qc-ot3"}
    ) == GRIPPER_KEY
    # Existing leveling/diagnostic YAML key must stay unresolved for Gripper+assembly.
    with pytest.raises(ValueError):
        get_upload_config_key("Gripper", "diagnostic")


@pytest.mark.parametrize(
    "operator,expected_oem",
    [
        ("yang yin", "Opentrons"),
        ("yang yin.Production.Opentrons", "Opentrons"),
        ("yang yin.Production.Millipore", "Millipore"),
        ("yang yin.Production.BD", "BD"),
        ("", "Opentrons"),
    ],
)
def test_gripper_oem_from_test_operator(operator, expected_oem):
    assert get_oem_type_from_text(operator) == expected_oem
    _kind, oem = parse_operator_kind(operator or "None")
    assert oem == expected_oem


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_millipore_maps_to_milipore_tracker_tab(config_name):
    entry = load_entry(config_name)
    assert entry["oem"]["Millipore"]["unit_tracker_tab"] == "Milipore Gripper Unit Track - V1.6"
    cfg = UploadCommonMixin.apply_oem_config(deepcopy(entry), "Millipore")
    assert cfg["ifpaste"][0]["unit_tracker_tab"] == "Milipore Gripper Unit Track - V1.6"
    # Default template name still uses canonical OEM spelling; resolve_tracker_sheet_name
    # prefers the OEM override tab title.
    default_name = "{oem} Gripper Unit Track - V1.6".format(oem="Millipore")
    assert default_name == "Millipore Gripper Unit Track - V1.6"
    resolved = UploadCommonMixin.resolve_tracker_sheet_name(cfg["ifpaste"][0], default_name)
    assert resolved == "Milipore Gripper Unit Track - V1.6"


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("oem", ["Opentrons", "BD"])
def test_opentrons_and_bd_keep_template_tab_name(config_name, oem):
    entry = load_entry(config_name)
    cfg = UploadCommonMixin.apply_oem_config(deepcopy(entry), oem)
    default_name = "{oem} Gripper Unit Track - V1.6".format(oem=oem)
    assert UploadCommonMixin.resolve_tracker_sheet_name(cfg["ifpaste"][0], default_name) == default_name


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_gripper_column_alignment_is_positional_b_to_m(config_name):
    alignment = load_entry(config_name)["tracker_column_alignment"]
    assert alignment["source_start"] == "B"
    assert alignment["source_end"] == "AQ"
    assert alignment["destination_start"] == "M"
    assert alignment["destination_end"] == "BB"
    assert len(alignment["columns"]) == 42
    assert len(TEMPLATE_HEADERS_B_AQ) == 42
    assert len(TRACKER_HEADERS_M_BB) == 42

    by_source = {e["source"]: e for e in alignment["columns"]}
    for offset in range(42):
        source = col(num("B") + offset)
        destination = col(num("M") + offset)
        entry = by_source[source]
        assert entry["destination"] == destination
        assert entry["header"] == TEMPLATE_HEADERS_B_AQ[offset]
        tracker_header = entry.get("tracker_header", entry["header"])
        assert tracker_header == TRACKER_HEADERS_M_BB[offset]


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_gripper_alignment_leaves_blank_for_missing_and_skips_manual_leading_cols(config_name):
    alignment = load_entry(config_name)["tracker_column_alignment"]
    # copyRange B4:AQ4 -> source index 0 is Link/B
    short_row = ["link", "SN-1"]  # only Link + SN present
    [aligned] = UploadCommonMixin.align_tracker_rows_by_column_mapping([short_row], alignment)
    assert len(aligned) == num("BB") - num("M") + 1 == 42
    assert aligned[0] == "link"
    assert aligned[1] == "SN-1"
    assert aligned[2] == ""
    # Leading tracker A-L are outside the paste range; alignment width starts at M.


@pytest.mark.parametrize(
    "oem,allowed",
    [
        ("Opentrons", True),
        ("Millipore", True),
        ("BD", True),
        ("bd", True),
        ("", True),
        ("Ultima", False),
        ("Sf", False),
        ("Sophion", False),
    ],
)
def test_gripper_allowed_oems(oem, allowed):
    cfg = {"allowed_oems": ["Opentrons", "Millipore", "BD"]}
    error = UploadCommonMixin.check_allowed_oem(cfg, oem)
    assert (error is None) is allowed


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_gripper_upload_rejects_unsupported_oem_before_template_copy(config_name):
    cfg = deepcopy(load_entry(config_name))
    context = SimpleNamespace(config_repo=MagicMock(), gdrive=MagicMock())
    context.config_repo.get_upload_config.return_value = cfg
    uploader = SpreadsheetUploader(context)
    uploader.spreadsheet_workflow.run = MagicMock()
    uploader.cleanup_incomplete_combined_workflow_if_needed = MagicMock()
    result = uploader.upload(
        {
            "upload_config_key": GRIPPER_KEY,
            "sn": "GRPV1320261206003",
            "model": "Gripper",
            "oem": "Ultima",
        }
    )
    assert "does not support OEM 'Ultima'" in result["error"]
    uploader.spreadsheet_workflow.run.assert_not_called()


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_apply_oem_config_does_not_mutate_shared_alignment(config_name):
    raw = load_entry(config_name)
    cfg = UploadCommonMixin.apply_oem_config(deepcopy(raw), "BD")
    cfg["tracker_column_alignment"]["columns"].append(
        {"source": "B", "destination": "M", "header": "Link"}
    )
    assert len(raw["tracker_column_alignment"]["columns"]) == 42


@pytest.mark.parametrize("environment", ["debug", "production"])
def test_gripper_blank_row_check_uses_only_m_to_bb(environment):
    from modules.uploads.handler.repositories.config_repository import ConfigRepository

    repo = ConfigRepository.from_environment(environment)
    gripper = repo.get_upload_config(GRIPPER_KEY)
    assert gripper["last_row"] == "M:BB"
    paste = gripper["ifpaste"][0]["pastelineRange"]
    assert UploadCommonMixin.tracker_check_range(
        gripper["last_row"], paste["star"], paste["end"]
    ) == "M:BB"
    # Other products keep the global F:I default.
    assert repo.get_upload_config("stacker_update_assembly_qc")["last_row"] == repo.get_last_row_range()
