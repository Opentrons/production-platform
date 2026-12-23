from __future__ import annotations

import re
from io import BytesIO
from datetime import date, datetime, timezone
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import httpx
import mongomock
import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from pypdf import PdfReader

from core.google import GoogleDriveFile, GoogleDriverError, GoogleSheetCell, GoogleSheetData
from modules.ecn.approval import populate_approvals, refresh_approvals
from modules.ecn.definition import ECN_FOLDER_ID, ecn_comparison_key
from modules.ecn.models import EcnCreateRequest, EcnMonitorSettings, EcnRecord, EcnRiskScanResult, EcnUpdateRequest
from modules.ecn.monitor import EcnMonitorService
from modules.ecn.notifications import notification_for
from modules.ecn.people import CONTACTS, assignee, normalize_submitter
from modules.ecn.report import render_report, report_snapshot, submitter_counts, update_alert_counts
from modules.ecn.routes import ecn_monitor_service, router
from modules.ecn.service import (
    ECN_CREATED_DATE_RANGE,
    ECN_CHANGE_CATEGORY_CELLS,
    ECN_AFFECTED_DOCUMENT_CELLS,
    ECN_MASTER_SHEET_GID,
    ECN_MASTER_SPREADSHEET_ID,
    ECN_NUMBER_RANGE,
    ECN_PRODUCT_MODEL_RANGE,
    ECN_TEMPLATE_SPREADSHEET_ID,
    EcnConflictError,
    EcnService,
    EcnValidationError,
)


@pytest.mark.parametrize(
    ("enabled", "last_run_at", "expected"),
    [
        (True, datetime(2026, 11, 3, 5, 16, 37), True),
        (True, datetime(2026, 11, 3, 5, 16, 38), False),
        (True, datetime(2026, 11, 3, 13, 16, 37, tzinfo=ZoneInfo("Asia/Shanghai")), True),
        (True, None, True),
        (False, None, False),
    ],
)
def test_ecn_scheduler_respects_saved_interval(monkeypatch, enabled, last_run_at, expected):
    monitor = EcnMonitorService(Mock())
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 11, 4, 1, 16, 37, tzinfo=timezone.utc)
    monkeypatch.setattr("modules.ecn.monitor.datetime", clock)
    monkeypatch.setattr(monitor, "get_settings", lambda: {
        "enabled": enabled, "interval_minutes": 1200, "scan_items": ["sync"], "last_run_at": last_run_at,
    })
    monkeypatch.setattr(monitor._stop, "wait", Mock(side_effect=[False, True]))
    scan = Mock()
    monkeypatch.setattr(monitor, "scan", scan)
    monitor._run()
    if expected:
        scan.assert_called_once_with(["sync"], "scheduled")
    else:
        scan.assert_not_called()


@pytest.mark.parametrize("limit", [0, 10, 50, 100, 200])
@pytest.mark.parametrize("trigger", ["manual", "scheduled"])
def test_scan_uses_saved_range_for_both_tables(monkeypatch, limit, trigger):
    database = {"ecn_risk_scan_settings": Mock(), "ecn_risk_scan_results": Mock()}
    monkeypatch.setattr("modules.ecn.monitor.get_message_database", lambda: database)
    settings = database["ecn_risk_scan_settings"]
    settings.find_one.return_value = {}
    service = Mock()
    monitor = EcnMonitorService(service)
    assert monitor.get_settings()["scan_limit"] == 0
    payload = EcnMonitorSettings(scan_limit=limit, scan_items=["count", "missing_ipqc", "master_links"])
    monitor.save_settings(payload.model_dump())
    settings.find_one.return_value = settings.update_one.call_args.args[1]["$set"]
    assert monitor.get_settings()["scan_limit"] == limit

    eng = [EcnRecord(id=str(number), ecn_number=f"ECN-{number}") for number in range(800, 1002)]
    service.repository.master_records.side_effect = [eng[::-1], eng[1:-1]]
    service.check_sync.return_value = Mock(in_sync=True, google_total=len(eng))
    result = EcnRiskScanResult.model_validate(monitor.scan(payload.scan_items, trigger))
    assert result.scan_limit == limit
    assert result.trigger == trigger
    categories = {item["category"]: item["details"] for item in result.categories}
    size = limit or len(eng)
    assert result.total_alerts == size
    assert result.process_logs[-1].alert_count == size
    assert categories["count"][0]["count_eng"] == size
    assert categories["count"][0]["count_ipqc"] == (limit - 1 if limit else len(eng) - 2)
    assert categories["count"][0]["missing_ipqc"] == (["ECN-1001"] if limit else ["ECN-1001", "ECN-800"])
    assert categories["count"][0]["missing_eng"] == []
    assert {issue["ecn_number"] for issue in categories["master_links"]} == {
        record.ecn_number for record in eng[-size:]
    }
    assert {issue["ecn_number"] for issue in categories["missing_ipqc"]} == (
        {"ECN-1001"} if limit else {"ECN-800", "ECN-1001"}
    )


@pytest.mark.parametrize(
    ("eng", "ipqc", "missing_ipqc", "missing_eng", "extra_eng"),
    [
        (["ECN-0011", "ECN-0012"], ["ECN-0011", "ECN-0013"], ["ECN-0012"], ["ECN-0013"], 0),
        (["ECN-0012-1"], ["ECN-0012-2"], ["ECN-0012-1"], ["ECN-0012-2"], 0),
        (["QR-ENG-0003", "ECN-0012", "ECN-0012", ""], ["ECN-0003"], ["ECN-0012"], [], 2),
        ([], ["ECN-0004", "ECN-0010"], [], ["ECN-0010", "ECN-0004"], 0),
    ],
)
def test_count_reports_both_directions_without_delay_check(monkeypatch, eng, ipqc, missing_ipqc, missing_eng, extra_eng):
    database = {"ecn_risk_scan_settings": Mock(), "ecn_risk_scan_results": Mock()}
    monkeypatch.setattr("modules.ecn.monitor.get_message_database", lambda: database)
    database["ecn_risk_scan_settings"].find_one.return_value = {}
    service = Mock()
    service.repository.master_records.side_effect = [
        [EcnRecord(id=str(index), ecn_number=number) for index, number in enumerate(numbers)]
        for numbers in (eng, ipqc)
    ]
    service.check_sync.return_value = Mock(in_sync=True, google_total=0)
    result = EcnRiskScanResult.model_validate(EcnMonitorService(service).scan(["count"]))
    assert result.total_alerts == result.categories[0]["count"] == len(missing_ipqc) + len(missing_eng)
    issue = result.categories[0]["details"][0]
    assert issue["missing_ipqc"] == missing_ipqc
    assert issue["missing_eng"] == missing_eng
    assert issue["unmatched_rows_eng"] == extra_eng


def test_historical_counts_only_include_identifiable_distinct_ecns():
    result = {
        "categories": [
            {"category": "count", "count": 1, "details": [{"message": "ENG 5, IPQC 3"}]},
            {"category": "missing_ipqc", "count": 2, "details": [
                {"ecn_number": number, "message": "missing"} for number in ["ECN-0001", "ECN-0002"]
            ]},
            {"category": "single_choice", "count": 3, "details": [
                {"ecn_number": number, "message": "multiple"} for number in ["ECN-1", "ECN-0001", ""]
            ]},
        ],
        "process_logs": [{"step": "complete", "alert_count": 6}],
        "process": ["扫描完成，发现 6 项告警"],
    }
    update_alert_counts(result)
    assert [group["count"] for group in result["categories"]] == [2, 2, 1]
    assert result["total_alerts"] == result["process_logs"][-1]["alert_count"] == 2
    assert result["process"][-1] == result["process_logs"][-1]["message"] == "扫描完成，发现 2 个异常 ECN"
    assert "missing_eng" not in result["categories"][0]["details"][0]


@pytest.mark.parametrize("raw, expected", [
    ("FRANK", "Frank Zhang"), ("Kenke.Ke", "Kenke Ke"), ("liang.zhou", "Liang"),
    ("Ken", "Kenke Ke"),
    ("LeoLiang", "Leo Liang"), ("jerome.li@opentrons.com", "Jerome Li"),
    ("Stephen", "Stephen Yu"), ("Peter", "Peter Li"), ("zane.wang", "Zane Wang"),
    ("Andy", "Andy Hu"), ("YAN", "Yan Shao"),
])
def test_submitter_names_and_emails_match_both_tables(raw, expected):
    record = EcnRecord(id="row", changed_by=raw, extra_fields={"issuer": raw})
    assert record.changed_by == record.extra_fields["issuer"] == expected
    assert assignee(CONTACTS[expected]) == expected


@pytest.mark.parametrize("name", [
    "Wei", "Xiong Wei", "Simon.yuan", "Brian", "Barin", "somebody@example.org", "Frank, Leo",
])
def test_unlisted_people_keep_original_name_and_receive_no_mail(name):
    assert normalize_submitter(name) == name
    assert assignee(name) is None
    notification = notification_for({"items": [{"submitter": name}]})
    assert notification.status == "no_match"
    assert notification.unmatched == [name]
    assert not notification.recipients and not notification.cc


def scan_with_mail(monkeypatch, records, sender, trigger="manual", limit=0):
    database = mongomock.MongoClient().db
    monkeypatch.setattr("modules.ecn.monitor.get_message_database", lambda: database)
    service = Mock()
    service.repository.master_records.side_effect = [records, []]
    service.check_sync.return_value = Mock(in_sync=True, google_total=len(records))
    monitor = EcnMonitorService(service, send_mail=sender)
    monitor.save_settings({"scan_limit": limit})
    result = EcnRiskScanResult.model_validate(monitor.scan(["master_links"], trigger))
    assert monitor.list_results()[0]["notification"] == result.notification.model_dump()
    assert monitor.get_report(result.id)["total_alerts"] == result.total_alerts
    return result


@pytest.mark.parametrize("trigger", ["manual", "scheduled"])
def test_email_only_assigns_current_findings_with_pdf(monkeypatch, trigger):
    sender = Mock()
    names = ["Zane"] * 3 + ["Bruce", "Brain", "Yan", "yan.shao", "LeoLiang", "Simon.yuan", "Andy"]
    rows = [EcnRecord(id=str(index), ecn_number=f"ECN-{index:04d}", changed_by=name)
            for index, name in enumerate(names, 1)]
    rows.append(EcnRecord(id="11", ecn_number="ECN-0011", changed_by="Stephen", record_url="present"))
    rows.append(EcnRecord(id="12", ecn_number="ECN-0012", changed_by="Peter"))
    rows.append(EcnRecord(id="13", ecn_number="ECN-0013", changed_by="Leo"))
    result = scan_with_mail(monkeypatch, rows, sender, trigger, limit=10)
    assert result.notification.status == "sent"
    assert result.notification.unmatched == ["Simon.yuan"]
    sender.assert_called_once()
    message = sender.call_args.args[0]
    assert [address.addr_spec for address in message["To"].addresses] == [
        "andy.hu@opentrons.com", "leoliang@opentrons.com", "peter.li@opentrons.com", "yan.shao@opentrons.com",
    ]
    assert message["Cc"] == "frank@opentrons.com"
    body = message.get_body().get_content()
    assert ("手动触发" if trigger == "manual" else "自动触发") in body
    assert "9 个异常 ECN" in body and "附件中的 PDF 报告" in body
    assert "Peter Li：2 个" in body and "Yan Shao：3 个" in body
    assert "Simon.yuan：1 个" in body
    assert "ECN-" not in body and "ENG 总表缺少 ECN link" not in body
    attachment, = message.iter_attachments()
    assert attachment.get_content_type() == "application/pdf"
    pdf = PdfReader(BytesIO(attachment.get_content()))
    details = "".join(page.extract_text() for page in pdf.pages)
    assert "Simon.yuan" in details and "ECN-0004" in details and "ECN-0005" in details


def test_scan_without_matched_alerts_skips_email_and_cc(monkeypatch):
    sender = Mock()
    assert scan_with_mail(monkeypatch, [], sender).notification.status == "no_alerts"
    rows = [EcnRecord(id="1", ecn_number="ECN-0001", changed_by="Wei")]
    assert scan_with_mail(monkeypatch, rows, sender).notification.status == "no_match"
    sender.assert_not_called()


@pytest.mark.parametrize(("owners", "cc"), [
    (["Ken"], ["frank@opentrons.com", "andy.hu@opentrons.com"]),
    (["Frank"], ["andy.hu@opentrons.com"]),
    (["Andy"], ["frank@opentrons.com"]),
    (["Frank", "Andy"], []),
])
def test_scan_copies_frank_and_andy_only_once(owners, cc):
    notification = notification_for({"items": [{"submitter": name} for name in owners]})
    assert notification.cc == cc
    assert not set(notification.cc).intersection(notification.recipients)


def test_frank_not_duplicated_and_failed_delivery_keeps_report(monkeypatch):
    rows = [EcnRecord(id="1", ecn_number="ECN-0001", changed_by="Frank")]
    sender = Mock(side_effect=TimeoutError())
    result = scan_with_mail(monkeypatch, rows, sender)
    assert result.notification.status == "failed"
    assert result.notification.recipients == ["frank@opentrons.com"]
    assert sender.call_args.args[0]["Cc"] == "andy.hu@opentrons.com"
    sender.assert_called_once()
    assert scan_with_mail(monkeypatch, rows, None).notification.status == "unconfigured"


def test_report_snapshot_groups_both_tables_and_deduplicates_delays():
    eng = [EcnRecord(id="1", ecn_number="ECN-0001", changed_by="Alice")]
    ipqc = [EcnRecord(id="2", ecn_number="ECN-0002", extra_fields={"issuer": "Bob"})]
    result = {"categories": [
        {"category": "count", "details": [{"message": "different", "missing_ipqc": ["ECN-0001"], "missing_eng": ["ECN-0002"]}]},
        {"category": "missing_ipqc", "details": [{"ecn_number": "ECN-0001", "message": "late"}]},
        {"category": "master_links", "details": [{"ecn_number": "ECN-0001", "message": "no link"}]},
        {"category": "sequence", "details": [{"table": "eng", "missing_numbers": [2, 3]}]},
    ]}
    report = report_snapshot(result, eng, ipqc)
    eng[0].changed_by = "Changed"
    assert submitter_counts(report) == {"Alice": 1, "Bob": 1, "未登记": 1}
    assert report["items"][-1]["issues"] == ["late", "no link"]
    assert report["items"][1]["submitter"] == "Bob"
    assert len(report["items"][1]["issues"]) == 2


def test_pdf_preserves_scan_summary_and_filters_only_detail_pages(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    report = {
        "_id": "scan1", "scanned_at": datetime(2026, 12, 21, 2, 30), "trigger": "scheduled",
        "total_alerts": 2, "selected_items": ["master_links"],
        "categories": [{"category": "master_links", "count": 2, "details": [
            {"ecn_number": "ECN-0601", "message": "missing <link> & details"},
            {"ecn_number": "ECN-0602", "message": "missing link"},
        ]}],
    }
    report["report"] = report_snapshot(report, [
        EcnRecord(id="1", ecn_number="ECN-0601", changed_by="Alice"),
        EcnRecord(id="2", ecn_number="ECN-0602", changed_by="Bob"),
    ], [])
    monkeypatch.setattr(ecn_monitor_service, "get_report", lambda scan_id: report if scan_id == "scan1" else None)
    base = "/information/ecn/monitor/results/scan1"
    assert client.get(base + "/submitters").json() == {"Alice": 1, "Bob": 1}
    response = client.get(base + "/report.pdf", params={"submitter": "Alice"})
    assert response.headers["content-type"] == "application/pdf"
    pages = PdfReader(BytesIO(response.content)).pages
    assert "Bob" in pages[0].extract_text()
    assert "ECN-0601" in pages[1].extract_text()
    assert "ECN-0602" not in pages[1].extract_text()
    assert client.get(base + "/report.pdf?submitter=unknown").status_code == 404
    assert client.get(base.replace("scan1", "missing") + "/report.pdf").status_code == 404


def test_pdf_details_match_sequence_gaps_to_each_table_and_submitter():
    result = {
        "_id": "gaps", "scanned_at": datetime(2026, 12, 21), "trigger": "manual",
        "total_alerts": 3, "selected_items": ["count", "sequence"],
        "categories": [
            {"category": "count", "count": 1, "details": [
                {"message": "Different IDs", "missing_ipqc": ["ECN-0601"], "missing_eng": ["ECN-0602"]},
            ]},
            {"category": "sequence", "count": 2, "details": [
                {"table": "eng", "missing_numbers": [602, 603]},
                {"table": "ipqc", "missing_numbers": [601, 603]},
            ]},
        ],
    }
    update_alert_counts(result)
    assert [group["count"] for group in result["categories"]] == [2, 3]
    assert result["total_alerts"] == 3
    result["report"] = report_snapshot(result, [EcnRecord(id="1", form_number="ECN-0601", changed_by="Alice")],
                                       [EcnRecord(id="2", ecn_number="ECN-0602", extra_fields={"issuer": "Bob"})])
    pages = PdfReader(BytesIO(render_report(result))).pages
    details = pages[1].extract_text()
    overview = pages[0].extract_text()
    assert "1. ENG / IPQC 数量与编号" in overview and "2. ECN 编号连续性" in overview
    assert "提交人汇总" in overview and "未登记提交人的 ECN" not in overview
    assert re.search(r"ENG 跳号\s+Bob\s+ECN-0602", details)
    assert re.search(r"IPQC 跳号\s+Alice\s+ECN-0601", details)
    assert details.count("ECN-0603") == 2
    assert "3 个异常 ECN" in details
    filtered = PdfReader(BytesIO(render_report(result, "Alice"))).pages
    filtered_text = "".join(page.extract_text() for page in filtered[1:])
    assert filtered_text.count("ECN-0601") == 3
    assert all(value not in filtered_text for value in ("Bob", "ECN-0602", "ECN-0603"))


def test_pdf_explains_sync_changes_and_skipped_checks_without_alerts():
    result = {
        "_id": "sync", "scanned_at": datetime(2026, 12, 21), "trigger": "manual",
        "total_alerts": 0, "selected_items": ["sync", "sequence"], "categories": [],
        "sync_records": [{"table": "eng", "changed_records": [{"source_row": 5, "ecn_number": "ECN-0123"}]}],
        "process_logs": [
            {"step": "sync", "status": "warning", "title": "ENG", "message": "已同步"},
            {"step": "sequence", "status": "info", "title": "IPQC", "message": "没有可用编号"},
        ],
    }
    result["report"] = report_snapshot(result, [EcnRecord(id="1", ecn_number="ECN-0123", changed_by="Alice")], [])
    pages = PdfReader(BytesIO(render_report(result))).pages
    assert len(pages) == 2
    assert "部分跳过" in pages[0].extract_text()
    details = pages[1].extract_text()
    assert "没有可用编号" in details
    assert re.search(r"ENG 内容变更（第 5 行）\s+Alice\s+ECN-0123", details)


def test_scan_limit_rejects_unsupported_values():
    with pytest.raises(ValueError):
        EcnMonitorSettings(scan_limit=25)


class MemoryEcnRepository:
    def __init__(self, records: list[EcnRecord] | None = None) -> None:
        self.records = {record.id: record for record in records or []}

    def google_count(self) -> int:
        return sum(record.origin == "google" for record in self.records.values())

    def insert_initial_google_records(self, records: list[EcnRecord]) -> int:
        inserted = 0
        for record in records:
            if record.id not in self.records:
                self.records[record.id] = record
                inserted += 1
        return inserted

    def sync_google_records(self, records: list[EcnRecord], table: str) -> None:
        self.records = {
            key: record for key, record in self.records.items()
            if record.table != table or record.origin != "google"
        }
        self.records.update({record.id: record for record in records})

    def approval_index(self, table: str):
        return {row.id: row.model_copy() for row in self.records.values() if row.table == table}

    def ipqc_keys(self):
        return {ecn_comparison_key(row.ecn_number, row.form_number) for row in self.records.values() if row.table == "ipqc"}

    def list(self, *, search: str, page: int, page_size: int, sort_order: str, record_ids=None):
        records = list(self.records.values())
        if record_ids is not None:
            records = [row for row in records if row.id in record_ids]
        if search:
            query = search.casefold()
            records = [
                record for record in records
                if query in " ".join((
                    record.ecn_number,
                    record.ecn_title,
                    record.product_name,
                    record.change_item,
                )).casefold()
            ]
        records.sort(
            key=lambda record: (
                int(match.group())
                if (match := re.search(r"\d+", record.ecn_number))
                else -1,
                record.source_row,
            ),
            reverse=sort_order == "desc",
        )
        start = (page - 1) * page_size
        return records[start:start + page_size], len(records)

    def find_by_number(self, ecn_number: str):
        return next(
            (record for record in self.records.values() if record.ecn_number == ecn_number),
            None,
        )

    def max_sequence_number(self) -> int | None:
        numbers = [
            int(match.group())
            for record in self.records.values()
            if (match := re.search(r"\d+", record.ecn_number))
        ]
        return max(numbers, default=None)

    def changed_by_options(self) -> list[str]:
        return sorted({record.changed_by for record in self.records.values() if record.changed_by})

    def insert_created(self, record: EcnRecord) -> None:
        self.records[record.id] = record

    def google_records(self) -> list[EcnRecord]:
        return [record for record in self.records.values() if record.origin == "google"]

    def master_records(self, table: str = "eng") -> list[EcnRecord]:
        return [record for record in self.records.values() if record.table == table and record.source_row > 0]

    def find_by_id(self, record_id: str) -> EcnRecord | None:
        return self.records.get(record_id)

    def replace(self, record: EcnRecord) -> None:
        self.records[record.id] = record

    def delete(self, record_id: str) -> None:
        del self.records[record_id]


class FakeEcnDriver:
    def __init__(self, rows: list[list[GoogleSheetCell]]) -> None:
        self.rows = rows
        self.folders: dict[tuple[str, str], GoogleDriveFile] = {}
        self.created_folders: list[tuple[str, str]] = []
        self.copies: list[tuple[str, str, str]] = []
        self.sheet_writes: list[tuple[str, dict[str, str]]] = []
        self.trashed: list[str] = []
        self.deleted_rows: list[int] = []
        self.renamed_files: list[tuple[str, str]] = []
        self.issued_dates: dict[str, str] = {}
        self.checkbox_values: dict[str, dict[str, str]] = {}
        self.legacy_sheets: set[str] = set()

    def read_sheet_by_gid(self, spreadsheet_id: str, sheet_gid: int) -> GoogleSheetData:
        assert spreadsheet_id == ECN_MASTER_SPREADSHEET_ID
        assert sheet_gid == ECN_MASTER_SHEET_GID
        return GoogleSheetData(
            spreadsheet_id=spreadsheet_id,
            sheet_id=sheet_gid,
            title="ECN Records",
            cells=[[], [], [], [], *self.rows],
        )

    def get_sheet_metadata(self, spreadsheet_id: str) -> list[dict[str, str]]:
        return [{"title": "ECN" if spreadsheet_id == "record" else "工程变更通知单"}]

    def find_folder(self, parent_id: str, name: str):
        return self.folders.get((parent_id, name))

    def find_folder_by_prefix(self, parent_id: str, name_prefix: str):
        return next(
            (
                folder
                for (candidate_parent, _), folder in self.folders.items()
                if candidate_parent == parent_id and folder.name.startswith(name_prefix)
            ),
            None,
        )

    def create_folder(self, parent_id: str, name: str) -> GoogleDriveFile:
        self.created_folders.append((parent_id, name))
        folder = GoogleDriveFile(
            id=f"folder-{len(self.created_folders)}",
            name=name,
            mime_type="application/vnd.google-apps.folder",
            web_view_link=f"https://drive.google.com/drive/folders/folder-{len(self.created_folders)}",
        )
        self.folders[(parent_id, name)] = folder
        return folder

    def copy_file(self, file_id: str, parent_id: str, name: str) -> GoogleDriveFile:
        self.copies.append((file_id, parent_id, name))
        return GoogleDriveFile(
            id="new-sheet",
            name=name,
            mime_type="application/vnd.google-apps.spreadsheet",
            web_view_link="https://docs.google.com/spreadsheets/d/new-sheet/edit",
        )

    def update_spreadsheet_values(
        self,
        spreadsheet_id: str,
        values_by_range: dict[str, str],
    ) -> None:
        self.sheet_writes.append((spreadsheet_id, values_by_range))
        self.checkbox_values.setdefault(spreadsheet_id, {}).update(values_by_range)
        for range_name, value in values_by_range.items():
            if range_name.endswith("!BW18:CN21"):
                self.issued_dates[spreadsheet_id] = value

    def read_spreadsheet_values(self, spreadsheet_id: str, range_name: str) -> list[list[str]]:
        if range_name.endswith("!P24:BV24") or range_name.endswith("!B88:BD88"):
            columns = ("P24", "AC24", "AP24", "BD24", "BV24") if "24:" in range_name else ("B88", "N88", "Z88", "AN88", "BD88")
            offsets = (0, 13, 26, 40, 58) if "24:" in range_name else (0, 12, 24, 38, 54)
            row = [""] * (offsets[-1] + 1)
            title = range_name.split("!")[0]
            for column, offset in zip(columns, offsets):
                row[offset] = self.checkbox_values.get(spreadsheet_id, {}).get(f"{title}!{column}", "")
            return [row]
        if spreadsheet_id in self.legacy_sheets:
            if range_name == "'工程变更通知单'!BW18":
                raise GoogleDriverError("sheet title differs")
            assert range_name == "A1:CN30"
            return [["发出日期\nSend Date", "", self.issued_dates.get(spreadsheet_id, "")]]
        assert range_name == "'工程变更通知单'!BW18"
        return [[self.issued_dates.get(spreadsheet_id, "")]]

    def write_spreadsheet_row(self, spreadsheet_id: str, sheet_title: str, row: int, values: list[str]) -> int:
        cells = [GoogleSheetCell(value=value) for value in values]
        cells[10] = GoogleSheetCell(value="Link", hyperlink="https://docs.google.com/spreadsheets/d/new-sheet/edit")
        self.rows[row - 5:row - 4] = [cells]
        return row

    def get_file_parent(self, file_id: str) -> str | None:
        if file_id == "folder-2": return "folder-1"
        if file_id == "folder-1": return ECN_FOLDER_ID
        return "folder-2"

    def get_file_metadata(self, file_id: str) -> GoogleDriveFile:
        if file_id == "new-sheet":
            return GoogleDriveFile(id=file_id, name="ECN sheet", mime_type="application/vnd.google-apps.spreadsheet")
        return next(folder for folder in self.folders.values() if folder.id == file_id)

    def trash_file(self, file_id: str) -> None:
        self.trashed.append(file_id)

    def rename_file(self, file_id: str, name: str) -> None:
        self.renamed_files.append((file_id, name))

    def delete_spreadsheet_row(self, spreadsheet_id: str, sheet_gid: int, row: int) -> None:
        self.deleted_rows.append(row)
        self.rows.pop(row - 5)

    @staticmethod
    def parse_drive_file_id(url: str) -> str | None:
        if "new-sheet" in url:
            return "new-sheet"
        return "record" if "/record/" in url else None

    @staticmethod
    def _quote_sheet_title(title: str) -> str:
        return f"'{title}'"


def source_row(
    form_number: str = "ECN-0577 913-00061 Drawing Update",
    *,
    product: str = "OT3",
    change_item: str = "D13、D18 Diode",
) -> list[GoogleSheetCell]:
    values = [
        "",
        product,
        "ECN",
        form_number,
        change_item,
        "D2.0",
        "D2.2",
        "2026/10/14",
        "Leo",
        "Frank",
        "Link",
        "ECO-123",
    ]
    cells = [GoogleSheetCell(value=value) for value in values]
    cells[10] = GoogleSheetCell(
        value="Link",
        hyperlink="https://docs.google.com/spreadsheets/d/record/edit",
    )
    return cells


def test_first_list_imports_google_master_into_repository() -> None:
    repository = MemoryEcnRepository()
    service = EcnService(repository, FakeEcnDriver([source_row()]))  # type: ignore[arg-type]

    response = service.list_records()

    assert response.bootstrapped is True
    assert response.total == 1
    assert response.storage == "mongodb"
    assert response.records[0].ecn_number == "ECN-0577"
    assert response.records[0].ecn_title == "913-00061 Drawing Update"
    assert response.records[0].record_url.endswith("/record/edit")
    assert response.next_ecn_number == "ECN-0578"
    assert "Leo Liang" in response.changed_by_options
    assert "Leo" not in response.changed_by_options
    assert response.submitter_emails["Leo Liang"] == "leoliang@opentrons.com"


def test_sync_check_reports_changed_and_missing_rows() -> None:
    google_driver = FakeEcnDriver([
        source_row(),
        source_row("ECN-0578 Software Update", product="Pipette"),
    ])
    stored = EcnService._parse_source_row(5, source_row(change_item="Old value"))
    assert stored is not None
    repository = MemoryEcnRepository([stored])
    service = EcnService(repository, google_driver)  # type: ignore[arg-type]

    result = service.check_sync()

    assert result.in_sync is False
    assert result.google_total == 2
    assert result.mongodb_total == 1
    assert result.changed[0].changed_fields == ["change_item"]
    assert result.missing_in_mongodb[0].ecn_number == "ECN-0578"


def test_create_ecn_creates_year_folder_record_folder_and_template_copy() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0576 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    result = service.create_ecn(
        EcnCreateRequest(
            ecn_number="ecn-0577",
            ecn_title="913-00061   Drawing Update",
            product_model="Flex",
            change_item="  D13、D18   Diode  ",
            change_date=date(2026, 10, 18),
            changed_by="Leo",
            change_category="drawing",
            affected_document="sop",
        )
    )

    year = datetime.now(ZoneInfo("Asia/Shanghai")).year
    assert driver.created_folders[0][1] == f"{year} ECN"
    assert driver.created_folders[1][1] == "ECN-0577 913-00061 Drawing Update"
    assert driver.copies == [
        (
            ECN_TEMPLATE_SPREADSHEET_ID,
            "folder-2",
            "ECN-0577 913-00061 Drawing Update",
        )
    ]
    assert result.record.origin == "created"
    assert result.record.product_name == "Flex"
    assert result.record.change_item == "D13、D18 Diode"
    assert result.record.change_date == "2026/10/18"
    assert result.record.changed_by == "Leo Liang"
    assert result.record.change_category == "drawing"
    assert result.record.affected_document == "sop"
    assert result.spreadsheet_url.endswith("/new-sheet/edit")
    assert repository.find_by_number("ECN-0577") is not None
    sheet_id, written = driver.sheet_writes[0]
    assert sheet_id == "new-sheet"
    assert written[ECN_PRODUCT_MODEL_RANGE] == "Flex"
    assert written[ECN_NUMBER_RANGE] == "ECN-0577"
    assert written[ECN_CREATED_DATE_RANGE] == "2026/10/18"
    for option, cell in ECN_CHANGE_CATEGORY_CELLS.items():
        assert written[f"'工程变更通知单'!{cell}"] == ("TRUE" if option == "drawing" else "FALSE")
    for option, cell in ECN_AFFECTED_DOCUMENT_CELLS.items():
        assert written[f"'工程变更通知单'!{cell}"] == ("TRUE" if option == "sop" else "FALSE")
    assert driver.rows[-1][4].value == "D13、D18 Diode"
    assert driver.rows[-1][7].value == "2026/10/18"
    assert driver.rows[-1][8].value == "Leo Liang"
    listed = service.list_records().records[0]
    assert (listed.change_item, listed.change_date, listed.changed_by) == (
        "D13、D18 Diode", "2026/10/18", "Leo Liang",
    )
    assert service.check_sync().in_sync is True


def test_list_uses_issued_date_from_ecn_spreadsheet() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row()])
    driver.issued_dates["record"] = "2026/10/16"
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    response = service.list_records()

    assert response.records[0].change_date == "2026/10/16"
    assert repository.find_by_number("ECN-0577").change_date == "2026/10/14"  # type: ignore[union-attr]


def test_list_reads_issued_date_from_older_sheet_title() -> None:
    driver = FakeEcnDriver([source_row()])
    driver.legacy_sheets.add("record")
    driver.issued_dates["record"] = "7/21/2026"
    service = EcnService(MemoryEcnRepository(), driver)  # type: ignore[arg-type]

    assert service.list_records().records[0].change_date == "7/21/2026"


def test_edit_details_prefill_choices_from_existing_sheet() -> None:
    driver = FakeEcnDriver([source_row()])
    driver.legacy_sheets.add("record")
    driver.issued_dates["record"] = "7/21/2026"
    driver.checkbox_values["record"] = {"'ECN'!AP24": "TRUE", "'ECN'!N88": "TRUE"}
    service = EcnService(MemoryEcnRepository(), driver)  # type: ignore[arg-type]
    record_id = service.list_records().records[0].id

    details = service.get_record_for_edit(record_id)

    assert details.change_date == "7/21/2026"
    assert details.change_category == "drawing"
    assert details.affected_document == "bom"


def test_create_ecn_normalizes_number_without_separator_before_database_insert() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0094 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    result = service.create_ecn(
        EcnCreateRequest(
            ecn_number="ECN0095",
            ecn_title="Drawing Update",
            product_model="OT-2",
            changed_by="Leo",
        )
    )

    assert result.record.ecn_number == "ECN-0095"
    assert result.record.id == "created:ECN-0095"
    assert repository.find_by_number("ECN-0095") == result.record
    assert driver.created_folders[1][1] == "ECN-0095 Drawing Update"


def test_create_ecn_rejects_duplicate_number_before_drive_mutation() -> None:
    existing = EcnService._parse_source_row(5, source_row())
    assert existing is not None
    repository = MemoryEcnRepository([existing])
    driver = FakeEcnDriver([source_row()])
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    with pytest.raises(EcnConflictError, match="ECN 编号已存在"):
        service.create_ecn(EcnCreateRequest(
            ecn_number="ECN-0577",
            ecn_title="Duplicate",
            product_model="Flex",
            changed_by="Leo",
        ))

    assert driver.created_folders == []
    assert driver.copies == []


@pytest.mark.parametrize("requested_number", ["ECN-0589", "ECN0589"])
def test_create_ecn_rejects_skipped_number_before_drive_mutation(
    requested_number: str,
) -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0557 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    with pytest.raises(EcnValidationError, match="当前应为 ECN-0558"):
        service.create_ecn(
            EcnCreateRequest(
                ecn_number=requested_number,
                ecn_title="Skipped number",
                product_model="Flex",
                changed_by="Leo",
            )
        )

    assert driver.created_folders == []
    assert driver.copies == []


def test_reserved_number_only_rows_are_not_imported() -> None:
    reserved = [GoogleSheetCell(value=value) for value in [
        "", "", "ECN", "ECN-0578", "", "", "", "", "", "", "Link", "",
    ]]

    assert EcnService._parse_source_row(574, reserved) is None


def reserved_row(number: int) -> list[GoogleSheetCell]:
    return [GoogleSheetCell(value=value) for value in [
        "", "", "", f"ECN-{number:04d}", "", "", "", "", "", "", "Link", "",
    ]]


def test_create_uses_matching_reservation_in_full_grid() -> None:
    rows = [[] for _ in range(591)] + [source_row("ECN-0601 Existing")]
    rows.extend(reserved_row(number) for number in range(602, 999))
    driver = FakeEcnDriver(rows)
    service = EcnService(MemoryEcnRepository(), driver)
    created = service.create_ecn(EcnCreateRequest(
        ecn_number="ECN-0602", ecn_title="New", product_model="Flex", changed_by="Leo",
    ))
    assert created.record.source_row == 597
    assert len(driver.rows) == 989
    assert driver.rows[592][3].value == "ECN-0602 New"
    assert driver.rows[593] == reserved_row(603)
    assert driver.rows[-1] == reserved_row(998)


@pytest.mark.parametrize("occupied", [
    GoogleSheetCell(value="Link", hyperlink="https://example.com/existing"),
    GoogleSheetCell(value="Link", formula='="Link"'),
    GoogleSheetCell(value="In progress"),
])
def test_creation_preserves_occupied_reservation(occupied: GoogleSheetCell) -> None:
    row = reserved_row(602)
    row[10] = occupied
    driver = FakeEcnDriver([source_row("ECN-0601 Existing"), row])
    with pytest.raises(EcnConflictError):
        EcnService._creation_row(driver.read_sheet_by_gid(ECN_MASTER_SPREADSHEET_ID, ECN_MASTER_SHEET_GID), "ECN-0602")


def test_retry_after_failed_master_write_reuses_only_matching_sheet() -> None:
    driver = FakeEcnDriver([source_row("ECN-0601 Existing"), reserved_row(602)])
    service = EcnService(MemoryEcnRepository(), driver)
    payload = EcnCreateRequest(
        ecn_number="ECN-0602", ecn_title="New", product_model="Flex", changed_by="Leo", change_date=date(2026, 12, 16),
    )
    write = driver.write_spreadsheet_row
    driver.write_spreadsheet_row = Mock(side_effect=GoogleDriverError("grid limits"))
    with pytest.raises(GoogleDriverError):
        service.create_ecn(payload)
    driver.write_spreadsheet_row = write
    driver.list_files_in_folder = Mock(return_value=[GoogleDriveFile(
        id="new-sheet", name="ECN-0602 New", mime_type="application/vnd.google-apps.spreadsheet",
    )])
    rows = [[""] * 75 for _ in range(88)]
    rows[13][12], rows[13][42], rows[17][74] = "Flex", "ECN-0602", "2026-12-16"
    for column in (16, 29, 42, 56, 74):
        rows[23][column - 1] = "FALSE"
    for column in (2, 14, 26, 40, 56):
        rows[87][column - 1] = "FALSE"
    driver.read_spreadsheet_values = Mock(return_value=rows)
    with pytest.raises(EcnConflictError):
        service.create_ecn(payload.model_copy(update={"product_model": "Gripper"}))
    assert driver.rows[1] == reserved_row(602)
    result = service.create_ecn(payload)
    assert result.record.source_row == 6
    assert len(driver.copies) == len(driver.sheet_writes) == 1
    assert len(driver.created_folders) == 2


def test_list_records_supports_number_ascending_and_descending() -> None:
    repository = MemoryEcnRepository()
    service = EcnService(repository, FakeEcnDriver([
        source_row("ECN-999 Earlier"),
        source_row("ECN-1000 Later"),
    ]))  # type: ignore[arg-type]

    ascending = service.list_records(sort_order="asc")
    descending = service.list_records(sort_order="desc")

    assert [record.ecn_number for record in ascending.records] == ["ECN-999", "ECN-1000"]
    assert [record.ecn_number for record in descending.records] == ["ECN-1000", "ECN-999"]


def test_delete_only_latest_removes_master_row_folder_and_mongo_record() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0576 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]
    created = service.create_ecn(EcnCreateRequest(
        ecn_number="ECN-0577", ecn_title="New", product_model="Flex", changed_by="Leo",
    )).record
    assert created.source_row == 6
    with pytest.raises(EcnConflictError, match="只能删除"):
        service.delete_ecn(next(record.id for record in repository.records.values() if record.ecn_number == "ECN-0576"))
    assert driver.trashed == []

    service.delete_ecn(created.id)

    assert driver.trashed == ["new-sheet", "folder-2"]
    assert driver.deleted_rows == [6]
    assert repository.find_by_id(created.id) is None
    assert service.list_records().next_ecn_number == "ECN-0577"


def test_delete_latest_ignores_master_rows_without_an_ecn_number() -> None:
    legacy_row = [GoogleSheetCell(value=value) for value in (
        "", "OT3", "Note", "Legacy row", "", "", "", "", "", "", "", "",
    )]
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([legacy_row, source_row("ECN-0576 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]
    created = service.create_ecn(EcnCreateRequest(
        ecn_number="ECN-0577", ecn_title="New", product_model="Flex", changed_by="Leo",
    )).record

    service.delete_ecn(created.id)

    assert repository.find_by_id(created.id) is None
    assert driver.deleted_rows == [7]


@pytest.mark.parametrize("table", ["eng", "ipqc"])
def test_cached_list_never_reads_google_even_when_empty(table: str) -> None:
    repository = Mock()
    repository.list.return_value = ([], 0)
    repository.approval_index.return_value = {}
    repository.max_sequence_number.return_value = None
    repository.changed_by_options.return_value = []
    repository.status_options.return_value = []
    driver = Mock()
    service = EcnService(repository, driver)

    result = service.list_records(table=table, bootstrap=False, refresh_issued_dates=False)

    assert not result.bootstrapped
    assert not result.records
    repository.google_count.assert_not_called()
    driver.read_sheet_by_gid.assert_not_called()


def test_uncreated_approval_keys_use_ipqc_and_share_one_filter():
    repository = MemoryEcnRepository([
        EcnRecord(id="eng-1", ecn_number="ECN-0599"),
        EcnRecord(id="eng-2", ecn_number="ECN-0599-1"),
        EcnRecord(id="ipqc-1", table="ipqc", form_number="QR-ENG-599"),
    ])
    service = EcnService(repository, Mock())
    result = service.list_records(approval_status=["未创建"], bootstrap=False, refresh_issued_dates=False)
    assert result.approval_status_options == ["未创建"]
    assert {row.id: row.ipqc_registered for row in result.records} == {"eng-1": True, "eng-2": False}
    assert all(row.approval_status_key == "NOT_CREATED" for row in result.records)
    assert all(row.approval_status == "未创建" for row in result.records)
    repository.records["ipqc-2"] = EcnRecord(id="ipqc-2", table="ipqc", ecn_number="ECN-0599-1")
    service.assign_statuses(list(repository.records.values()))
    assert all(row.ipqc_registered for row in repository.records.values())


def test_registration_is_independent_of_approval():
    repository = Mock()
    repository.ipqc_keys.return_value = {(1,), (4,)}
    records = [EcnRecord(id=status, ecn_number=f"ECN-{index:04d}", approval_status=status)
               for index, status in enumerate(("已完成", "审批中", "已退回修改", "Error"), 1)]
    records.append(EcnRecord(id="ipqc", table="ipqc", ecn_number="ECN-0600"))
    EcnService(repository, Mock()).assign_statuses(records)
    assert [row.approval_status_key for row in records] == ["APPROVED", "OTHER", "OTHER", "ERROR", "NOT_CREATED"]
    assert [row.ipqc_registered for row in records] == [True, False, False, True, True]
    repository.ipqc_keys.assert_called_once()


def test_multiple_approvals_and_registration_filter_compose():
    repository = MemoryEcnRepository([
        EcnRecord(id="1", ecn_number="ECN-0001", approval_status="已完成"),
        EcnRecord(id="2", ecn_number="ECN-0002", approval_status="审批中"),
        EcnRecord(id="3", ecn_number="ECN-0003", approval_status="已完成"),
        EcnRecord(id="4", ecn_number="ECN-0004", approval_status="未创建"),
        EcnRecord(id="ipqc", table="ipqc", ecn_number="ECN-0001"),
    ])
    service = EcnService(repository, Mock())
    filters = dict(approval_status=["已完成", "审批中"], bootstrap=False, refresh_issued_dates=False)
    assert service.list_records(**filters).total == 3
    assert [row.id for row in service.list_records(ipqc_registered=False, **filters).records] == ["3", "2"]
    assert [row.id for row in service.list_records(ipqc_registered=True, **filters).records] == ["1"]


def test_approval_filter_applies_before_pagination_and_keeps_all_options():
    repository = MemoryEcnRepository([
        EcnRecord(id=str(index), ecn_number=f"ECN-{index:04d}", approval_status="审批中" if index % 2 else "未创建")
        for index in range(1, 26)
    ])
    service = EcnService(repository, Mock())
    result = service.list_records(approval_status=["审批中"], page=2, page_size=10,
                                  bootstrap=False, refresh_issued_dates=False)
    assert result.total == 13
    assert [record.id for record in result.records] == ["5", "3", "1"]
    assert set(result.approval_status_options) == {"审批中", "未创建"}
    assert service.list_records(approval_status=["Error"], bootstrap=False, refresh_issued_dates=False).total == 0


def test_approval_refresh_scopes_and_preserves_success_after_failure(monkeypatch):
    snapshot = {}
    collection = Mock()
    collection.find_one.return_value = snapshot

    def update(selector, changes, upsert):
        for path, value in changes["$set"].items():
            field, _, key = path.partition(".")
            if key:
                snapshot.setdefault(field, {})[key] = value
            else:
                snapshot[field] = value

    collection.update_one.side_effect = update
    monkeypatch.setattr("modules.ecn.approval.get_message_database", lambda: {"ecn_approvals": collection})
    monkeypatch.setenv("ECN_STATUS_API_KEY", "test-only")
    item = {"ecnNumber": "ecn-0580", "status": "PENDING", "statusName": "审批中"}
    request = Mock(side_effect=[
        httpx.Response(200, json={"total": 1, "items": [item]}),
        httpx.ReadTimeout("timeout"),
        httpx.Response(200, json={"total": 1, "items": []}),
        httpx.Response(200, json={"total": 0, "items": []}),
        httpx.Response(401),
        httpx.Response(200, json={"total": 1, "items": [item]}),
    ])
    monkeypatch.setattr("modules.ecn.approval.httpx.get", request)
    records = [EcnRecord(id="1", ecn_number="ECN-0580"),
               EcnRecord(id="2", table="ipqc", ecn_number="ECN-580")]
    assert refresh_approvals() == {"failed": False}
    assert request.call_args.kwargs["params"] is None
    assert request.call_args.kwargs["headers"] == {"X-ECN-API-Key": "test-only"}
    populate_approvals(records)
    assert [row.approval_status for row in records] == ["审批中", "未创建"]
    snapshot["statuses"]["ECN-580"] = "Undefined"
    assert refresh_approvals(records[0]) == {"approval_status": "Error"}
    assert request.call_args.kwargs["params"] == {"ecnNumber": "ECN-0580"}
    populate_approvals(records)
    assert [row.approval_status for row in records] == ["Error", "未创建"]
    assert refresh_approvals() == {"failed": True}
    assert snapshot["statuses"]["ECN-0580"] == "审批中"
    assert refresh_approvals(records[0]) == {"approval_status": "未创建"}
    populate_approvals(records)
    assert [row.approval_status for row in records] == ["未创建", "Error"]
    assert refresh_approvals() == {"failed": True}
    assert refresh_approvals() == {"failed": False}
    populate_approvals(records)
    assert [row.approval_status for row in records] == ["审批中", "未创建"]


def test_ipqc_refresh_requires_product_or_issuer_and_defaults_blank_status() -> None:
    headers = ["序号", "产品型号", "ECN编号", "ECN发行人", "ECN链接", "发行日期", *([""] * 10), "状态"]
    rows = [
        headers,
        ["1", "Flex", "ECN-0579", "Leo", "Link", *([""] * 11), "  "],
        ["2", "Flex", "ECN-0580", *([""] * 13), "Closed"],
        [],
        ["3", "  ", "ECN-0592", " ", *([""] * 12), "TBD"],
        ["4", "", "ECN-0596", "Leo", "", "2026/12/16"],
        ["5", "Gripper", "invalid"],
        ["", "", "ECN-0696"],
    ]
    cells = [[GoogleSheetCell(value=value) for value in row] for row in rows]
    cells[1][4] = GoogleSheetCell(value="Link", hyperlink="https://example.com/579")
    driver = Mock()
    driver.read_sheet_by_gid.return_value = GoogleSheetData(
        spreadsheet_id="ipqc", sheet_id=1, title="IPQC", cells=[[], [], [], *cells],
    )
    placeholder = EcnRecord(id="google:ipqc:1:8", table="ipqc", source_row=8, ecn_number="ECN-0592")
    repository = MemoryEcnRepository([placeholder])
    service = EcnService(repository, driver)

    result = service.sync_from_google(table="ipqc")

    assert result.in_sync
    assert result.google_total == result.mongodb_total == 3
    assert placeholder.id not in repository.records
    records = repository.master_records("ipqc")
    assert [(record.source_row, record.ecn_number) for record in records] == [
        (5, "ECN-0579"), (6, "ECN-0580"), (9, "ECN-0596"),
    ]
    assert [record.extra_fields["status"] for record in records] == [
        "undefined", "Closed", "undefined",
    ]
    assert records[0].record_url == "https://example.com/579"
    assert records[2].change_date == "2026/12/16"


def test_ipqc_refresh_includes_status_changes_and_keeps_cache_on_empty_sheet() -> None:
    cached = EcnRecord(id="ipqc:5", table="ipqc", source_row=5, extra_fields={"status": "open"})
    updated = cached.model_copy(update={"extra_fields": {"status": "closed"}})
    repository = MemoryEcnRepository([cached])
    service = EcnService(repository, Mock())
    service._read_google_records = Mock(side_effect=[[updated], []])

    assert service.sync_from_google(table="ipqc").in_sync
    assert repository.records[cached.id].extra_fields["status"] == "closed"
    with pytest.raises(RuntimeError, match="已保留本地数据"):
        service.sync_from_google(table="ipqc")
    assert repository.records[cached.id] == updated


def test_eng_refresh_uses_one_snapshot_and_skips_unchanged_writes() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row()])
    service = EcnService(repository, driver)
    driver.read_sheet_by_gid = Mock(wraps=driver.read_sheet_by_gid)
    repository.sync_google_records = Mock(wraps=repository.sync_google_records)

    assert service.sync_from_google().in_sync
    assert service.sync_from_google().in_sync
    assert driver.read_sheet_by_gid.call_count == 2
    repository.sync_google_records.assert_called_once()
    assert not driver.sheet_writes


def test_eng_refresh_preserves_created_record_when_row_moves() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0576 Existing")])
    service = EcnService(repository, driver)
    created = service.create_ecn(EcnCreateRequest(
        ecn_number="ECN-0577", ecn_title="New", product_model="Flex", changed_by="Leo",
    )).record
    driver.rows.insert(0, source_row("ECN-0575 Inserted"))
    driver.rows[-1][4] = GoogleSheetCell(value="Edited in Sheets")
    driver.sheet_writes.clear()

    result = service.sync_from_google()

    assert result.in_sync
    assert result.mongodb_total == result.google_total == 3
    updated = repository.records[created.id]
    assert updated.folder_id == created.folder_id
    assert updated.source_row == 7
    assert updated.change_item == "Edited in Sheets"
    assert not driver.sheet_writes


def test_eng_refresh_preserves_cache_when_sheet_is_empty() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row()])
    service = EcnService(repository, driver)
    service.ensure_bootstrapped()
    driver.rows.clear()

    with pytest.raises(RuntimeError, match="已保留本地数据"):
        service.sync_from_google()
    assert repository.google_count() == 1


def test_new_record_stays_in_sync_with_master_sheet() -> None:
    repository = MemoryEcnRepository()
    service = EcnService(repository, FakeEcnDriver([source_row("ECN-0576 Existing")]))  # type: ignore[arg-type]
    service.create_ecn(EcnCreateRequest(ecn_number="ECN-0577", ecn_title="New", product_model="Flex", changed_by="Leo"))

    assert service.check_sync().in_sync is True


def test_edit_updates_master_sheet_and_mongo() -> None:
    record = EcnService._parse_source_row(5, source_row())
    assert record is not None
    repository = MemoryEcnRepository([record])
    driver = FakeEcnDriver([source_row()])
    service = EcnService(repository, driver)  # type: ignore[arg-type]

    updated = service.update_ecn(record.id, EcnUpdateRequest(
        ecn_title="Updated title", product_name="Flex", change_item="Motor",
        before_change="A", after_change="B", change_date="2026/10/19",
        changed_by="Leo", approved_by="Frank", duro_number="ECO-1",
    ))

    assert updated.ecn_number == "ECN-0577"
    assert repository.find_by_id(record.id) == updated
    assert next(values for sheet_id, values in driver.sheet_writes if sheet_id == ECN_MASTER_SPREADSHEET_ID)["'ECN Records'!D5"] == "ECN-0577 Updated title"


def test_edit_created_ecn_updates_shared_form_options_and_issued_date() -> None:
    repository = MemoryEcnRepository()
    driver = FakeEcnDriver([source_row("ECN-0576 Existing")])
    service = EcnService(repository, driver)  # type: ignore[arg-type]
    created = service.create_ecn(EcnCreateRequest(
        ecn_number="ECN-0577", ecn_title="Initial", product_model="Flex",
        change_item="Original", changed_by="Leo", change_category="drawing",
        affected_document="sop",
    )).record

    updated = service.update_ecn(created.id, EcnUpdateRequest(
        ecn_title="Updated", product_name="Flex", change_item="Motor",
        before_change="A", after_change="B", change_date="2026/10/20",
        changed_by="Leo", change_category="software", affected_document="bom",
        approved_by="Frank", duro_number="ECO-1",
    ))

    assert updated.change_category == "software"
    assert updated.affected_document == "bom"
    assert service.list_records().records[0].change_date == "2026/10/20"
    sheet_id, written = driver.sheet_writes[-1]
    assert sheet_id == "new-sheet"
    assert written[ECN_CREATED_DATE_RANGE] == "2026/10/20"
    assert written["'工程变更通知单'!P24"] == "TRUE"
    assert written["'工程变更通知单'!AP24"] == "FALSE"
    assert written["'工程变更通知单'!N88"] == "TRUE"
    assert written["'工程变更通知单'!Z88"] == "FALSE"
    assert driver.renamed_files == [
        ("folder-2", "ECN-0577 Updated"), ("new-sheet", "ECN-0577 Updated"),
    ]
    details = service.get_record_for_edit(created.id)
    assert details.change_category == "software"
    assert details.affected_document == "bom"
