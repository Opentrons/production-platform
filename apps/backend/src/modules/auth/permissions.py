"""Role-based access modules and default permission matrix."""

from __future__ import annotations

from typing import Iterable

# Feature modules that administrators can grant per role.
ACCESS_MODULES: tuple[str, ...] = (
    "product_line_tests",
    "dashboard",
    "versions",
    "engineering_changes",
    "online_tools",
    "downloads",
    "agent",
    "defect_analysis",
    "system_settings",
    "account_management",
    "access_permissions",
)

CONFIGURABLE_ROLES: tuple[str, ...] = ("admin", "engineer", "operator", "guest")

# Admin always retains account + permission management regardless of saved matrix.
ADMIN_LOCKED_MODULES: frozenset[str] = frozenset({"account_management", "access_permissions"})

DEFAULT_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "admin": list(ACCESS_MODULES),
    "engineer": [
        module
        for module in ACCESS_MODULES
        if module not in {"account_management", "access_permissions"}
    ],
    "operator": ["product_line_tests"],
    "guest": [],
}


def normalize_modules(modules: Iterable[str]) -> list[str]:
    allowed = set(ACCESS_MODULES)
    ordered: list[str] = []
    seen: set[str] = set()
    for module in modules:
        name = str(module).strip()
        if name not in allowed or name in seen:
            continue
        seen.add(name)
        ordered.append(name)
    return ordered


def default_permissions() -> dict[str, list[str]]:
    return {role: list(modules) for role, modules in DEFAULT_ROLE_PERMISSIONS.items()}


def merge_permissions(stored: dict[str, list[str]] | None) -> dict[str, list[str]]:
    result = default_permissions()
    if not stored:
        return result
    for role in CONFIGURABLE_ROLES:
        if role not in stored:
            continue
        modules = normalize_modules(stored[role])
        if role == "admin":
            for locked in ADMIN_LOCKED_MODULES:
                if locked not in modules:
                    modules.append(locked)
            modules = normalize_modules(modules)
        result[role] = modules
    return result


def role_has_module(permissions: dict[str, list[str]], role: str, module: str) -> bool:
    if role == "admin" and module in ADMIN_LOCKED_MODULES:
        return True
    return module in permissions.get(role, [])
