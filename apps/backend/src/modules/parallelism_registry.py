import hashlib
import hmac
import re
import sqlite3
import sys
from contextlib import contextmanager

from core import config


def config_code(key: str) -> str:
    return "PI-" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()


@contextmanager
def database():
    path = config.DATA_DIR / "parallelism-controllers.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS controllers (
                    code TEXT PRIMARY KEY, device_key TEXT NOT NULL,
                    alias TEXT COLLATE NOCASE UNIQUE
                )
            """)
            if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS controller_aliases (
                        device_id TEXT COLLATE NOCASE UNIQUE,
                        code TEXT UNIQUE,
                        alias TEXT COLLATE NOCASE UNIQUE,
                        CHECK (device_id IS NOT NULL OR code IS NOT NULL)
                    )
                """)
                connection.execute("""
                    INSERT OR IGNORE INTO controller_aliases(code, alias)
                    SELECT code, alias FROM controllers WHERE alias IS NOT NULL
                """)
                connection.execute("PRAGMA user_version = 1")
            yield connection
    finally:
        connection.close()


def register(key: str) -> str:
    if not re.fullmatch(r"[!-~]{16,256}", key) or key == "replace-with-a-private-device-key":
        raise ValueError("Invalid controller key")
    code = config_code(key)
    with database() as connection:
        connection.execute("INSERT OR IGNORE INTO controllers(code, device_key) VALUES (?, ?)", (code, key))
        stored, = connection.execute("SELECT device_key FROM controllers WHERE code=?", (code,)).fetchone()
        if not hmac.compare_digest(stored, key):
            raise ValueError("Controller code conflict")
    return code


def registered():
    with database() as connection:
        return dict(connection.execute("SELECT code, device_key FROM controllers"))


def alias_for(device_id: str, verified_code: str | None):
    device_id = device_id.strip().casefold()
    with database() as connection:
        if verified_code:
            pending = connection.execute(
                "SELECT 1 FROM controller_aliases WHERE code=? AND device_id IS NULL", (verified_code,)
            ).fetchone()
            if pending:
                connection.execute(
                    "UPDATE OR IGNORE controller_aliases SET device_id=? WHERE code=? AND device_id IS NULL",
                    (device_id, verified_code),
                )
        row = connection.execute("SELECT alias FROM controller_aliases WHERE device_id=?", (device_id,)).fetchone()
        return row[0] if row else None


def rename_device(device_id: str, alias: str, verified_code: str | None):
    device_id = device_id.strip().casefold()
    with database() as connection:
        connection.execute("""
            INSERT INTO controller_aliases(device_id, alias) VALUES (?, ?)
            ON CONFLICT(device_id) DO UPDATE SET alias=excluded.alias
        """, (device_id, alias or None))
        if verified_code:
            connection.execute("UPDATE OR IGNORE controller_aliases SET code=? WHERE device_id=?",
                               (verified_code, device_id))


def rename(code: str, alias: str) -> bool:
    with database() as connection:
        if not connection.execute("SELECT 1 FROM controllers WHERE code=?", (code,)).fetchone():
            return False
        connection.execute("""
            INSERT INTO controller_aliases(code, alias) VALUES (?, ?)
            ON CONFLICT(code) DO UPDATE SET alias=excluded.alias
        """, (code, alias or None))
        return True


if __name__ == "__main__":
    print(register(sys.stdin.readline().rstrip("\n")))
