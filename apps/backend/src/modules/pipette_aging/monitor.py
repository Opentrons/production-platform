from __future__ import annotations

import json
import os
import re
import shlex
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.config import DATA_DIR
from modules.aging_validation.live_progress import LiveStore
from modules.aging_validation.ot3_download import aging_ssh_client
from modules.aging_workspace.completion import record_completion, completion_details
from modules.aging_workspace.progress import progress_timeout
from modules.aging_workspace.sampling import SAMPLE_TTL
from modules.ot3_pmi.monitor import PmiMonitor
from modules.pipette_aging.peek import PEEK_PROBE, reduce_peek_sample

DEVICES = {
    '192.168.6.71': 'P1KMV3520261208A09',
    '192.168.6.70': 'P1KMV3520261208A07',
    '192.168.6.74': 'P1KMV3520261208A08',
    '192.168.6.25': 'P1KMV3520261208A11',
    '192.168.6.73': 'P1KMV3520261208A10',
    '192.168.6.207': 'P1KMV3520250724A07',
    '192.168.6.15': 'P1KMV3520250724A04',
    '192.168.6.87': 'P1KMV3520250509A04',
    '192.168.6.196': 'P1KMV3520250729A06',
    '192.168.6.82': 'P1KHV3620241217A05',
    '192.168.6.249': 'P1KHV3620261209A02',
    '192.168.6.132': 'P1KHV3620231011A04',
    '192.168.6.99': 'P1KHV3620261209A01',
}
DEVICE_NAMES = {
    '192.168.6.71': 'LT009',
    '192.168.6.70': 'LTP005',
    '192.168.6.74': 'LT003',
    '192.168.6.25': 'LTP004',
    '192.168.6.73': 'LTP003',
    '192.168.6.207': 'LT005',
    '192.168.6.15': 'LTP002',
    '192.168.6.87': 'LTP001',
    '192.168.6.196': 'LT001',
    '192.168.6.82': '96l0',
    '192.168.6.249': '96l2',
    '192.168.6.132': '96l1',
    '192.168.6.99': '96l4',
}
# Probe process metadata, bounded log tails and summary files only. Never import
# hardware modules, stop services or invoke the lifetime test.
PROBE = r'''
import os,json,glob,re
from pathlib import Path
modules={'hardware_testing.scripts.eight_channel_rail_lifetime_test':'eight_channel_rail', 'hardware_testing.scripts.ninety_six_rail_lifetime_test':'ninety_six_rail', 'hardware_testing.production_qc.peek_burn_in_qc_ot3':'peek_burn_in'}
paths=sorted(glob.glob('/data/logs/eight_channel_rail_lifetime_test*.log')+glob.glob('/data/logs/ninety_six_rail_lifetime_test*.log')+glob.glob('/data/logs/peek_burn_in_qc_ot3*.log'),key=os.path.getmtime,reverse=True)[:64]
processes=[]
for pid in os.listdir('/proc'):
 if not pid.isdigit(): continue
 try:
  args=Path('/proc/'+pid+'/cmdline').read_bytes().decode().strip('\0').split('\0')
  mode=next((modules[args[i+1]] for i in range(len(args)-1) if args[i]=='-m' and args[i+1] in modules),None)
  if mode is None: continue
  def flag(k):
   for i,a in enumerate(args):
    if a==k and i+1<len(args): return args[i+1]
    if a.startswith(k+'='): return a.split('=',1)[1]
  output=os.path.realpath('/proc/'+pid+'/fd/1')
  birth=Path('/proc/'+pid+'/stat').read_text().rsplit(')',1)[1].split()[19]
  boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
  processes.append(dict(id=boot+':'+pid+':'+birth,path=output,cycles=flag('--cycles'),progress=flag('--progress'),mode=mode))
 except (OSError,ValueError,IndexError,UnicodeError): pass
paths=list(dict.fromkeys([p['path'] for p in processes if os.path.isfile(p['path'])]+paths))
active=[p for p in processes if p['path'] in paths]
path=active[0]['path'] if len(active)==1 else max(paths,key=os.path.getmtime) if paths else None
mode=next((p['mode'] for p in processes if p['path']==path), 'ninety_six_rail' if path and 'ninety_six_rail_lifetime_test' in path else 'eight_channel_rail')
result=dict(processes=processes,path=path,mode=mode)
if path:
 info=os.stat(path)
 with open(path,'rb') as f:
  head=f.read(16384).decode(errors='replace')
  f.seek(max(0,info.st_size-65536)); tail=f.read(65536).decode(errors='replace')
 result.update(file_id=str(info.st_dev)+':'+str(info.st_ino),mtime=info.st_mtime,head=head,tail=tail)
 matches=re.findall(r'^Results: (.+)$',head+'\n'+tail,re.M)
 if matches:
  directory=Path(matches[-1].strip()).resolve()
  root=Path('/data/testing_data/ninety_six_rail_lifetime_test' if mode=='ninety_six_rail' else '/data/testing_data/eight_channel_rail_lifetime_test').resolve()
  if directory.is_relative_to(root):
   summary=directory/'summary.json'
   try:
    if summary.stat().st_size<=1048576:
     data=json.loads(summary.read_text())
     result['summary']={k:data.get(k) for k in ['status','progress','completed_cycles','pipette_sn','error']}
     result['summary']['cycles']=data.get('parameters',{}).get('cycles')
     result['summary_mtime']=summary.stat().st_mtime
   except (OSError,ValueError): pass
print(json.dumps(result))
'''
PROBE = PROBE.replace('print(json.dumps(result))', PEEK_PROBE + '\nprint(json.dumps(result))')


def reduce_sample(previous, probe, now):
    if probe.get('mode') == 'peek_burn_in':
        return reduce_peek_sample(previous, probe, now)
    processes = probe.get('processes', [])
    if len(processes) > 1:
        return {**previous, 'sampled_at': now, 'conflict': 'multiple_processes'}
    if not probe.get('path'):
        return {**previous, 'sampled_at': now, 'error': 'log_missing'}
    process = processes[0] if processes else None
    if process and process.get('path') != probe['path']:
        return {**previous, 'sampled_at': now, 'conflict': 'log_not_current'}
    process_id = process['id'] if process else previous.get('process_id')
    changed = (previous.get('file_id') != probe['file_id'] or previous.get('log_path') != probe['path']
               or process and previous.get('process_id') != process_id)
    summary = probe.get('summary') or {}
    lines = re.findall(r'^Cycle (\d+)/(\d+) completed\s*$', probe.get('tail', ''), re.M)
    current = int(lines[-1][0]) if lines else summary.get('completed_cycles')
    target = int(lines[-1][1]) if lines else summary.get('cycles')
    if not target:
        header = re.search(r'Progress: ([\d_]+); cycles: (\d+)', probe.get('head', ''))
        target = int(header[2]) if header else int(process['cycles']) if process and process.get('cycles') else None
    if current is not None and (type(current) is not int or not target or not 0 <= current <= target):
        current = None
    if not changed and current is not None and previous.get('current_cycle') is not None and current < previous['current_cycle']:
        changed = True
    state = {} if changed else dict(previous)
    phase = summary.get('progress') or (process or {}).get('progress')
    if not phase:
        match = re.search(r'_((?:\d+_)?\d+)\.log$', probe['path'])
        phase = match[1] if match else None
    was_completed = state.get('completed', False)
    if current is not None and current != state.get('current_cycle'):
        state['updated_at'] = probe['mtime'] if changed else now
        state['history'] = (state.get('history', []) + [dict(at=state['updated_at'], cycle=current)])[-180:]
    failed = summary.get('status') in ('failed', 'interrupted') or 'Traceback (most recent call last):' in probe.get('tail', '')
    completed = summary.get('status') == 'completed' and current is not None and current == target
    state.update(session_id=state.get('session_id') or uuid4().hex, file_id=probe['file_id'],
                 process_id=process_id, log_path=probe['path'], sampled_at=now, process_running=bool(process),
                 phase=phase.replace('_','/')+' Lifetime' if phase else None,
                 mode=probe.get('mode') or (process or {}).get('mode') or 'eight_channel_rail', progress_detail=None,
                 current_cycle=current, target_cycles=target, observed_sn=summary.get('pipette_sn'),
                 completed=completed, fatal=failed, error=None, conflict=None,
                 failure=summary.get('error') if failed else None)
    if process and process.get('cycles') and target and int(process['cycles']) != target:
        state['conflict'] = 'process_target_mismatch'
    record_completion(state, now, log_modified_at=probe.get('summary_mtime') or probe['mtime'],
                      newly_completed=completed and not was_completed, initial=changed)
    return state


class PipetteReader:
    def __init__(self, ip): self.ip = ip
    def close(self): pass
    def sample(self, state, now):
        ssh = aging_ssh_client(self.ip); ssh.TIMEOUT = 12
        with ssh.connect() as (client, _):
            _, out, _ = client.exec_command('python3 -c '+shlex.quote(PROBE), timeout=12)
            data = out.read(160000)
            if out.channel.recv_exit_status() != 0: raise RuntimeError('pipette_probe_failed')
            return reduce_sample(state, json.loads(data), now)


class PipetteStore(LiveStore):
    def public(self):
        now = self.clock(); devices = []
        for row in self.rows():
            s = json.loads(row['snapshot']); sn = row['manual_sn']
            conflict = s.get('conflict') or ('pipette_sn_mismatch' if s.get('observed_sn') and s['observed_sn'] != sn else None)
            status = 'waiting'
            if not row['enabled']: status = 'disabled'
            elif conflict: status = 'conflict'
            elif now-(s.get('sampled_at') or 0)>SAMPLE_TTL or s.get('error') and s['error'] != 'log_missing': status = 'offline'
            elif s.get('error') == 'log_missing': status = 'idle'
            elif s.get('fatal'): status = 'error'
            elif s.get('completed'): status = 'finished'
            elif s.get('process_running') and s.get('updated_at') and now-s['updated_at']<=progress_timeout(s.get('history',[])): status = 'running'
            elif not s.get('process_running') and s.get('current_cycle') is not None: status = 'stopped'
            end = None
            h = s.get('estimate_history' if s.get('mode') == 'peek_burn_in' else 'history', [])
            if status in ('running','offline') and not conflict and not s.get('fatal') and not s.get('completed') and len(h)>=2:
                elapsed = h[-1]['at']-h[0]['at']; cycles = h[-1]['cycle']-h[0]['cycle']
                if elapsed>=30 and cycles>0 and s.get('target_cycles') and s.get('current_cycle') is not None:
                    end = h[-1]['at']+(s['target_cycles']-s['current_cycle'])*elapsed/cycles
            finished, source = completion_details(s,now)
            test = dict(test_key='pipette:'+row['ip'], session_id=s.get('session_id'), phase=s.get('phase'),
                mode=s.get('mode') or 'eight_channel_rail', progress_detail=s.get('progress_detail'), status=status, sampled_at=s.get('sampled_at'), updated_at=s.get('updated_at'),
                current_cycle=s.get('current_cycle'), target_cycles=s.get('target_cycles'), estimated_end=end,
                estimate_source='observed' if end else None, finished_at=finished if not conflict else None,
                completion_time_source=source, progress_timeout=progress_timeout(h), log_path=s.get('log_path'),
                error=conflict or s.get('failure') or s.get('error'))
            devices.append(dict(ip=row['ip'], name=row['name'] or row['ip'], sn=sn, enabled=bool(row['enabled']), channels=[test]))
        return dict(server_time=now, devices=devices)


@lru_cache(maxsize=1)
def pipette_monitor():
    store = PipetteStore(Path(os.getenv('PRODUCTION_PLATFORM_PIPETTE_AGING_DB_PATH',str(Path(DATA_DIR)/'pipette_aging.sqlite3'))))
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS pipette_settings (key TEXT PRIMARY KEY)')
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM pipette_settings WHERE key='seeded'").fetchone():
            for ip,sn in DEVICES.items():
                db.execute('INSERT OR IGNORE INTO aging_live_devices(ip,name,enabled,manual_sn) VALUES (?,?,1,?)',(ip,DEVICE_NAMES[ip],sn))
            db.execute("INSERT INTO pipette_settings VALUES ('seeded')")
        if not db.execute("SELECT 1 FROM pipette_settings WHERE key='ot3_names_v1'").fetchone():
            for ip, name in DEVICE_NAMES.items():
                db.execute('UPDATE aging_live_devices SET name=? WHERE ip=?', (name, ip))
            db.execute("INSERT INTO pipette_settings VALUES ('ot3_names_v1')")
        if not db.execute("SELECT 1 FROM pipette_settings WHERE key='peek_devices_v1'").fetchone():
            for ip in ('192.168.6.207', '192.168.6.15', '192.168.6.87', '192.168.6.196'):
                db.execute('INSERT OR IGNORE INTO aging_live_devices(ip,name,enabled,manual_sn) VALUES (?,?,1,?)',
                           (ip, DEVICE_NAMES[ip], DEVICES[ip]))
            db.execute("INSERT INTO pipette_settings VALUES ('peek_devices_v1')")
        if not db.execute("SELECT 1 FROM pipette_settings WHERE key='ninety_six_devices_v1'").fetchone():
            for ip in ('192.168.6.82', '192.168.6.249', '192.168.6.132', '192.168.6.99'):
                db.execute('INSERT OR IGNORE INTO aging_live_devices(ip,name,enabled,manual_sn) VALUES (?,?,1,?)',
                           (ip, DEVICE_NAMES[ip], DEVICES[ip]))
            db.execute("INSERT INTO pipette_settings VALUES ('ninety_six_devices_v1')")
    monitor = PmiMonitor(store, reader_factory=PipetteReader)
    monitor.workspace_kind = 'pipette'
    return monitor
