from __future__ import annotations

import os
import posixpath
from dataclasses import asdict
from pathlib import Path
from typing import Mapping

import core.config as setting
from modules.robots.files.ssh_client import OpentronsSshClient


def resolve_aging_robot_key_path(
    *, is_dev_env: bool, api_root: Path, server_default: Path,
    home: Path | None = None, environ: Mapping[str, str] | None = None,
) -> str:
    """Select a key for aging downloads only; leave legacy SSH configuration alone."""
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    scoped_name = 'PRODUCTION_PLATFORM_AGING_LOCAL_ROBOT_KEY_PATH' if is_dev_env else 'PRODUCTION_PLATFORM_AGING_SERVER_ROBOT_KEY_PATH'
    configured = env.get(scoped_name, '').strip()
    if configured:
        path = home / configured[2:] if configured.startswith('~/') else Path(configured)
        return str(path)
    if not is_dev_env:
        return str(server_default)
    candidates = (home / '.ssh' / 'robot_key', home / 'robot_key', api_root / 'auth-files' / 'robot_key')
    return str(next((path for path in candidates if path.is_file()), candidates[0]))


def aging_ssh_client(ip: str) -> OpentronsSshClient:
    key = resolve_aging_robot_key_path(is_dev_env=setting.IS_DEV_ENV, api_root=setting.API_ROOT,
                                     server_default=Path(setting.ROBOT_KEY_PATH))
    return OpentronsSshClient(ip, key_path=key)


def list_files(ip: str, path: str) -> dict:
    return {'path': path, 'entries': [asdict(entry) for entry in aging_ssh_client(ip).list_dir(path)]}


def download_to_server(ip: str, path: str, local_subfolder: str = '') -> dict:
    remote_path = posixpath.normpath(str(path).strip())
    if not remote_path.startswith('/') or remote_path == '/':
        raise ValueError('OT3 文件路径必须是绝对路径')
    relative = str(local_subfolder or '').strip().replace('\\', '/')
    if relative and (relative.startswith('/') or any(part in {'', '.', '..'} for part in relative.split('/'))):
        raise ValueError('本地子文件夹必须是 LifetimeTestData 下的相对路径')
    root = Path(setting.LIFETIME_TEST_DATA_DIR).resolve()
    directory = (root / relative).resolve()
    if not directory.is_relative_to(root):
        raise ValueError('本地子文件夹不能离开 LifetimeTestData')
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / Path(remote_path).name
    copied = aging_ssh_client(ip).download_path_to_local(remote_path, str(destination))
    return {'remote_path': remote_path, 'local_path': str(destination), 'root_path': str(root), **copied}
