"""Scan installable Flex system images from local disk, GitHub, and Opentrons builds."""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Any
from urllib.parse import unquote

import requests

from modules.robots.system_images import IMAGE_PATTERN, list_images

FLEX_RELEASES = "https://builds.opentrons.com/ot3-oe/releases.json"
GITHUB_RELEASES = "https://api.github.com/repos/Opentrons/opentrons/releases"
GITHUB_RELEASES_ATOM = "https://github.com/Opentrons/opentrons/releases.atom"
FLEX_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-(?:alpha|beta)\.\d+)?$")
CUSTOMER_TAG = re.compile(r"^v?\d+\.\d+\.\d+$")
ATOM_TAG = re.compile(r"/releases/tag/([^\"'<\s]+)")
_PRE = {"a": "alpha", "b": "beta"}
CACHE_TTL_S = 30 * 60
FAILURE_TTL_S = 60
_CACHE_LOCK = threading.RLock()
_CACHE: dict[str, tuple[float, Any]] = {}


def version_parts(text: str | None) -> tuple[list[int], list[str]]:
    tokens = [_PRE.get(tok, tok) for tok in re.findall(r"\d+|[a-z]+", (text or "").lower())]
    if tokens[:1] == ["v"]:
        tokens = tokens[1:]
    cut = next((i for i, tok in enumerate(tokens) if not tok.isdigit()), len(tokens))
    release = [int(tok) for tok in tokens[:cut]]
    while release and release[-1] == 0:
        release.pop()
    return release, tokens[cut:]


def version_key(text: str | None) -> tuple:
    release, pre = version_parts(text)
    return release, not pre, [int(tok) if tok.isdigit() else tok for tok in pre]


def normalize_version(tag: str | None) -> str:
    value = (tag or "").strip()
    return value[1:] if value.startswith("v") else value


def image_name_for(version: str) -> str:
    return f"ot3-system-{normalize_version(version)}.zip"


def channel_for(version: str) -> str:
    normalized = normalize_version(version).lower()
    if "-alpha." in normalized or "-beta." in normalized:
        return "beta"
    return "release"


def _github_token() -> str:
    return (os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or "").strip()


def _request_headers(*, github_api: bool = False) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json" if github_api else "application/json",
        "User-Agent": "production-platform-software-management",
    }
    token = _github_token()
    if github_api and token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _cache_get(key: str) -> Any | None:
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if not hit:
            return None
        expires_at, value = hit
        if expires_at < time.monotonic():
            _CACHE.pop(key, None)
            return None
        return value


def _cache_set(key: str, value: Any, ttl: int) -> Any:
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic() + ttl, value)
    return value


def _get_json(url: str, timeout: int = 20, *, github_api: bool = False) -> Any:
    response = requests.get(url, headers=_request_headers(github_api=github_api), timeout=timeout)
    response.raise_for_status()
    return response.json()


def flex_builds() -> dict[str, dict]:
    cached = _cache_get("flex_builds")
    if cached is not None:
        return cached
    payload = _get_json(FLEX_RELEASES)
    builds: dict[str, dict] = {}
    if isinstance(payload, dict):
        builds.update(payload.get("production") or {})
        builds.update(payload.get("productionV2") or {})
    result = {
        version: entry
        for version, entry in builds.items()
        if FLEX_VERSION.match(str(version)) and isinstance(entry, dict) and entry.get("system")
    }
    return _cache_set("flex_builds", result, CACHE_TTL_S)


def _github_releases_api() -> list[dict]:
    releases: list[dict] = []
    for page in range(1, 6):
        payload = _get_json(f"{GITHUB_RELEASES}?per_page=100&page={page}", timeout=25, github_api=True)
        if not isinstance(payload, list) or not payload:
            break
        releases.extend(item for item in payload if isinstance(item, dict))
        if len(payload) < 100:
            break
    return releases


def _github_releases_atom() -> list[dict]:
    response = requests.get(
        GITHUB_RELEASES_ATOM,
        headers={"Accept": "application/atom+xml", "User-Agent": "production-platform-software-management"},
        timeout=20,
    )
    response.raise_for_status()
    releases: list[dict] = []
    seen: set[str] = set()
    for raw_tag in ATOM_TAG.findall(response.text):
        tag = unquote(raw_tag).strip()
        version = normalize_version(tag)
        if not tag or tag in seen or not FLEX_VERSION.match(version):
            continue
        seen.add(tag)
        releases.append(
            {
                "tag_name": tag if tag.startswith("v") else f"v{version}",
                "prerelease": channel_for(version) == "beta",
                "assets": [],
            }
        )
    if not releases:
        raise RuntimeError("GitHub Atom 订阅未返回可用的 Flex 版本")
    return releases


def github_releases() -> list[dict]:
    cached = _cache_get("github_releases")
    if cached is not None:
        if isinstance(cached, Exception):
            raise cached
        return cached
    api_error: Exception | None = None
    try:
        releases = _github_releases_api()
        return _cache_set("github_releases", releases, CACHE_TTL_S)
    except Exception as exc:
        api_error = exc
    try:
        releases = _github_releases_atom()
        return _cache_set("github_releases", releases, CACHE_TTL_S)
    except Exception:
        failure = api_error or RuntimeError("GitHub 版本扫描失败")
        _cache_set("github_releases", failure, FAILURE_TTL_S)
        raise failure


def _github_assets(release: dict) -> dict[str, str]:
    assets: dict[str, str] = {}
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.startswith("ot3-system") and name.endswith(".zip") and url:
            assets[name] = url
    return assets


def list_remote_images(channel: str = "release") -> dict:
    wanted = "beta" if channel == "beta" else "release"
    builds: dict[str, dict] = {}
    github_error = None
    builds_error = None
    github_versions: set[str] = set()

    try:
        builds = flex_builds()
    except Exception as exc:
        builds_error = str(exc)

    try:
        for release in github_releases():
            version = normalize_version(str(release.get("tag_name") or ""))
            if not FLEX_VERSION.match(version) and not CUSTOMER_TAG.match(str(release.get("tag_name") or "")):
                continue
            if not FLEX_VERSION.match(version):
                continue
            github_versions.add(version)
            assets = _github_assets(release)
            builds.setdefault(version, {})
            if assets and not builds[version].get("system"):
                builds[version]["system"] = next(iter(assets.values()))
            builds[version]["github"] = True
            builds[version]["prerelease"] = bool(release.get("prerelease"))
    except Exception as exc:
        github_error = str(exc)

    images = []
    for version, entry in builds.items():
        if channel_for(version) != wanted:
            continue
        system_url = str(entry.get("system") or "")
        if not system_url:
            continue
        images.append(
            {
                "name": image_name_for(version),
                "version": version,
                "channel": channel_for(version),
                "source": "github",
                "url": system_url,
                "github": bool(entry.get("github") or version in github_versions),
                "label": f"{version} · GitHub" if entry.get("github") or version in github_versions else f"{version} · Opentrons Builds",
            }
        )
    images.sort(key=lambda item: version_key(item["version"]), reverse=True)
    latest = images[0]["version"] if images else None
    # Installable versions come from Opentrons Builds. GitHub is only used to
    # mark customer releases, so a GitHub lookup failure is not an incomplete scan
    # when the build manifest already returned images.
    if images and not builds_error:
        github_error = None
    return {
        "source": "github",
        "channel": wanted,
        "latest": latest,
        "images": images,
        "github_error": github_error,
        "builds_error": builds_error,
    }


def list_local_images() -> dict:
    library = list_images()
    images = []
    for item in library.get("images") or []:
        version = str(item.get("version") or "")
        if not IMAGE_PATTERN.fullmatch(str(item.get("name") or "")):
            continue
        images.append(
            {
                **item,
                "channel": channel_for(version),
                "source": "local",
                "url": None,
                "label": f"{item['name']} · {(int(item.get('size') or 0) / 1024 / 1024):.1f} MiB",
            }
        )
    images.sort(key=lambda item: version_key(item["version"]), reverse=True)
    return {
        "source": "local",
        "directory": library.get("directory"),
        "images": images,
        "latest": images[0]["version"] if images else None,
    }


def list_catalog(source: str = "local", channel: str = "release") -> dict:
    if source == "github":
        return list_remote_images(channel)
    return list_local_images()
