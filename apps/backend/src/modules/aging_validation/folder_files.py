from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from core.config import LIFETIME_TEST_DATA_DIR


PATTERN = re.compile(
    r'^gripper_(?P<prefix>lifetime_test|robot_sensor_check|robot_force_check)_run-'
    r'(?P<run>\d{2}(?:-\d{2}){5})_(?:(?:force|pwm)_[^_]+_)?SN-'
    r'(?P<sn>[A-Za-z0-9][A-Za-z0-9._-]{2,63}?)(?:_(?:force|pwm)_[^_]+)?_progress-'
    r'(?P<progress>1_8|1_4|1_2|1|2|3)(?:_batch-(?P<batch>[A-Za-z0-9-]{1,32}))?_(?P<type>life|cap|force)\.csv$'
)
TYPES = {'lifetime_test': 'life', 'robot_sensor_check': 'cap', 'robot_force_check': 'force'}


def parse_filename(name: str) -> dict | None:
    match = PATTERN.fullmatch(name)
    if not match or TYPES[match['prefix']] != match['type']:
        return None
    try:
        datetime.strptime('20' + match['run'], '%Y-%m-%d-%H-%M-%S')
    except ValueError:
        return None
    result = {'serial_number': match['sn'], 'progress': match['progress'].replace('_', '/') + ' Lifetime',
              'test_type': match['type'], 'run': match['run']}
    if match['batch']:
        result['batch'] = match['batch']
    return result


class LifetimeFolderFiles:
    def __init__(self, root: Path | str = LIFETIME_TEST_DATA_DIR):
        self.root = Path(root).resolve()

    def resolve(self, relative: str) -> Path:
        path = Path(relative or '.')
        if path.is_absolute() or '..' in path.parts or '\\' in relative:
            raise ValueError('请选择 LifetimeTestData 内的相对路径。')
        candidate = self.root / path
        # Never traverse symlinks, including an otherwise in-root link.
        cursor = self.root
        for part in path.parts:
            cursor /= part
            if cursor.is_symlink():
                raise ValueError('不支持符号链接目录或文件。')
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError('路径超出 LifetimeTestData。')
        return resolved

    def folders(self, relative: str = '') -> dict:
        folder = self.resolve(relative)
        if not folder.is_dir():
            raise FileNotFoundError('服务器文件夹不存在。')
        items = []
        for entry in folder.iterdir():
            if entry.is_dir() and not entry.is_symlink() and not entry.name.startswith('.'):
                items.append({'name': entry.name, 'path': entry.relative_to(self.root).as_posix()})
                if len(items) > 2000:
                    raise ValueError('目录过多，请输入更具体的子目录。')
        return {'path': folder.relative_to(self.root).as_posix(), 'folders': sorted(items, key=lambda x: x['name'])}

    def scan(self, relative: str = '') -> dict:
        folder = self.resolve(relative)
        if not folder.is_dir():
            raise FileNotFoundError('服务器文件夹不存在。')
        files, visited = [], 0
        for directory, children, names in os.walk(folder, followlinks=False):
            children[:] = sorted(name for name in children if not name.startswith('.') and not (Path(directory) / name).is_symlink())
            visited += len(names) + len(children)
            if visited > 50_000:
                raise ValueError('目录内容过多，请选择更具体的子目录。')
            for name in sorted(names):
                path = Path(directory) / name
                if not name.lower().endswith('.csv') or path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                files.append({'name': name, 'relative_path': path.relative_to(self.root).as_posix(),
                              'size': stat.st_size, 'modified_ns': str(stat.st_mtime_ns)})
                if len(files) > 10_000:
                    raise ValueError('CSV 文件超过 10000 个，请选择更具体的子目录。')
        return {'path': folder.relative_to(self.root).as_posix(), 'files': files}

    def read(self, relative: str, size: int, modified_ns: str, *, serial_number: str, progress: str, test_type: str, stable: bool = True, match_identity: bool = True) -> tuple[str, bytes]:
        path = self.resolve(relative)
        parsed = parse_filename(path.name)
        if match_identity and (parsed is None or (parsed['serial_number'], parsed['progress'], parsed['test_type']) != (serial_number.strip(), progress.strip(), test_type)):
            raise ValueError('文件名与设备 SN、进度或测试类型不匹配，请重新扫描。')
        if size > 32 * 1024 * 1024:
            raise ValueError('文件超过 32 MB。')
        # O_NOFOLLOW prevents a final-component symlink swap after discovery.
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(descriptor, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if before.st_size > 32 * 1024 * 1024:
                raise ValueError('文件超过 32 MB。')
            if stable and (before.st_size != size or str(before.st_mtime_ns) != modified_ns):
                raise ValueError('文件在扫描后发生变化，请重新扫描。')
            content = stream.read(32 * 1024 * 1024 + 1)
            after = os.fstat(stream.fileno())
        if len(content) > 32 * 1024 * 1024:
            raise ValueError('文件超过 32 MB。')
        if stable and (len(content) != size or before.st_mtime_ns != after.st_mtime_ns):
            raise ValueError('文件仍在写入，请稍后重新扫描。')
        return path.name, content
