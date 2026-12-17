from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import logging
import math
import os
import re
import shlex
import time
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.config import DATA_DIR
from modules.aging_validation.live_progress import LiveMonitor, LiveStore
from modules.aging_validation.ot3_download import aging_ssh_client
from modules.ot3_pmi.reports import MODES, STAGES
from modules.ot3_pmi.estimate import estimate_end
from modules.aging_workspace.completion import completion_details, record_completion, valid_time
from modules.aging_workspace.sampling import LOG_SAMPLE_INTERVAL, SAMPLE_TTL

LOGS = dict(
    zip(
        MODES, ("/data/logs/gantry_z_low_throughput.log", "/data/logs/gantry_z_high_throughput.log")
    )
)
CYCLE = re.compile(r"^\s*=+\s*Cycle\s+(\d+)\s*/\s*(\d+)\s*=+\s*$", re.I)
COMPLETE = re.compile(
    r"^\s*(?:Test|Lifetime Test)\s+(?:Completed|Complete|Finished)\s*[!.]?\s*$", re.I
)
POLL_SECONDS = LOG_SAMPLE_INTERVAL
MAX_READ = 256 * 1024
logger = logging.getLogger(__name__)

# Read process identity and file identity without importing or initializing hardware code.
PROBE = r"""
import os,json,shlex,stat
paths={'low_throughput':'/data/logs/gantry_z_low_throughput.log','high_throughput_1000':'/data/logs/gantry_z_high_throughput.log'}
modules={'hardware_testing.scripts.gantry_z_low_throughput':'low_throughput','hardware_testing.scripts.gantry_z_high_throughput':'high_throughput_1000'}
result={'name':os.uname().nodename,'channels':{}}
try:
 for line in open('/etc/machine-info'):
  if line.startswith('PRETTY_HOSTNAME='): result['name']=shlex.split(line.split('=',1)[1])[0]
except (OSError,ValueError,IndexError): pass
boot=open('/proc/sys/kernel/random/boot_id').read().strip()
boot_at=next(float(line.split()[1]) for line in open('/proc/stat') if line.startswith('btime '))
clock_ticks=os.sysconf('SC_CLK_TCK')
for mode,path in paths.items():
 try:
  info=os.stat(path)
  result['channels'][mode]={'file_id':str(info.st_dev)+':'+str(info.st_ino),'mtime':info.st_mtime,'processes':[]}
 except OSError:
  result['channels'][mode]={'file_id':None,'processes':[]}
for pid in os.listdir('/proc'):
 if not pid.isdigit(): continue
 try:
  args=open('/proc/'+pid+'/cmdline','rb').read().decode().strip('\0').split('\0')
  mode=next((modules[args[i+1]] for i in range(len(args)-1) if args[i]=='-m' and args[i+1] in modules),None)
  if not mode: continue
  def flag(name):
   for i,arg in enumerate(args):
    if arg==name and i+1<len(args): return args[i+1]
    if arg.startswith(name+'='): return arg.split('=',1)[1]
  info=os.stat('/proc/'+pid+'/fd/1')
  start=open('/proc/'+pid+'/stat').read().rsplit(')',1)[1].split()[19]
  result['channels'][mode]['processes'].append({'id':boot+':'+pid+':'+start,'target':flag('--cycles'),'phase':flag('--progress'),'started_at':boot_at+int(start)/clock_ticks,'stdout_id':str(info.st_dev)+':'+str(info.st_ino)})
 except (OSError,ValueError,IndexError,UnicodeError): pass
print(json.dumps(result))
"""


def parse_log(state, content):
    raw = base64.b64decode(state.get("partial", "")) + content
    lines = raw.split(b"\n")
    state["partial"] = base64.b64encode(lines.pop()[-16384:]).decode()
    for line in lines:
        line = line.decode("utf-8", errors="replace").strip()[-2000:]
        if not line:
            continue
        state["recent_logs"] = (state.get("recent_logs", []) + [line])[-40:]
        if line.startswith(("Gantry Run: ", "Gantry Result: ")):
            try:
                record = json.loads(line.split(": ", 1)[1])
                if (
                    record.get("schema_version") == 1
                    and record.get("test_type") == "ot3_pmi"
                    and record.get("mode") in MODES
                ):
                    state.update(
                        session_id=record["run_id"],
                        run_id=record["run_id"],
                        phase=record["phase"],
                        log_mode=record["mode"],
                        started_at=record.get("started_at"),
                        current_cycle=record["completed_cycles"],
                        completed_cycles=record["completed_cycles"],
                        target_cycles=record["target_cycles"],
                        completed=record.get("state") == "success" and record.get("exit_code") == 0,
                        fatal=record.get("state") in ("failed", "cancelled"),
                        finished_at=valid_time(record.get("finished_at")) if record.get("state") == "success" and record.get("exit_code") == 0 else None,
                        completion_time_source="result" if record.get("state") == "success" and record.get("exit_code") == 0 else None,
                    )
            except (ValueError, KeyError, TypeError):
                pass
        if line.startswith("Cycle Completed: "):
            match_done = re.fullmatch(r"Cycle Completed: (\d+)/(\d+)", line)
            if match_done:
                state["completed_cycles"] = int(match_done[1])
        match = CYCLE.fullmatch(line)
        if match:
            current, target = map(int, match.groups())
            if 0 < current <= target <= 100_000_000:
                if state.get("current_cycle") and (
                    current < state["current_cycle"] or target != state.get("target_cycles")
                ):
                    state.update(session_id=uuid4().hex, history=[], fatal=False, completed=False, started_at=None,
                                 finished_at=None, completion_time_source=None)
                state.update(current_cycle=current, target_cycles=target)
        if line.startswith("test_config:"):
            state["log_mode"] = line.split(":", 1)[1].strip()
        if line.startswith("Traceback (most recent call last):"):
            state["fatal"] = True
        if COMPLETE.fullmatch(line):
            state["completed"] = True
    return state


def progress_timeout(state):
    from modules.aging_workspace.progress import progress_timeout as timeout

    return timeout(state.get("history", []))


class PmiStore(LiveStore):
    def __init__(self, path, clock=time.time):
        super().__init__(path, clock)
        with self.connect() as db:
            columns = {r["name"] for r in db.execute("PRAGMA table_info(aging_live_devices)")}
            for name in ("report_sheet", "spreadsheet_id", "stage_bindings"):
                if name not in columns:
                    db.execute(
                        f"ALTER TABLE aging_live_devices ADD COLUMN {name} TEXT NOT NULL DEFAULT ''"
                    )

    def configure_machine(self, ip, name, enabled, report_sheet, spreadsheet_id):
        address = ipaddress.IPv4Address(ip.strip())
        if address.is_loopback or address.is_multicast or address.is_unspecified:
            raise ValueError("invalid_ip")
        ip = str(address)
        # Use the existing validation and leases in this module's independent database.
        super().configure(ip, name, enabled)
        with self.connect() as db:
            db.execute(
                "UPDATE aging_live_devices SET report_sheet=?,spreadsheet_id=? WHERE ip=?",
                (report_sheet.strip(), spreadsheet_id, ip),
            )

    def public(self):
        now = self.clock()
        devices = []
        rows = self.rows()
        links = {}
        for row in rows:
            if row["enabled"] and row["report_sheet"]:
                links.setdefault((row["spreadsheet_id"], row["report_sheet"]), []).append(row["ip"])
        for row in rows:
            snapshot = json.loads(row["snapshot"])
            bindings = json.loads(row.get("stage_bindings") or "{}")
            channels = []
            for mode in MODES:
                state = snapshot.get("channels", {}).get(mode, {})
                binding = bindings.get(mode, {})
                phase = state.get("phase")
                if not phase and binding.get("session_id") == state.get("session_id"):
                    phase = binding.get("phase")
                status = "waiting"
                if not row["enabled"]:
                    status = "disabled"
                elif snapshot.get("error") or now - snapshot.get("sampled_at", 0) > SAMPLE_TTL:
                    status = "offline"
                elif state.get("error"):
                    status = "missing" if state["error"] == "log_missing" else "error"
                elif state.get("conflict"):
                    status = "conflict"
                elif state.get("fatal"):
                    status = "error"
                elif state.get("completed"):
                    status = "finished"
                elif not state.get("process_running") and state.get("current_cycle"):
                    status = "stopped"
                elif (
                    state.get("process_running")
                    and not state.get("catching_up")
                    and now - state.get("updated_at", 0) <= progress_timeout(state)
                ):
                    status = "running"
                current, target = state.get("current_cycle"), state.get("target_cycles")
                history = state.get("history", [])
                remaining = None
                estimated_end = None
                estimate_source = None
                started_at = state.get("started_at")
                finished_at, completion_source = completion_details(state, now)
                valid_start = (
                    type(started_at) in (int, float)
                    and math.isfinite(started_at)
                    and 0 < started_at <= now + 300
                )
                offline_estimate = (status == "offline"
                    and not any(state.get(key) for key in ("completed", "fatal", "conflict", "error", "catching_up")))
                if status == "running" or offline_estimate:
                    estimated_end, estimate_source = estimate_end(state, mode, now)
                    if estimated_end is not None:
                        remaining = max(0, estimated_end - now)
                channels.append(
                    dict(
                        mode=mode,
                        log_path=LOGS[mode],
                        status=status,
                        phase=phase,
                        session_id=state.get("session_id"),
                        current_cycle=current,
                        completed_cycles=state.get("completed_cycles"),
                        run_id=state.get("run_id"),
                        target_cycles=target,
                        percent=round(current / target * 100, 2) if current and target else None,
                        started_at=started_at if valid_start else None,
                        finished_at=finished_at,
                        completion_time_source=completion_source,
                        updated_at=state.get("updated_at"),
                        sampled_at=snapshot.get("sampled_at"),
                        log_modified_at=state.get("mtime"),
                        progress_timeout=progress_timeout(state),
                        remaining_seconds=remaining,
                        estimated_end=estimated_end,
                        estimate_source=estimate_source,
                        history=history,
                        recent_logs=state.get("recent_logs", []),
                        error=state.get("error") or state.get("conflict") or snapshot.get("error"),
                    )
                )
            duplicate = len(links.get((row["spreadsheet_id"], row["report_sheet"]), [])) > 1
            devices.append(
                dict(
                    ip=row["ip"],
                    name=row["name"] or snapshot.get("name") or row["ip"],
                    enabled=bool(row["enabled"]),
                    report_sheet=row["report_sheet"],
                    spreadsheet_id=row["spreadsheet_id"],
                    association_conflict=duplicate,
                    channels=channels,
                )
            )
        return dict(devices=devices, server_time=now, poll_seconds=POLL_SECONDS)

    def bind_stage(self, ip, mode, session_id, phase):
        if mode not in MODES or phase not in STAGES:
            raise ValueError("invalid_stage_or_mode")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM aging_live_devices WHERE ip=?", (ip,)).fetchone()
            if row is None:
                raise ValueError("machine_not_found")
            snapshot = json.loads(row["snapshot"])
            channel = snapshot.get("channels", {}).get(mode, {})
            if not session_id or channel.get("session_id") != session_id:
                raise ValueError("session_changed")
            if self.clock() - snapshot.get("sampled_at", 0) > SAMPLE_TTL or snapshot.get("error"):
                raise ValueError("snapshot_expired")
            if channel.get("phase") and channel["phase"] != phase:
                raise ValueError("process_stage_mismatch")
            bindings = json.loads(row["stage_bindings"] or "{}")
            bindings[mode] = dict(session_id=session_id, phase=phase)
            db.execute(
                "UPDATE aging_live_devices SET stage_bindings=? WHERE ip=?",
                (json.dumps(bindings), ip),
            )


class PmiReader:
    def __init__(self, ip):
        self.ip = ip

    def close(self):
        pass

    def sample(self, snapshot, now):
        ssh = aging_ssh_client(self.ip)
        ssh.TIMEOUT = 6
        with ssh.connect() as (client, sftp):
            sftp.get_channel().settimeout(6)
            _, stdout, _ = client.exec_command("python3 -c " + shlex.quote(PROBE), timeout=6)
            probe = json.loads(stdout.read(64 * 1024))
            if stdout.channel.recv_exit_status() != 0:
                raise RuntimeError("process_probe_failed")
            channels = snapshot.setdefault("channels", {})
            for mode in MODES:
                previous = channels.get(mode, {})
                try:
                    channels[mode] = self.read_channel(
                        sftp, mode, previous, probe["channels"][mode], now
                    )
                except (OSError, ValueError) as exc:
                    channels[mode] = {**previous, "error": type(exc).__name__}
        snapshot.update(name=probe["name"], sampled_at=now, error=None)
        return snapshot

    def read_channel(self, sftp, mode, state, probe, now):
        processes = probe["processes"]
        if len(processes) > 1:
            return {**state, "conflict": "multiple_processes"}
        process = processes[0] if processes else None
        if not probe["file_id"]:
            return {**state, "error": "log_missing"}
        with sftp.open(LOGS[mode], "rb") as file:
            size = file.stat().st_size
            head = file.read(min(size, 4096))
            head_hash = hashlib.sha256(head).hexdigest() if size >= 4096 else None
            offset = state.get("offset", 0)
            boundary = base64.b64decode(state.get("boundary", ""))
            file.seek(max(0, offset - len(boundary)))
            boundary_matches = file.read(len(boundary)) == boundary
            reset = (
                not state
                or state.get("file_id") != probe["file_id"]
                or size < offset
                or not boundary_matches
                or (state.get("head_hash") and head_hash != state["head_hash"])
                or (process and process["id"] != state.get("process_id"))
            )
            if reset:
                state = dict(
                    file_id=probe["file_id"],
                    session_id=uuid4().hex,
                    history=[],
                    recent_logs=[],
                    partial="",
                    fatal=False,
                    completed=False,
                )
                offset = max(0, size - MAX_READ)
                if offset:
                    parse_log(state, head[: head.rfind(b"\n") + 1])
                    state["partial"] = ""
            previous_cycle = state.get("current_cycle")
            file.seek(offset)
            data = file.read(MAX_READ)
            if reset and offset:
                data = data.split(b"\n", 1)[-1]
            was_completed = state.get("completed", False)
            parse_log(state, data)
            end = file.tell()
            file.seek(max(0, end - 64))
            state.update(
                offset=end,
                boundary=base64.b64encode(file.read(min(end, 64))).decode(),
                head_hash=head_hash,
            )
        state.update(
            process_running=bool(process), error=None, conflict=None, mtime=probe.get("mtime")
        )
        state["catching_up"] = end < size
        if process:
            state["process_id"] = process["id"]
            started_at = process.get("started_at")
            if type(started_at) in (int, float) and math.isfinite(started_at) and 0 < started_at <= now + 300:
                state["started_at"] = started_at
            label = process.get("phase") or ""
            phase = "1 Lifetime" if label in ("1", "1_1") else label.replace("_", "/") + " Lifetime"
            state["phase"] = phase if phase in STAGES else None
            if (
                process.get("target")
                and state.get("target_cycles")
                and int(process["target"]) != state["target_cycles"]
            ):
                state["conflict"] = "process_target_mismatch"
            if process["stdout_id"] != probe["file_id"]:
                state["conflict"] = "log_not_current"
        if state.get("log_mode") and state["log_mode"] != mode:
            state["conflict"] = "log_mode_mismatch"
        current = state.get("current_cycle")
        if reset and current:
            state["updated_at"] = probe.get("mtime") or now
        elif current and current != previous_cycle and not state["catching_up"]:
            state["updated_at"] = now
        if (
            process
            and current
            and not state["catching_up"]
            and (reset or current != previous_cycle)
        ):
            state["history"] = (state.get("history", []) + [dict(at=now, cycle=current)])[-180:]
        record_completion(state, now, log_modified_at=probe.get("mtime") if end == size else None,
                          newly_completed=not was_completed and state.get("completed", False), initial=reset)
        return state


class PmiMonitor(LiveMonitor):
    def _collect(self, ip):
        reader = self.reader_factory(ip)
        try:
            row = next((r for r in self.store.rows() if r["ip"] == ip), None)
            if row is None:
                return
            state = json.loads(row["snapshot"])
            while not self.stop_event.is_set() and self.store.claim(ip, self.owner):
                try:
                    state = reader.sample(state, self.store.clock())
                except Exception as exc:
                    logger.warning("OT3 PMI sample failed for %s: %s", ip, type(exc).__name__)
                    state["error"] = type(exc).__name__
                if not self.store.save(ip, self.owner, state):
                    break
                from modules.aging_workspace.store import workspace_store

                try:
                    workspace_store().observe(
                        getattr(self, "workspace_kind", "ot3_pmi"), [d for d in self.store.public()["devices"] if d["ip"] == ip]
                    )
                except Exception:
                    logger.exception("Could not record OT3 PMI operation history")
                self.stop_event.wait(POLL_SECONDS)
        finally:
            reader.close()
            self.store.release(ip, self.owner)


@lru_cache(maxsize=1)
def pmi_monitor():
    path = Path(
        os.getenv(
            "PRODUCTION_PLATFORM_OT3_PMI_MONITOR_DB_PATH",
            str(Path(DATA_DIR) / "ot3_pmi_monitor.sqlite3"),
        )
    )
    store = PmiStore(path)
    # Seed once, so removing or pausing the supplied machine persists across restarts.
    with store.connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS pmi_settings (key TEXT PRIMARY KEY)")
        db.execute("BEGIN IMMEDIATE")
        first = not db.execute("SELECT 1 FROM pmi_settings WHERE key='seeded'").fetchone()
        if first:
            db.execute(
                "INSERT OR IGNORE INTO aging_live_devices(ip,name,enabled,report_sheet,spreadsheet_id) VALUES (?,?,?,?,?)",
                ("192.168.6.244", "RL1", 1, "RL1", "1m4gayVGNkgkgxr_zf_SZHt575BXAuNctoatiJiBzvRE"),
            )
            db.execute("INSERT INTO pmi_settings(key) VALUES ('seeded')")
    return PmiMonitor(store, reader_factory=PmiReader)
