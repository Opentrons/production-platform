from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from modules.uploads.handler.models import UploadResult
from modules.uploads.handler.uploaders.common import UploadCommonMixin
from modules.uploads.handler.uploaders.spreadsheet_uploader import SpreadsheetUploader
from modules.uploads.handler.uploaders.workflows import SpreadsheetUploadPlan, SpreadsheetUploadWorkflow

UPLOAD_CONFIG_DIR = (
    Path(__file__).resolve().parents[1] / "src" / "modules" / "uploads" / "handler" / "configs"
)
CONFIG_NAMES = ["upload_debug.yaml", "upload_production.yaml"]
STACKER_KEYS = ["stacker_update_assembly_qc", "stacker_update_cycle_qc"]
# Configs that intentionally use stacker-style tracker alignment / OEM guards.
TRACKER_ALIGNMENT_KEYS = STACKER_KEYS + ["gripper_update_assembly_qc"]
UNIT_FOLDER = "1Jd8yi74dIuoyNxswmuBtu26pgH-WxRy_"
RAW_FOLDER = "1tnWOtur5GGNyISg2q02qSNoQMbgb4CMu"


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


def load_entry(config_name: str, key: str) -> dict:
    data = yaml.safe_load((UPLOAD_CONFIG_DIR / config_name).read_text(encoding="utf-8"))
    return data[key][0]


# Header rows read from the live sheets on 2026-12-09 (read-only).
TEMPLATE_HEADERS = (
    ",Link,Serial Number,Failed or Not test items,Protocol Test,Operator,Firmware,Test Date,"
    "META_DATA - RESULT,CONNECTIVITY - RESULT,trigger-estop,x-move-disabled,z-move-disabled,"
    "l-move-disabled,untrigger-estop,ESTOP-RESULT,DOOR_SWITCH-RESULT,Z_AXIS_BASIC-RESULT,"
    "X_AXIS_BASIC-RESULT,L_AXIS_BASIC-RESULT,STALLGUARD-RESULT,UI_LEDS-RESULT,"
    "UV_LOCKOUT_SWITCH -RESULT,INSTALL_DETECTION-RESULT,X_TOF_BASIC-RESULT,Z_TOF_BASIC-RESULT,"
    "TOF_FUNCTIONAL-RESULT,z-speed-150-current-1.5,z-speed-150-current-1.0,z-speed-150-current-0.8,"
    "z-speed-150-current-0.7,z-speed-150-current-0.6,z-speed-150-current-0.5,z-speed-180-current-1.5,"
    "z-speed-180-current-1.0,z-speed-180-current-0.8,z-speed-180-current-0.7,z-speed-180-current-0.6,"
    "z-speed-180-current-0.5,Z_AXIS_CURRENT_SPEED-RESULT,x-speed-200-current-1.5,x-speed-200-current-1.0,"
    "x-speed-200-current-0.8,x-speed-200-current-0.7,x-speed-200-current-0.6,x-speed-200-current-0.5,"
    "x-speed-250-current-1.5,x-speed-250-current-1.0,x-speed-250-current-0.8,x-speed-250-current-0.7,"
    "x-speed-250-current-0.6,x-speed-250-current-0.5,X_AXIS_CURRENT_SPEED-RESULT,l-speed-150-current-1.5,"
    "l-speed-150-current-0.8,l-speed-150-current-0.7,l-speed-150-current-0.6,l-speed-150-current-0.5,"
    "l-speed-150-current-0.4,l-speed-100-current-1.5,l-speed-100-current-0.8,l-speed-100-current-0.7,"
    "l-speed-100-current-0.6,l-speed-100-current-0.5,l-speed-100-current-0.4,l-speed-50-current-1.5,"
    "l-speed-50-current-0.8,l-speed-50-current-0.7,l-speed-50-current-0.6,l-speed-50-current-0.5,"
    "l-speed-50-current-0.4,L_AXIS_CURRENT_SPEED-RESULT,500x CYCLING"
).split(",")
# BD tab "BD  Stacker Test Tracker v1.5" still uses the older z/x current tiers.
BD_TRACKER_HEADERS = (
    "Qty,Package and ready to Ship,Retest,,Stacker Test Results,Link,Serial Number,Failed Items,"
    "Protocol Test,Operator,Firmware,Test Date,META_DATA - RESULT,CONNECTIVITY - RESULT,trigger-estop,"
    "x-move-disabled,z-move-disabled,l-move-disabled,untrigger-estop,ESTOP-RESULT,DOOR_SWITCH-RESULT,"
    "Z_AXIS_BASIC-RESULT,X_AXIS_BASIC-RESULT,L_AXIS_BASIC-RESULT,STALLGUARD-RESULT,UI_LEDS-RESULT,"
    "UV_LOCKOUT_SWITCH -RESULT,INSTALL_DETECTION-RESULT,X_TOF_BASIC-RESULT,Z_TOF_BASIC-RESULT,"
    "TOF_FUNCTIONAL-RESULT,z-speed-150-current-1.5,z-speed-150-current-1.2,z-speed-150-current-1.1,"
    "z-speed-150-current-1.0,z-speed-150-current-0.9,z-speed-150-current-0.8,z-speed-180-current-1.5,"
    "z-speed-180-current-1.2,z-speed-180-current-1.1,z-speed-180-current-1.0,z-speed-180-current-0.9,"
    "z-speed-180-current-0.8,Z_AXIS_CURRENT_SPEED-RESULT,x-speed-200-current-1.5,x-speed-200-current-1.2,"
    "x-speed-200-current-1.0,x-speed-200-current-0.8,x-speed-200-current-0.7,x-speed-200-current-0.6,"
    "x-speed-250-current-1.5,x-speed-250-current-1.2,x-speed-250-current-1.0,x-speed-250-current-0.8,"
    "x-speed-250-current-0.7,x-speed-250-current-0.6,X_AXIS_CURRENT_SPEED-RESULT,l-speed-150-current-1.5,"
    "l-speed-150-current-0.8,l-speed-150-current-0.7,l-speed-150-current-0.6,l-speed-150-current-0.5,"
    "l-speed-150-current-0.4,l-speed-100-current-1.5,l-speed-100-current-0.8,l-speed-100-current-0.7,"
    "l-speed-100-current-0.6,l-speed-100-current-0.5,l-speed-100-current-0.4,l-speed-50-current-1.5,"
    "l-speed-50-current-0.8,l-speed-50-current-0.7,l-speed-50-current-0.6,l-speed-50-current-0.5,"
    "l-speed-50-current-0.4,L_AXIS_CURRENT_SPEED-RESULT,500x CYCLING"
).split(",")
# Opentrons tab "Opentrons Stacker Test Tracker v1.5" row 2 was updated on 2026-12-09 to match
# the unit template: tracker F:BY == template B:BU positionally (tracker col = template col + 4);
# the only label difference is template D "Failed or Not test items" vs tracker H "Failed Items".
OPENTRONS_TRACKER_HEADERS = (
    ["Qty", "Package and ready to Ship", "Retest", "", "Stacker Test Results"]
    + ["Link", "Serial Number", "Failed Items"]
    + TEMPLATE_HEADERS[4:]
)
HEADER_ALIASES = {"Failed or Not test items": "Failed Items"}


def _norm(h: str) -> str:
    return " ".join(h.split())


# ---------------------------------------------------------------- yaml checks
@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("key", STACKER_KEYS)
def test_stacker_archive_folders_use_single_stacker_folders(config_name, key):
    entry = load_entry(config_name, key)
    expected_keys = {"fumulu", *range(1, 13)}
    for section, folder in (("unit_tracker_sheet", UNIT_FOLDER), ("ifupdaterawdata", RAW_FOLDER)):
        cfg = entry[section]
        assert set(cfg) == expected_keys
        assert set(cfg.values()) == {folder}


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("key", STACKER_KEYS)
def test_stacker_oem_blocks_only_opentrons_and_bd(config_name, key):
    entry = load_entry(config_name, key)
    assert list(entry["oem"]) == ["Opentrons", "BD"]
    assert entry["allowed_oems"] == ["Opentrons", "BD"]
    assert entry["temporary_empty_result_default"] == "Pass"


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
def test_non_stacker_configs_do_not_get_stacker_only_keys(config_name):
    data = yaml.safe_load((UPLOAD_CONFIG_DIR / config_name).read_text(encoding="utf-8"))
    for key, value in data.items():
        if key in TRACKER_ALIGNMENT_KEYS or not isinstance(value, list) or not value or not isinstance(value[0], dict):
            continue
        for option in ("allowed_oems", "temporary_empty_result_default", "tracker_column_alignment"):
            assert option not in value[0], f"{key} unexpectedly has {option}"


def _expected_mapping_by_header(tracker_headers: list[str]) -> dict:
    tracker_by_header = {
        _norm(h): col(i)
        for i, h in enumerate(tracker_headers, 1)
        if num("G") <= i <= num("BY") and _norm(h)
    }
    expected = {}
    for i, h in enumerate(TEMPLATE_HEADERS, 1):
        if num("C") <= i <= num("BU"):
            dest = tracker_by_header.get(HEADER_ALIASES.get(_norm(h), _norm(h)))
            if dest:
                expected[col(i)] = dest
    return expected


def _assert_alignment_range(alignment: dict) -> None:
    assert alignment["source_start"] == "C" and alignment["source_end"] == "BU"
    assert alignment["destination_start"] == "G" and alignment["destination_end"] == "BY"


def _bd_alignment(config_name: str, key: str) -> dict:
    return load_entry(config_name, key)["oem"]["BD"]["tracker_column_alignment"]


def test_opentrons_tracker_headers_fixture_matches_template_positionally():
    for template_index in range(num("B"), num("BU") + 1):
        template_header = _norm(TEMPLATE_HEADERS[template_index - 1])
        tracker_header = _norm(OPENTRONS_TRACKER_HEADERS[template_index + 4 - 1])
        assert HEADER_ALIASES.get(template_header, template_header) == tracker_header
    assert len(OPENTRONS_TRACKER_HEADERS) == num("BY")


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("key", STACKER_KEYS)
def test_stacker_opentrons_mapping_is_one_to_one(config_name, key):
    entry = load_entry(config_name, key)
    alignment = entry["tracker_column_alignment"]
    _assert_alignment_range(alignment)
    assert "tracker_column_alignment" not in entry["oem"]["Opentrons"]

    actual = {e["source"]: e["destination"] for e in alignment["columns"]}
    assert len(alignment["columns"]) == 71
    assert actual == {col(i): col(i + 4) for i in range(num("C"), num("BU") + 1)}
    assert actual == _expected_mapping_by_header(OPENTRONS_TRACKER_HEADERS)
    assert actual["D"] == "H"  # "Failed or Not test items" -> "Failed Items"

    dropped = {col(i) for i in range(num("C"), num("BU") + 1)} - set(actual)
    blank = {col(i) for i in range(num("G"), num("BY") + 1)} - set(actual.values())
    assert dropped == set()
    assert blank == set()


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("key", STACKER_KEYS)
def test_stacker_bd_mapping_matches_bd_header_names(config_name, key):
    alignment = _bd_alignment(config_name, key)
    _assert_alignment_range(alignment)

    actual = {e["source"]: e["destination"] for e in alignment["columns"]}
    assert actual == _expected_mapping_by_header(BD_TRACKER_HEADERS)
    assert actual["D"] == "H"

    dropped = {col(i) for i in range(num("C"), num("BU") + 1)} - set(actual)
    assert {TEMPLATE_HEADERS[num(c) - 1] for c in dropped} == {
        "z-speed-150-current-0.7", "z-speed-150-current-0.6", "z-speed-150-current-0.5",
        "z-speed-180-current-0.7", "z-speed-180-current-0.6", "z-speed-180-current-0.5",
        "x-speed-200-current-0.5", "x-speed-250-current-0.5",
    }
    blank = {col(i) for i in range(num("G"), num("BY") + 1)} - set(actual.values())
    assert {BD_TRACKER_HEADERS[num(c) - 1] for c in blank} == {
        "z-speed-150-current-1.2", "z-speed-150-current-1.1", "z-speed-150-current-0.9",
        "z-speed-180-current-1.2", "z-speed-180-current-1.1", "z-speed-180-current-0.9",
        "x-speed-200-current-1.2", "x-speed-250-current-1.2",
    }


@pytest.mark.parametrize("config_name", CONFIG_NAMES)
@pytest.mark.parametrize("key", STACKER_KEYS)
@pytest.mark.parametrize("oem,expect_bd", [("BD", True), ("bd", True), ("Opentrons", False), ("", False), (None, False)])
def test_apply_oem_config_selects_tracker_alignment(config_name, key, oem, expect_bd):
    raw = load_entry(config_name, key)
    cfg = UploadCommonMixin.apply_oem_config(deepcopy(raw), oem)
    if expect_bd:
        assert cfg["tracker_column_alignment"] == raw["oem"]["BD"]["tracker_column_alignment"]
        assert len(cfg["tracker_column_alignment"]["columns"]) == 63
    else:
        assert cfg["tracker_column_alignment"] == raw["tracker_column_alignment"]
        assert len(cfg["tracker_column_alignment"]["columns"]) == 71
    # override is a copy, not shared with the oem block
    cfg["tracker_column_alignment"]["columns"].append({"source": "C", "destination": "G"})
    assert len(raw["oem"]["BD"]["tracker_column_alignment"]["columns"]) == 63


def test_apply_oem_config_without_alignment_leaves_other_products_untouched():
    cfg = {"oem": {"Opentrons": {"result_cell": "!B1:B1"}, "BD": {"result_cell": "!B2:B2"}}}
    out = UploadCommonMixin.apply_oem_config(deepcopy(cfg), "BD")
    assert "tracker_column_alignment" not in out
    assert out["result_cell"] == "!B2:B2"


# ------------------------------------------------------------- alignment unit
def test_bd_alignment_places_each_source_value_under_matching_tracker_header():
    alignment = _bd_alignment("upload_production.yaml", "stacker_update_assembly_qc")
    source_row = [f"src-{col(i)}" for i in range(num("C"), num("BU") + 1)]
    [aligned] = UploadCommonMixin.align_tracker_rows_by_column_mapping([source_row], alignment)
    assert len(aligned) == num("BY") - num("G") + 1
    for e in alignment["columns"]:
        assert aligned[num(e["destination"]) - num("G")] == f"src-{e['source']}"
    for tracker_col in ("AG", "AH", "AJ", "AM", "AN", "AP", "AT", "AZ"):
        assert aligned[num(tracker_col) - num("G")] == ""
    leaked = {f"src-{c}" for c in ("AE", "AF", "AG", "AK", "AL", "AM", "AT", "AZ")}
    assert not leaked & set(aligned)


def test_opentrons_alignment_keeps_every_template_column():
    alignment = load_entry("upload_production.yaml", "stacker_update_assembly_qc")["tracker_column_alignment"]
    source_row = [f"src-{col(i)}" for i in range(num("C"), num("BU") + 1)]
    [aligned] = UploadCommonMixin.align_tracker_rows_by_column_mapping([source_row], alignment)
    assert aligned == source_row  # positional: template C:BU lands unchanged in tracker G:BY
    assert aligned[num("AI") - num("G")] == "src-AE"  # z-speed-150-current-0.7
    assert aligned[num("AX") - num("G")] == "src-AT"  # x-speed-200-current-0.5


def test_alignment_leaves_blank_when_unit_sheet_value_missing():
    alignment = load_entry("upload_production.yaml", "stacker_update_cycle_qc")["tracker_column_alignment"]
    # Google omits trailing empty cells: source row shorter than C:BU.
    short_row = ["SN1", "failed-items"]
    [aligned] = UploadCommonMixin.align_tracker_rows_by_column_mapping([short_row], alignment)
    assert aligned[0] == "SN1"  # tracker G
    assert aligned[1] == "failed-items"  # tracker H
    assert all(v == "" for v in aligned[2:])


def test_alignment_rejects_destination_past_by():
    alignment = deepcopy(load_entry("upload_production.yaml", "stacker_update_cycle_qc")["tracker_column_alignment"])
    alignment["columns"].append({"source": "C", "destination": "BZ"})
    with pytest.raises(ValueError, match="outside destination range"):
        UploadCommonMixin.align_tracker_rows_by_column_mapping([["x"]], alignment)


# --------------------------------------------------------------- temporary Pass
@pytest.mark.parametrize(
    "value,treat_na,expected",
    [("", False, "Pass"), (None, False, "Pass"), ("  ", False, "Pass"),
     ("Fail", False, "Fail"), ("N/A", False, "N/A"), ("N/A", True, "Pass"), ("", True, "Pass")],
)
def test_temporary_default_only_replaces_empty_values(value, treat_na, expected):
    cfg = {"temporary_empty_result_default": "Pass"}
    assert UploadCommonMixin.apply_temporary_result_default(cfg, value, treat_na_as_empty=treat_na) == expected


def test_temporary_default_is_noop_without_key():
    assert UploadCommonMixin.apply_temporary_result_default({}, "") == ""
    assert UploadCommonMixin.apply_temporary_result_default({}, "N/A", treat_na_as_empty=True) == "N/A"


def _result_plan(yaml_cfg: dict) -> SpreadsheetUploadPlan:
    return SpreadsheetUploadPlan(
        yaml_cfg=yaml_cfg,
        result=UploadResult.base(sn="FSTA1", model="Stacker", production_type="Opentrons"),
        file_desc={"upload_config_key": "stacker_update_assembly_qc"},
        template_id="t", new_filename="n", timestamp="ts",
        spreadsheet_strategy="reuse_within_workflow", csv_sheet_name="Diagnostic Test Results",
        csv_range=["A-AWU"], tracker_sheet_name="Opentrons Stacker Test Tracker v1.5",
        result_cell="!B7:B7", total_result_cell="!B5:B5", record_writer=lambda _p: {},
    )


def _cell_reader(values_by_cell: dict):
    def read(_spreadsheet_id, _sheet_name, cell_range, default=""):
        return values_by_cell.get(str(cell_range).lstrip("!"), default)
    return read


def _uploader_with_real_helpers() -> MagicMock:
    uploader = MagicMock()
    uploader.apply_temporary_result_default = UploadCommonMixin.apply_temporary_result_default
    uploader.pick_config_value = UploadCommonMixin.pick_config_value
    return uploader


@pytest.mark.parametrize(
    "cells,expected_total,expected_failures",
    [
        ({}, "Pass", "Pass"),
        ({"B5:B5": "Fail", "B7:B7": "Pass", "B6:B6": "estop"}, "Fail", "estop"),
    ],
)
def test_copy_test_result_applies_temporary_pass_for_stacker(cells, expected_total, expected_failures):
    yaml_cfg = deepcopy(load_entry("upload_production.yaml", "stacker_update_assembly_qc"))
    uploader = _uploader_with_real_helpers()
    uploader.get_sheet_cell_value.side_effect = _cell_reader(cells)
    plan = _result_plan(yaml_cfg)
    SpreadsheetUploadWorkflow(uploader)._copy_test_result(plan, "sheet-id", use_total_result_cell=True)
    assert plan.result.total_result == expected_total
    assert plan.result.failures == expected_failures


def test_copy_test_result_cycle_result_cell_b8_defaults_to_pass():
    yaml_cfg = deepcopy(load_entry("upload_production.yaml", "stacker_update_cycle_qc"))
    uploader = _uploader_with_real_helpers()
    uploader.get_sheet_cell_value.side_effect = _cell_reader({})
    plan = _result_plan(yaml_cfg)
    plan.result_cell = "!B8:B8"
    SpreadsheetUploadWorkflow(uploader)._copy_test_result(plan, "sheet-id", use_total_result_cell=False)
    assert plan.result.total_result == "Pass"


def test_copy_test_result_keeps_empty_for_non_stacker():
    yaml_cfg = {
        "ifcopydata": [{"off/on": True, "summary_source_sheet_name": "Summary", "failures": "!B6:B6"}],
    }
    uploader = _uploader_with_real_helpers()
    uploader.get_sheet_cell_value.side_effect = _cell_reader({})
    plan = _result_plan(yaml_cfg)
    SpreadsheetUploadWorkflow(uploader)._copy_test_result(plan, "sheet-id", use_total_result_cell=True)
    assert not plan.result.total_result
    assert plan.result.failures == "N/A"


# ------------------------------------------------------------------ OEM check
@pytest.mark.parametrize(
    "oem,allowed",
    [("Opentrons", True), ("BD", True), ("bd", True), ("", True),
     ("Ultima", False), ("Millipore", False), ("Sf", False), ("Sophion", False)],
)
def test_check_allowed_oem(oem, allowed):
    cfg = {"allowed_oems": ["Opentrons", "BD"]}
    error = UploadCommonMixin.check_allowed_oem(cfg, oem)
    assert (error is None) is allowed
    assert UploadCommonMixin.check_allowed_oem({}, oem) is None  # other products unaffected


def test_stacker_upload_fails_clearly_for_unsupported_oem_before_template_copy():
    cfg = deepcopy(load_entry("upload_production.yaml", "stacker_update_assembly_qc"))
    context = SimpleNamespace(config_repo=MagicMock(), gdrive=MagicMock())
    context.config_repo.get_upload_config.return_value = cfg
    uploader = SpreadsheetUploader(context)
    uploader.spreadsheet_workflow.run = MagicMock()
    uploader.cleanup_incomplete_combined_workflow_if_needed = MagicMock()
    result = uploader.upload({
        "upload_config_key": "stacker_update_assembly_qc", "sn": "FSTA1", "model": "Stacker", "oem": "Ultima",
    })
    assert "does not support OEM 'Ultima'" in result["error"]
    uploader.spreadsheet_workflow.run.assert_not_called()
    uploader.cleanup_incomplete_combined_workflow_if_needed.assert_not_called()
