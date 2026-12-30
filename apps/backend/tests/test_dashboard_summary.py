from __future__ import annotations

from types import SimpleNamespace

from modules.system import dashboard as dashboard_service


class FakeUser:
    username = "jerome.li@opentrons.com"
    role = "admin"


def test_summarize_software_groups_versions(monkeypatch):
    monkeypatch.setattr(
        dashboard_service.software_management,
        "list_online_robots",
        lambda: {
            "robots": [
                {"api_version": "8.5.1"},
                {"api_version": "8.5.1"},
                {"api_version": "8.6.0"},
                {"api_version": None},
            ]
        },
    )
    monkeypatch.setattr(
        dashboard_service.software_management,
        "list_jobs",
        lambda: [{"status": "running"}, {"status": "failed"}, {"status": "success"}],
    )
    monkeypatch.setattr(
        dashboard_service.software_management,
        "list_schedules",
        lambda: [{"enabled": True}, {"enabled": False}],
    )

    summary = dashboard_service.summarize_software()

    assert summary["online"] == 4
    assert summary["versions"][0] == {"version": "8.5.1", "count": 2}
    assert {"version": "未知", "count": 1} in summary["versions"]
    assert summary["active_jobs"] == 1
    assert summary["failed_jobs"] == 1
    assert summary["enabled_schedules"] == 1


def test_summarize_bom_counts_comparison_status(monkeypatch):
    documents = [
        {
            "alert_count": 1,
            "tests": {
                "test1": {"comparison_status": "PASS"},
                "test2": {"comparison_status": "FAIL"},
                "test3": {},
            },
        },
        {
            "alert_count": 0,
            "tests": {
                "test1": {"comparison_status": "TODO"},
                "test2": {"comparison_status": "N/A"},
            },
        },
    ]
    monkeypatch.setattr(
        dashboard_service.version_records,
        "_get_collection",
        lambda: SimpleNamespace(find=lambda *args, **kwargs: documents),
    )

    summary = dashboard_service.summarize_bom()

    assert summary == {
        "records": 2,
        "checks": 5,
        "passed": 1,
        "failed": 1,
        "pending": 2,
        "na": 1,
        "alerts": 1,
    }


def test_summarize_upload_product_trend_uses_month_share(monkeypatch):
    records = [
        {
            "request_started_at": "2026-12-29T10:00:00+08:00",
            "file_desc": {"model": "Flex"},
            "status": "success",
        },
        {
            "request_started_at": "2026-12-29T11:00:00+08:00",
            "file_desc": {"model": "Flex"},
            "status": "success",
        },
        {
            "request_started_at": "2026-12-29T12:00:00+08:00",
            "file_desc": {"model": "P1000M"},
            "status": "failed",
        },
        {
            "request_started_at": "2026-12-30T09:00:00+08:00",
            "file_desc": {"model": "P50M"},
            "status": "success",
        },
        {
            "request_started_at": "2026-12-30T09:30:00+08:00",
            "file_desc": {"model": "UNKNOWN"},
            "status": "success",
        },
        {
            "request_started_at": "2026-11-01T09:00:00+08:00",
            "file_desc": {"model": "Flex"},
            "status": "success",
        },
    ]
    monkeypatch.setattr(dashboard_service, "_today", lambda: "2026-12-30")
    monkeypatch.setattr(
        dashboard_service.upload_record_service,
        "list_upload_records",
        lambda start_date=None, end_date=None: records,
    )

    trend = dashboard_service.summarize_upload_product_trend()
    products = {item["model"]: item for item in trend["products"]}

    assert trend["start_date"] == "2026-12-01"
    assert trend["end_date"] == "2026-12-30"
    assert len(trend["days"]) == 30
    assert trend["daily_total"][-2] == 3
    assert trend["daily_total"][-1] == 1
    assert products["Flex"]["total"] == 2
    assert products["Flex"]["share"] == 50.0
    assert products["Flex"]["daily_share"][-2] == 66.7
    assert products["P1000M"]["daily_share"][-2] == 33.3
    assert products["P50M"]["daily_share"][-1] == 100.0
    assert "UNKNOWN" not in products


def test_build_dashboard_summary_filters_modules(monkeypatch):
    monkeypatch.setattr(dashboard_service, "_user_modules", lambda user: {"product_line_tests"})
    monkeypatch.setattr(dashboard_service, "summarize_system_health", lambda: {"status": "ok", "functions": []})
    monkeypatch.setattr(dashboard_service, "summarize_system_risk", lambda user: {"overall": 12.0, "levels": []})
    monkeypatch.setattr(dashboard_service, "summarize_uploads", lambda: {"total": 3})
    monkeypatch.setattr(dashboard_service, "summarize_devices", lambda: {"online": 2})
    monkeypatch.setattr(dashboard_service, "summarize_software", lambda: {"online": 2})

    payload = dashboard_service.build_dashboard_summary(FakeUser())

    assert payload["uploads"]["total"] == 3
    assert "devices" in payload
    assert "software" in payload
    assert "system_health" in payload
    assert "system_risk" in payload
    assert "bom" not in payload
    assert "bridge_tokens" not in payload


def test_summarize_system_health_shares_sum_to_100(monkeypatch):
    monkeypatch.setattr(
        dashboard_service.health_service,
        "get_cached_health_status",
        lambda: {
            "checked_at": "2026-12-30T00:00:00+00:00",
            "services": {
                "system_service": {"status": "running"},
                "google_drive": {"status": "healthy"},
                "slack": {"status": "healthy"},
            },
        },
    )
    monkeypatch.setattr(dashboard_service, "_sample_process_resources", lambda: {
        "cpu_percent": 4.2,
        "memory_mb": 256.0,
        "memory_percent": 3.1,
    })
    monkeypatch.setattr(dashboard_service.setting, "use_sqlite_persistence", lambda: True)
    monkeypatch.setattr(
        dashboard_service,
        "get_platform_store",
        lambda: {"system_health": type("C", (), {"find_one": staticmethod(lambda *_: {})})()},
    )
    monkeypatch.setattr(
        dashboard_service,
        "_cached_collection_weight",
        lambda name: {
            "data_upload_records": ("ok", 20),
            "robot_version_records": ("ok", 5),
            "ecn_risk_scan_results": ("ok", 4),
        }.get(name, ("ok", 0)),
    )
    monkeypatch.setattr(
        dashboard_service.robot_service,
        "load_robot_scan_cache",
        lambda *_: {"total": 10, "last_error": None, "refreshing": False},
    )

    summary = dashboard_service.summarize_system_health()
    shares = [item["resource_share"] for item in summary["functions"]]

    assert summary["status"] == "ok"
    assert summary["healthy"] == 6
    assert summary["cpu_percent"] == 4.2
    assert len(summary["functions"]) == 6
    assert abs(sum(shares) - 100) < 0.6
    assert {item["id"] for item in summary["functions"]} == {
        "system",
        "database",
        "uploads",
        "devices",
        "versions",
        "engineering",
    }


def test_summarize_system_risk_levels_sum_to_100(monkeypatch):
    monkeypatch.setattr(
        dashboard_service.health_service,
        "get_cached_health_status",
        lambda: {
            "checked_at": "2026-12-30T00:00:00+00:00",
            "services": {
                "system_service": {"status": "running"},
                "google_drive": {"status": "healthy"},
                "slack": {"status": "healthy"},
            },
        },
    )
    monkeypatch.setattr(dashboard_service, "_user_modules", lambda user: {"product_line_tests"})
    monkeypatch.setattr(dashboard_service, "_sample_process_resources", lambda: {
        "cpu_percent": 12.0,
        "memory_mb": 180.0,
        "memory_percent": 2.0,
    })
    monkeypatch.setattr(dashboard_service, "_sample_host_memory_percent", lambda: 41.0)
    monkeypatch.setattr(dashboard_service, "_sample_disk_usage", lambda: (55.0, 80.0))
    monkeypatch.setattr(dashboard_service, "_sample_database_latency_ms", lambda: ("ok", 18.0))
    monkeypatch.setattr(dashboard_service, "_count_documents", lambda name, query=None: 4 if query else 20)
    monkeypatch.setattr(dashboard_service.setting, "use_sqlite_persistence", lambda: True)
    monkeypatch.setattr(
        dashboard_service.robot_service,
        "load_robot_scan_cache",
        lambda *_: {"total": 10, "offline_count": 1, "abnormal_count": 0, "last_error": None},
    )

    summary = dashboard_service.summarize_system_risk(FakeUser())
    shares = [item["share"] for item in summary["levels"]]

    assert 0 <= summary["overall"] <= 100
    assert summary["level"] in {"L", "M", "H", "C"}
    assert {item["id"] for item in summary["factors"]} == {
        "account",
        "usage",
        "cpu",
        "memory",
        "network",
        "devices",
        "database",
        "storage",
        "integrations",
    }
    assert abs(sum(shares) - 100) < 0.6
