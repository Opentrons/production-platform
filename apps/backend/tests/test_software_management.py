from __future__ import annotations

from modules.robots import software_management as service
from modules.robots import software_release


def test_version_key_orders_prerelease_before_release():
    assert software_release.version_key("10.1.0-alpha.6") < software_release.version_key("10.1.0")
    assert software_release.version_key("10.1.0") < software_release.version_key("10.1.1")
    assert software_release.channel_for("10.2.0-beta.1") == "beta"
    assert software_release.channel_for("v10.2.0") == "release"


def test_remote_catalog_filters_release_and_beta(monkeypatch):
    monkeypatch.setattr(
        software_release,
        "flex_builds",
        lambda: {
            "10.2.0": {"system": "https://builds.example/10.2.0.zip"},
            "10.2.0-beta.1": {"system": "https://builds.example/10.2.0-beta.1.zip"},
            "9.1.2": {"system": "https://builds.example/9.1.2.zip"},
        },
    )
    monkeypatch.setattr(
        software_release,
        "github_releases",
        lambda: [{"tag_name": "v10.2.0", "prerelease": False, "assets": [{"name": "ot3-system-10.2.0.zip", "browser_download_url": "https://github.example/ot3-system-10.2.0.zip"}]}],
    )

    release = software_release.list_remote_images("release")
    beta = software_release.list_remote_images("beta")

    assert [item["version"] for item in release["images"]] == ["10.2.0", "9.1.2"]
    assert [item["version"] for item in beta["images"]] == ["10.2.0-beta.1"]
    assert release["latest"] == "10.2.0"


def test_github_failure_is_not_incomplete_when_builds_exist(monkeypatch):
    software_release._CACHE.clear()
    monkeypatch.setattr(
        software_release,
        "flex_builds",
        lambda: {"10.2.0": {"system": "https://builds.example/10.2.0.zip"}},
    )

    def _failed():
        raise RuntimeError("403 rate limit")

    monkeypatch.setattr(software_release, "github_releases", _failed)
    catalog = software_release.list_remote_images("release")
    assert catalog["github_error"] is None
    assert catalog["images"][0]["version"] == "10.2.0"
    assert catalog["latest"] == "10.2.0"


def test_github_rate_limit_falls_back_to_atom(monkeypatch):
    software_release._CACHE.clear()
    monkeypatch.setattr(
        software_release,
        "flex_builds",
        lambda: {"10.2.0": {"system": "https://builds.example/10.2.0.zip"}},
    )
    def _rate_limited():
        raise RuntimeError("403 rate limit")

    monkeypatch.setattr(software_release, "_github_releases_api", _rate_limited)
    monkeypatch.setattr(
        software_release,
        "_github_releases_atom",
        lambda: [{"tag_name": "v10.2.0", "prerelease": False, "assets": []}],
    )

    catalog = software_release.list_remote_images("release")
    assert catalog["github_error"] is None
    assert catalog["images"][0]["label"] == "10.2.0 · GitHub"


def test_create_schedule_and_skip_current_robots(monkeypatch, tmp_path):
    stored = {"schedules": {}, "jobs": {}}

    class FakeCollection:
        def __init__(self, bucket):
            self.bucket = bucket

        def create_index(self, *args, **kwargs):
            return None

        def find(self, query=None, projection=None):
            return list(self.bucket.values())

        def find_one(self, query=None, projection=None):
            return self.bucket.get((query or {}).get("id"))

        def update_one(self, query, update, upsert=False):
            doc = dict(update.get("$set") or {})
            self.bucket[query["id"]] = doc

        def delete_one(self, query):
            existed = query["id"] in self.bucket
            self.bucket.pop(query["id"], None)
            return type("Result", (), {"deleted_count": 1 if existed else 0})()

    monkeypatch.setattr(service, "_jobs_collection", lambda: FakeCollection(stored["jobs"]))
    monkeypatch.setattr(service, "_schedules_collection", lambda: FakeCollection(stored["schedules"]))
    monkeypatch.setattr(service, "_JOBS", {})
    monkeypatch.setattr(service, "_LOADED", True)
    monkeypatch.setattr(
        service,
        "list_online_robots",
        lambda: {
            "robots": [
                {"ip": "192.168.6.11", "name": "SIM-FLEX-A", "api_version": "8.3.0"},
                {"ip": "192.168.6.12", "name": "SIM-FLEX-B", "api_version": "10.2.0"},
            ],
            "count": 2,
        },
    )
    monkeypatch.setattr(
        service,
        "list_catalog",
        lambda source, channel: {
            "latest": "10.2.0",
            "images": [{"name": "ot3-system-10.2.0.zip", "version": "10.2.0"}],
        },
    )
    started = []
    monkeypatch.setattr(service._WORKERS, "submit", lambda *args, **kwargs: started.append(args))

    schedule = service.create_schedule(ips=["192.168.6.11", "192.168.6.12"], channel="release", interval="daily")
    assert schedule["interval"] == "daily"
    assert [robot["ip"] for robot in schedule["robots"]] == ["192.168.6.11", "192.168.6.12"]
    assert [robot["name"] for robot in schedule["robots"]] == ["SIM-FLEX-A", "SIM-FLEX-B"]
    assert schedule["last_version"] == "10.2.0"

    due = service.run_due_schedules()
    assert due[0]["latest"] == "10.2.0"
    assert due[0]["job"]["robots"][0]["ip"] == "192.168.6.11"
    assert started

    deleted = service.delete_schedule(schedule["id"])
    assert deleted["deleted"] is True


def test_schedule_targets_use_robot_names(monkeypatch):
    stored = {"schedules": {}, "jobs": {}}

    class FakeCollection:
        def __init__(self, bucket):
            self.bucket = bucket

        def create_index(self, *args, **kwargs):
            return None

        def find(self, query=None, projection=None):
            return list(self.bucket.values())

        def find_one(self, query=None, projection=None):
            return self.bucket.get((query or {}).get("id"))

        def update_one(self, query, update, upsert=False):
            doc = dict(update.get("$set") or {})
            self.bucket[query["id"]] = doc

        def delete_one(self, query):
            existed = query["id"] in self.bucket
            self.bucket.pop(query["id"], None)
            return type("Result", (), {"deleted_count": 1 if existed else 0})()

    monkeypatch.setattr(service, "_jobs_collection", lambda: FakeCollection(stored["jobs"]))
    monkeypatch.setattr(service, "_schedules_collection", lambda: FakeCollection(stored["schedules"]))
    monkeypatch.setattr(service, "_JOBS", {
        "job-1": {
            "id": "job-1",
            "created_at": "2026-12-29T03:31:11+00:00",
            "robots": [
                {"ip": "192.168.6.11", "name": "FLEX-A", "api_version": "10.2.0"},
                {"ip": "192.168.6.12", "name": "FLEX-B", "api_version": "10.2.0"},
            ],
        }
    })
    monkeypatch.setattr(service, "_LOADED", True)
    monkeypatch.setattr(service, "_REMEMBERED_ROBOTS", {})
    monkeypatch.setattr(service, "list_online_robots", lambda: {"robots": [], "count": 0})
    monkeypatch.setattr(service, "_scan_robot_index", lambda: {})
    monkeypatch.setattr(service, "_probe_robot_identity", lambda ip, port=None: {})
    monkeypatch.setattr(
        service,
        "list_catalog",
        lambda source, channel: {
            "latest": "10.2.0",
            "images": [{"name": "ot3-system-10.2.0.zip", "version": "10.2.0"}],
        },
    )
    monkeypatch.setattr(
        service.robot_service,
        "get_robot_scan_cache_collection",
        lambda: FakeCollection({}),
    )

    stored["schedules"]["sched-1"] = {
        "id": "sched-1",
        "channel": "release",
        "interval": "daily",
        "enabled": True,
        "robots": [
            {"ip": "192.168.6.11", "name": "192.168.6.11", "api_version": None},
            {"ip": "192.168.6.12", "name": "192.168.6.12", "api_version": None},
        ],
        "last_version": None,
        "created_at": "2026-12-29T03:39:19+00:00",
    }

    listed = service.list_schedules()
    assert [robot["name"] for robot in listed[0]["robots"]] == ["FLEX-A", "FLEX-B"]
    assert listed[0]["last_version"] == "10.2.0"

    created = service.create_schedule(
        ips=["192.168.6.13"],
        channel="release",
        interval="weekly",
        robots=[{"ip": "192.168.6.13", "name": "FLEX-C", "api_version": "9.1.2"}],
    )
    assert created["robots"][0]["name"] == "FLEX-C"
    assert created["last_version"] == "10.2.0"
