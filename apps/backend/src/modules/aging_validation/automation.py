"""Durable one-run life automation. No next-round launch or report advancement."""
from __future__ import annotations
import csv
import hashlib
import json
import os
import posixpath
import re
import shlex
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.config import DATA_DIR, LIFETIME_TEST_DATA_DIR, GOOGLE_GRIPPER_PMI_SPREADSHEET_ID
from modules.aging_validation.folder_files import parse_filename
from modules.aging_validation.ot3_download import aging_ssh_client
from modules.aging_validation.upload_jobs import lifetime_upload_jobs, lifetime_google_driver
from modules.gripper_pmi_lifetime import TEST_PROGRESS, progress_plan, schedule_after_completed_run
from modules.aging_validation.dashboard_cache import invalidate_dashboard
from modules.aging_workspace.sampling import LOG_SAMPLE_INTERVAL

REMOTE_DATA_ROOT = '/data/testing_data/gripper_lifetime_test'
CONSOLE_LOG = '/data/logs/gripper-lifetime-console.log'
STARTING_CYCLE = re.compile(r'Starting Test Cycle\s+(\d+)/(\d+)')
RUN_CSV_HEADER = (
    'Time', 'Cycle', 'Gripper', 'State', 'Jaw State', 'Jaw Displacement',
    'Encoder Position', 'Stall', 'Total Stalls',
)

# Uploaded as a file and run detached; only this wrapper starts the hardware test.
REMOTE_RUNNER = r'''
import os,sys,json,time,fcntl,subprocess,shutil
from pathlib import Path
c=json.loads(sys.argv[1]); root=Path(c['run_dir']); root.mkdir(parents=True,exist_ok=True)
def save(value):
 value.update(task_id=c['id'],sn=c['sn'],phase=c['phase'])
 tmp=root/'status.tmp'; tmp.write_text(json.dumps(value)); os.replace(tmp,root/'status.json')
try:
 lock=open('/data/logs/gripper-lifetime-start.lock','w'); fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 for pid in os.listdir('/proc'):
  if not pid.isdigit(): continue
  try:
   args=Path('/proc/'+pid+'/cmdline').read_bytes().decode().strip('\0').split('\0')
   if any(args[i]=='-m' and args[i+1]=='hardware_testing.scripts.gripper_lifetime_test' for i in range(len(args)-1)): raise RuntimeError('existing_lifetime_process')
  except (OSError,UnicodeError): pass
 pid=os.getpid(); birth=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]
 save(dict(state='starting',pid=pid,birth=birth,started=time.time()))
 with open(root/'console.log','wb',buffering=0) as log, open('/data/logs/gripper-lifetime-console.log','wb',buffering=0) as current:
  metadata=('Automation Task: '+c['id']+'\nGripper SN: '+c['sn']+'\nLifetime Progress: '+c['phase']+'\n').encode()
  if c.get('completed_stage') is not None:
   metadata+=('Lifetime Starting Stage: '+(c['completed_stage'] or '0')+'\n').encode()
  log.write(metadata); current.write(metadata)
  manifest=root/'result.json'
  args=['python3','-u','-m','hardware_testing.scripts.gripper_lifetime_test',
        '--mode',c.get('mode','robot'),'--cycles',str(c['cycles']),
        '--force',str(int(c['force'])),'--slot',str(c['slot']),'--height',str(int(c['height'])),
        '--progress',c['progress_label'],'--expected-sn',c['sn']]
  if c.get('automatic', True): args.extend(['--result-manifest',str(manifest)])
  if c['fast']: args.append('--fast')
  if c.get('batch_id'): args.extend(['--batch-id',c['batch_id']])
  process=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=current,stderr=subprocess.STDOUT)
  save(dict(state='running',pid=pid,birth=birth,started=time.time()))
  code=process.wait()
  artifact=None
  error=''
  if code:
   with open(current.name,'rb') as stderr:
    stderr.seek(max(0,os.fstat(stderr.fileno()).st_size-8192))
    tail=stderr.read().decode('utf-8',errors='replace')
   error=next((line.removeprefix('ValueError: ') for line in tail.splitlines()
               if line.startswith('ValueError: Gripper SN mismatch:')),f'test_exit_{code}')
  elif c.get('automatic', True):
   try:
    artifact=json.loads(manifest.read_text())
    if not isinstance(artifact,dict):
     raise ValueError()
   except (OSError,ValueError):
    error='missing_or_invalid_result_manifest'
  finished_at=time.time()
  if not error:
   result=dict(schema_version=1,test_type='gripper',task_id=c['id'],sn=c['sn'],phase=c['phase'],state='finished',exit_code=0,finished_at=finished_at)
   current.write(('Gripper Result: '+json.dumps(result)+'\n').encode())
  ending=b'Lifetime Test Completed!\n' if not error else ('Lifetime Test Failed (exit=%s)\n'% (code or 1)).encode()
  current.write(ending); os.fsync(current.fileno())
  with open('/data/logs/gripper-lifetime-console.log','rb') as source:
   log.seek(0); log.truncate(); shutil.copyfileobj(source,log)
  os.fsync(log.fileno())
 if error:
  save(dict(state='failed',exit_code=code or 1,ended=time.time(),error=error))
 else:
  save(dict(state='finished',exit_code=0,ended=finished_at,artifact=artifact))
except BaseException as error:
 save(dict(state='failed',error=type(error).__name__+': '+str(error),ended=time.time()))
'''


def check_output_path(path):
    if not isinstance(path, str):
        raise ValueError('invalid_output_file')
    normalized = posixpath.normpath(path)
    name = posixpath.basename(normalized)
    if not normalized.startswith(REMOTE_DATA_ROOT + '/'):
        raise ValueError('output_outside_test_directory')
    if '\\' in path or not name.startswith('gripper_lifetime_test_') or not name.endswith('.csv'):
        raise ValueError('invalid_output_file')
    return normalized


def output_path(header):
    directory = re.findall(r'^FILE PATH\s*=\s*(.+)$', header, re.M)
    filename = re.findall(r'^FILE NAME\s*=\s*(.+\.csv)\s*$', header, re.M)
    if len(set(directory)) != 1 or len(set(filename)) != 1:
        raise ValueError('output_file_not_unique')
    name = filename[0].strip()
    if '/' in name or '\\' in name or not name.startswith('gripper_lifetime_test_'):
        raise ValueError('invalid_output_file')
    directory = posixpath.normpath(directory[0].strip())
    if directory == REMOTE_DATA_ROOT:
        run_id = re.match(r'^gripper_lifetime_test_(run-\d{2}(?:-\d{2}){5})_', name)
        if run_id:
            directory = posixpath.join(directory, run_id[1])
    return check_output_path(posixpath.join(directory, name))


def check_file_identity(path, config, *, required):
    name = posixpath.basename(path)
    identity = parse_filename(name)
    if identity is None:
        if required or '_SN-' in name or '_progress-' in name:
            raise ValueError('invalid_lifetime_filename')
        return None
    if identity['serial_number'] != config['sn']:
        raise ValueError(f"output_sn_mismatch: expected {config['sn']}, found {identity['serial_number']}")
    if (identity['test_type'], identity['progress']) != ('life', config['phase']):
        raise ValueError('output_stage_mismatch')
    if config.get('batch_id') and identity.get('batch') != config['batch_id']:
        raise ValueError('output_batch_mismatch')
    run_id = 'run-' + identity['run']
    if posixpath.dirname(path) != posixpath.join(REMOTE_DATA_ROOT, run_id):
        raise ValueError('output_run_mismatch')
    return run_id


def completed_artifact(status, config):
    artifact = status['artifact']
    if not isinstance(artifact, dict):
        raise ValueError('invalid_result_manifest')
    path = check_output_path(artifact.get('path'))
    run_id = check_file_identity(path, config, required=True)
    if artifact.get('sn') != config['sn']:
        raise ValueError(f"output_sn_mismatch: expected {config['sn']}, found {artifact.get('sn')}")
    expected_progress = TEST_PROGRESS[config['phase']][2].replace('/', '_')
    if (artifact.get('run_id'), artifact.get('progress'), artifact.get('cycles')) != (run_id, expected_progress, config['cycles']):
        raise ValueError('result_manifest_mismatch')
    checksum, size = artifact.get('sha256'), artifact.get('size')
    if not isinstance(checksum, str) or not re.fullmatch(r'[a-f0-9]{64}', checksum) or type(size) is not int or size <= 0:
        raise ValueError('invalid_result_manifest')
    return path, checksum, size


def validate_run_csv(path, config, *, require_run_schema):
    with path.open(newline='', encoding='utf-8-sig') as stream:
        rows = csv.reader(stream, strict=True)
        header = next(rows, None)
        if header and header[0] == 'Robot Name':
            for _ in range(32):
                header = next(rows, None)
                if not header or tuple(header) == RUN_CSV_HEADER:
                    break
            if not header or tuple(header) != RUN_CSV_HEADER:
                raise ValueError('missing_cycle_header')
        if not header:
            raise ValueError('empty_csv')
        if tuple(header) != RUN_CSV_HEADER:
            if require_run_schema:
                raise ValueError('missing_cycle_header')
            # Some already running tasks can still produce the old flat CSV.
            first = next(rows, None)
            if not first:
                raise ValueError('empty_csv')
            if len(first) != len(header) or any(row and len(row) != len(header) for row in rows):
                raise ValueError('csv_width_mismatch')
            return
        last_cycle = 0
        for row in rows:
            if not row:
                continue
            if len(row) != len(RUN_CSV_HEADER):
                raise ValueError('csv_width_mismatch')
            cycle = int(row[1]) if re.fullmatch(r'[1-9]\d{0,7}', row[1]) else 0
            if not cycle or cycle not in (last_cycle, last_cycle + 1):
                raise ValueError('invalid_csv_cycle_sequence')
            if row[2] != config['sn']:
                raise ValueError(f"output_sn_mismatch: expected {config['sn']}, found {row[2]}")
            last_cycle = cycle
        if last_cycle != config['cycles']:
            raise ValueError(f"incomplete_csv_cycles: {last_cycle}/{config['cycles']}")


def log_progress(sftp, path):
    with sftp.open(path, 'rb') as stream:
        stream.seek(max(0, stream.stat().st_size - 8192))
        tail = stream.read(8192).decode('utf-8', errors='replace')
    cycles = STARTING_CYCLE.findall(tail)
    progress = dict(current_cycle=int(cycles[-1][0]), target_cycles=int(cycles[-1][1])) if cycles else {}
    return tail, progress


class Automation:
    def __init__(self, path, client_factory=aging_ssh_client, jobs_factory=lifetime_upload_jobs, driver_factory=lifetime_google_driver, root=LIFETIME_TEST_DATA_DIR):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.client_factory,self.jobs_factory,self.driver_factory=client_factory,jobs_factory,driver_factory
        self.root=Path(root); self.owner=uuid4().hex; self.stop_event=threading.Event(); self.thread=None; self.lock=threading.Lock()
        with self.db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,owner TEXT,request_key TEXT,ip TEXT,sn TEXT,state TEXT,data TEXT,lease_owner TEXT,lease REAL DEFAULT 0, UNIQUE(owner,request_key,ip))')

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=10); db.row_factory=sqlite3.Row
        try:
            with db: yield db
        finally: db.close()

    def create(self, owner, request_key, devices, phase, parameters, subfolder='', *, completed_stage=None, mode='robot', batch_id='', automatic=True):
        if mode not in ('robot', 'rig'):
            raise ValueError('invalid_run_mode')
        if completed_stage is not None:
            completed_stage = completed_stage.strip()
        if parameters['cycles'] != progress_plan(phase, completed_stage)['current_run_cycles']:
            raise ValueError('stage_cycles_mismatch')
        phase = phase.strip()
        if not all(float(parameters[key]).is_integer() for key in ('force', 'height')):
            raise ValueError('force_and_height_must_be_integers')
        if batch_id and not re.fullmatch(r'[A-Za-z0-9-]{1,32}', batch_id):
            raise ValueError('invalid_batch_id')
        if not request_key or len(request_key)>128 or not 1<=len(devices)<=16: raise ValueError('invalid_request')
        relative=Path(subfolder)
        if relative.is_absolute() or '..' in relative.parts or '\\' in subfolder: raise ValueError('invalid_subfolder')
        selected=[]
        for d in devices:
            sn = d.get('linked_gripper_sn', d.get('configured_gripper_sn') or d.get('gripper_sn')) or ''
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{2,63}',sn): raise ValueError('configure_sn_first')
            selected.append((d,sn))
        ids=[]
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for d,sn in selected:
                config=dict(ip=d['ip'],name=d['name'],sn=sn,phase=phase,subfolder=subfolder,spreadsheet_id=GOOGLE_GRIPPER_PMI_SPREADSHEET_ID,**parameters)
                config['mode'] = mode
                if not automatic:
                    config['automatic'] = False
                if batch_id:
                    config['batch_id'] = batch_id
                if completed_stage is not None:
                    config['completed_stage'] = completed_stage
                old=db.execute('SELECT * FROM tasks WHERE owner=? AND request_key=? AND ip=?',(owner,request_key,d['ip'])).fetchone()
                if old:
                    previous_config = json.loads(old['data'])['config']
                    previous_config.setdefault('mode', 'robot')
                    if previous_config != config:
                        raise ValueError('request_changed')
                    ids.append(old['id']); continue
                if db.execute("SELECT 1 FROM tasks WHERE (ip=? OR sn=?) AND state NOT IN ('success','finished','failed','cancelled')",(d['ip'],sn)).fetchone(): raise ValueError('device_busy')
                identifier=uuid4().hex
                data=dict(id=identifier,config=config,created_at=time.time(),updated_at=time.time(),error='',attempts=0,next_attempt=0)
                db.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?,?, ?,0)',(identifier,owner,request_key,d['ip'],sn,'queued',json.dumps(data),''))
                ids.append(identifier)
        self.start()
        return [t for t in self.list(owner) if t['id'] in ids]

    def list(self, owner):
        with self.db() as db:
            return [{**json.loads(r['data']),'state':r['state']} for r in db.execute('SELECT * FROM tasks WHERE owner=? ORDER BY rowid DESC LIMIT 100',(owner,))]

    def schedule_next(self, identifier, owner, start_at):
        with self.lock:
            with self.db() as db:
                row = db.execute("SELECT data FROM tasks WHERE id=? AND owner=? AND state='success'", (identifier, owner)).fetchone()
            if not row:
                raise ValueError('只有已上传的本轮自动任务可以安排下一轮。')
            task = json.loads(row['data'])
            config = task['config']
            if config.get('spreadsheet_id') != GOOGLE_GRIPPER_PMI_SPREADSHEET_ID:
                raise ValueError('目标表格已变化，请核对原任务。')
            schedule = schedule_after_completed_run(self.driver_factory(), config['sn'], config['phase'], start_at)
            task['next_schedule'] = schedule
            with self.db() as db:
                db.execute('UPDATE tasks SET data=? WHERE id=? AND owner=?', (json.dumps(task), identifier, owner))
            invalidate_dashboard(config['spreadsheet_id'])
            return schedule

    def update(self, task, state, **changes):
        task.update(changes,updated_at=time.time())
        with self.db() as db:
            count=db.execute('UPDATE tasks SET state=?,data=?,lease=? WHERE id=? AND lease_owner=?',(state,json.dumps(task),time.time()+120,task['id'],self.owner)).rowcount
            if not count: raise RuntimeError('lease_lost')
        task['state']=state

    def retry(self, identifier, owner):
        with self.db() as db:
            row=db.execute('SELECT * FROM tasks WHERE id=? AND owner=?',(identifier,owner)).fetchone()
            if not row: raise KeyError(identifier)
            if row['state']!='paused': raise ValueError('not_paused')
            t=json.loads(row['data']); t.update(attempts=0,next_attempt=0,error='')
            db.execute("UPDATE tasks SET state=?,data=? WHERE id=?",(t.get('resume_state','running'),json.dumps(t),identifier))
        self.start()

    def cancel(self, identifier, owner):
        with self.db() as db:
            if not db.execute("UPDATE tasks SET state='cancelled' WHERE id=? AND owner=? AND state='paused'",(identifier,owner)).rowcount:
                raise ValueError('only_paused_tasks_can_end')

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive(): return
            self.stop_event.clear(); self.thread=threading.Thread(target=self.loop,daemon=True,name='aging-automation'); self.thread.start()

    def stop(self): self.stop_event.set()

    def loop(self):
        while not self.stop_event.is_set():
            try: self.tick()
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Automation scheduler failed')
            self.stop_event.wait(30)

    def tick(self):
        with self.db() as db:
            rows=db.execute("SELECT * FROM tasks WHERE state NOT IN ('success','finished','failed','paused','cancelled')").fetchall()
        for row in rows:
            if self.stop_event.is_set(): break
            t=json.loads(row['data']); t['state']=row['state']
            if t.get('next_attempt',0)>time.time(): continue
            with self.db() as db:
                if not db.execute('UPDATE tasks SET lease_owner=?,lease=? WHERE id=? AND (lease<? OR lease_owner=?)',(self.owner,time.time()+120,t['id'],time.time(),self.owner)).rowcount: continue
            try:
                self.step(t,row['owner'])
            except ValueError as exc:
                self.update(t,'paused',error=str(exc),resume_state=t['state'])
            except Exception as exc:
                attempts=t.get('attempts',0)+1
                self.update(t,'paused' if attempts>=4 else t['state'],error=type(exc).__name__,attempts=attempts,
                            resume_state=t['state'],next_attempt=time.time()+[60,300,900,900][min(attempts-1,3)])

    def step(self,t,owner):
        c=t['config']; stage=t['state'];
        if c.get('automatic', True) and c.get('spreadsheet_id')!=GOOGLE_GRIPPER_PMI_SPREADSHEET_ID: raise ValueError('target_spreadsheet_changed')
        remote=f"/data/logs/aging-validation/{t['id']}"
        if stage=='queued':
            if c.get('automatic', True):
                metadata=self.driver_factory().get_sheet_metadata(GOOGLE_GRIPPER_PMI_SPREADSHEET_ID,retry_safe=True)
                if not any(s.get('title')==c['sn'] for s in metadata): raise ValueError('device_sheet_not_found')
            self.update(t,'starting',run_dir=remote)
            return
        if stage in ('starting','running'):
            ssh=self.client_factory(c['ip']); ssh.TIMEOUT=5
            with ssh.connect() as (client,sftp):
                sftp.get_channel().settimeout(10)
                try:
                    with sftp.open(remote+'/status.json','rb') as f: status=json.loads(f.read(16384))
                except FileNotFoundError:
                    status=None
                if not status:
                    if stage!='starting' or t.get('launch_attempted'):
                        if time.time()-t.get('launch_at',0)>90: raise ValueError('launch_unconfirmed_do_not_restart')
                        return
                    client.exec_command('mkdir -p '+shlex.quote(remote),timeout=5)[1].read()
                    with sftp.open(remote+'/runner.py','w') as f: f.write(REMOTE_RUNNER)
                    self.update(t,'starting',launch_attempted=True,launch_at=time.time())
                    config={**c,'id':t['id'],'run_dir':remote,
                            'progress_label':TEST_PROGRESS[c['phase']][2].replace('/', '_')}
                    child='exec python3 -u '+shlex.quote(remote+'/runner.py')+' '+shlex.quote(json.dumps(config))
                    command='nohup bash -lc '+shlex.quote(child)+' < /dev/null > '+shlex.quote(remote+'/runner.log')+' 2>&1 &'
                    client.exec_command(command,timeout=5)[1].read()
                    return
                if (status.get('task_id'),status.get('sn'),status.get('phase'))!=(t['id'],c['sn'],c['phase']): raise ValueError('remote_identity_mismatch')
                if status['state']=='failed':
                    self.update(t,'failed',error=status.get('error','test_exit_'+str(status.get('exit_code')))); return
                if status['state'] in ('starting','running'):
                    progress = {}
                    if status['state'] == 'running':
                        _, progress = log_progress(sftp, CONSOLE_LOG)
                    try:
                        with sftp.open('/proc/'+str(int(status['pid']))+'/stat','r') as f: birth=f.read().decode().rsplit(')',1)[1].split()[19]
                        if birth!=status['birth']: raise ValueError('process_changed')
                    except FileNotFoundError: raise ValueError('process_exited_without_result')
                    self.update(t,status['state'],error='',
                                next_attempt=time.time()+LOG_SAMPLE_INTERVAL if status['state']=='running' else 0,
                                **progress); return
                if status['state']!='finished' or status.get('exit_code')!=0: raise ValueError('unconfirmed_result')
                if not c.get('automatic', True):
                    self.update(t,'finished',error='',current_cycle=c['cycles'],target_cycles=c['cycles'])
                    return
                sha256 = None
                if 'artifact' in status:
                    path, sha256, size = completed_artifact(status, c)
                    stat = sftp.stat(path)
                    if stat.st_size != size:
                        raise ValueError('output_size_mismatch')
                    # The final count is confirmed only after CSV validation.
                    progress = {'target_cycles': c['cycles']}
                else:
                    tail, progress = log_progress(sftp, remote+'/console.log')
                    if 'Test Cancelled!' in tail or (progress.get('current_cycle'), progress.get('target_cycles')) != (c['cycles'], c['cycles']):
                        raise ValueError('unconfirmed_result')
                    with sftp.open(remote+'/console.log','rb') as f: header=f.read(262144).decode('utf-8',errors='replace')
                    path=output_path(header); stat=sftp.stat(path)
                    check_file_identity(path, c, required=False)
                self.update(t,'stabilizing',remote_path=path,size=stat.st_size,mtime=stat.st_mtime,remote_sha256=sha256,**progress)
            return
        if stage in ('stabilizing','downloading'):
            ssh=self.client_factory(c['ip']); ssh.TIMEOUT=5
            with ssh.connect() as (_,sftp):
                sftp.get_channel().settimeout(10)
                remote_file=t['remote_path']; stat=sftp.stat(remote_file)
                check_file_identity(remote_file, c, required=bool(t.get('remote_sha256')))
                if stat.st_size!=t['size'] or stat.st_mtime!=t['mtime']: raise ValueError('output_changed')
                if not 0<stat.st_size<=32*1024*1024: raise ValueError('file_empty_or_over_32mb')
                root=self.root.resolve(); dest=root/c['subfolder']/c['sn']/c['phase'].replace(' ','_').replace('/','_')/t['id']
                if not dest.resolve().is_relative_to(root): raise ValueError('invalid_local_directory')
                dest.mkdir(parents=True,exist_ok=True)
                name=Path(remote_file).name; target=dest/name; part=dest/(name+'.part'); digest=hashlib.sha256()
                self.update(t,'downloading',local_path=str(target))
                with sftp.open(remote_file,'rb') as source,part.open('wb') as output:
                    while True:
                        block=source.read(1024*1024)
                        if not block: break
                        output.write(block); digest.update(block)
                        self.update(t,'downloading',downloaded=output.tell())
                after=sftp.stat(remote_file)
                if part.stat().st_size!=stat.st_size or (after.st_size,after.st_mtime)!=(stat.st_size,stat.st_mtime): raise ValueError('output_changed_during_download')
                remote_checksum = t.get('remote_sha256')
                if not remote_checksum:
                    verification=hashlib.sha256()
                    with sftp.open(remote_file,'rb') as source:
                        for block in iter(lambda: source.read(1024*1024), b''):
                            verification.update(block)
                    remote_checksum = verification.hexdigest()
                if remote_checksum!=digest.hexdigest(): raise ValueError('remote_checksum_mismatch')
                validate_run_csv(part, c, require_run_schema=bool(t.get('remote_sha256')))
                os.replace(part,target)
                self.update(t,'uploading',sha256=digest.hexdigest(),local_path=str(target),error='',current_cycle=c['cycles'])
            return
        if stage=='uploading':
            jobs=self.jobs_factory()
            if not t.get('upload_id'):
                path=Path(t['local_path']); content=path.read_bytes()
                if hashlib.sha256(content).hexdigest()!=t['sha256']: raise ValueError('local_file_changed')
                params=dict(serial_number=c['sn'],test_type='life',progress=c['phase'],mode='Fast' if c['fast'] else 'Normal',filename=path.name,next_start_at='',advance_next_stage=False)
                if 'completed_stage' in c:
                    params['completed_stage'] = c['completed_stage']
                job=jobs.start(owner,'auto-'+t['id'],params,content)
                self.update(t,'uploading',upload_id=job['id']); return
            job=jobs.get(t['upload_id'],owner)
            if job['status']=='success': self.update(t,'success',result=job['result'],error=''); return
            if job['status']=='error':
                if t.get('upload_retries',0)>=3: raise ValueError('upload_failed: '+job['error'])
                jobs.retry(t['upload_id'],owner)
                self.update(t,'uploading',upload_retries=t.get('upload_retries',0)+1,next_attempt=time.time()+60)
            else: self.update(t,'uploading',written=job['rows_written'],total=job['total_rows'])


@lru_cache(maxsize=1)
def automation(): return Automation(Path(DATA_DIR)/'aging_automation.sqlite3')
