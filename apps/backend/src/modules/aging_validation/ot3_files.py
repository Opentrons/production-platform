from __future__ import annotations

import stat
from pathlib import PurePosixPath

from modules.aging_validation.folder_files import parse_filename
from modules.aging_validation.live_progress import live_monitor
from modules.aging_validation.ot3_download import aging_ssh_client


OT3_DATA_ROOT = PurePosixPath('/data/testing_data')
MAX_OT3_FILE_SIZE = 32 * 1024 * 1024


def upload_devices():
    return [
        {'ip': device['ip'], 'name': device['name'], 'linked_gripper_sn': device['linked_gripper_sn']}
        for device in live_monitor().store.public()['devices']
    ]


def relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value or '.')
    if path.is_absolute() or '..' in path.parts or '\\' in value or '\x00' in value:
        raise ValueError('请选择 OT3 测试数据目录下的相对路径。')
    return path


def check_identity(name, serial_number, progress, test_type):
    identity = parse_filename(name)
    if identity is None or (identity['serial_number'], identity['progress'], identity['test_type']) != (
        serial_number.strip(), progress.strip(), test_type,
    ):
        raise ValueError('OT3 文件名与设备 SN、进度或测试类型不匹配，请重新扫描。')


class LifetimeOt3Files:
    def __init__(self, ip: str):
        if not any(device['ip'] == ip for device in live_monitor().store.rows()):
            raise ValueError('请在设备详情中配置要读取的 OT3。')
        self.client = aging_ssh_client(ip)
        self.client.TIMEOUT = 10

    def _validated_path(self, sftp, relative, *, directory):
        path = OT3_DATA_ROOT
        attrs = sftp.lstat(str(path))
        parts = relative.parts
        for part in parts:
            if not stat.S_ISDIR(attrs.st_mode):
                raise ValueError('OT3 路径必须位于测试数据目录，且不能经过符号链接。')
            path /= part
            attrs = sftp.lstat(str(path))
        expected_mode = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected_mode(attrs.st_mode):
            raise ValueError('OT3 路径不是可读取的普通文件或目录。')
        return str(path), attrs

    @staticmethod
    def _entries(sftp, path):
        return (entry for entry in sftp.listdir_attr(path)
                if entry.filename and not entry.filename.startswith('.')
                and '/' not in entry.filename and '\\' not in entry.filename)

    def folders(self, value=''):
        relative = relative_path(value)
        with self.client.connect() as (_, sftp):
            sftp.get_channel().settimeout(15)
            path, _ = self._validated_path(sftp, relative, directory=True)
            folders = [{'name': entry.filename, 'path': str(relative / entry.filename)}
                       for entry in self._entries(sftp, path) if stat.S_ISDIR(entry.st_mode)]
        if len(folders) > 2000:
            raise ValueError('目录过多，请选择更具体的 OT3 子目录。')
        return {'path': str(relative), 'folders': sorted(folders, key=lambda item: item['name'])}

    def scan(self, value='', *, all_csv=False):
        relative = relative_path(value)
        files = []
        pending = [relative]
        visited = 0
        with self.client.connect() as (_, sftp):
            sftp.get_channel().settimeout(15)
            while pending:
                directory = pending.pop()
                path, _ = self._validated_path(sftp, directory, directory=True)
                for entry in self._entries(sftp, path):
                    visited += 1
                    if visited > 50_000:
                        raise ValueError('目录内容过多，请选择更具体的 OT3 子目录。')
                    child = directory / entry.filename
                    if stat.S_ISDIR(entry.st_mode):
                        pending.append(child)
                    elif stat.S_ISREG(entry.st_mode) and (entry.filename.lower().endswith('.csv') if all_csv else parse_filename(entry.filename)):
                        files.append({'name': entry.filename, 'relative_path': str(child),
                                      'size': entry.st_size, 'modified_at': entry.st_mtime})
                        if len(files) > 10000:
                            raise ValueError('符合规则的 CSV 超过 10000 个，请选择更具体的 OT3 子目录。')
        return {'path': str(relative), 'files': sorted(files, key=lambda item: item['relative_path'])}

    def read(self, relative, size, modified_at, *, serial_number, progress, test_type, stable=True, match_identity=True):
        path = relative_path(relative)
        if match_identity:
            check_identity(path.name, serial_number, progress, test_type)
        if not 0 < size <= MAX_OT3_FILE_SIZE:
            raise ValueError('OT3 文件为空或超过 32 MB。')
        with self.client.connect() as (_, sftp):
            sftp.get_channel().settimeout(30)
            remote_path, recorded = self._validated_path(sftp, path, directory=False)
            if recorded.st_size > MAX_OT3_FILE_SIZE:
                raise ValueError('OT3 文件超过 32 MB。')
            if stable and (recorded.st_size, recorded.st_mtime) != (size, modified_at):
                raise ValueError('OT3 文件在扫描后发生变化，请重新扫描。')
            with sftp.open(remote_path, 'rb') as source:
                before = source.stat()
                if stable and (before.st_size, before.st_mtime) != (size, modified_at):
                    raise ValueError('OT3 文件在扫描后发生变化，请重新扫描。')
                content = source.read(size + 1 if stable else MAX_OT3_FILE_SIZE + 1)
                after = source.stat()
            if len(content) > MAX_OT3_FILE_SIZE:
                raise ValueError('OT3 文件超过 32 MB。')
            if stable and (len(content) != size or (after.st_size, after.st_mtime) != (size, modified_at)):
                raise ValueError('OT3 文件仍在写入，请重新扫描。')
        return content

    def read_tail(self, relative, size, modified_at):
        with self.client.connect() as (_, sftp):
            sftp.get_channel().settimeout(15)
            path, attrs = self._validated_path(sftp, relative_path(relative), directory=False)
            if (attrs.st_size, attrs.st_mtime) != (size, modified_at):
                raise ValueError('OT3 文件在扫描后发生变化，请重新扫描。')
            with sftp.open(path, 'rb') as source:
                offset = max(0, size - 65536)
                source.seek(offset)
                tail = source.read(65536)
                after = source.stat()
                if (after.st_size, after.st_mtime) != (size, modified_at):
                    raise ValueError('OT3 文件仍在写入，请重新扫描。')
        return (tail.partition(b'\n')[2] if offset else tail).decode('utf-8', errors='replace')
