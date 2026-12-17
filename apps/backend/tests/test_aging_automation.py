import hashlib,io,json,shlex
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import pytest
from modules.aging_validation.automation import Automation,REMOTE_RUNNER,output_path

PARAMS=dict(cycles=39000,force=20,slot=5,height=145,fast=True)
DEVICE=dict(ip='192.168.6.66',name='Machine',configured_gripper_sn='GRP123')

class Remote:
    def __init__(self): self.files={};self.launches=0;self.launch_config={};self.reads=[];self.commands=[]
    def get_channel(self): return SimpleNamespace(settimeout=lambda n:None)
    def stat(self,path): return SimpleNamespace(st_size=len(self.files[path]),st_mtime=1)
    def open(self,path,mode):
        if path not in self.files and 'w' not in mode: raise FileNotFoundError(path)
        if 'r' in mode: self.reads.append(path)
        outer=self
        class File(io.BytesIO):
            def write(self,data): return super().write(data.encode() if isinstance(data,str) else data)
            def close(self):
                if 'w' in mode: outer.files[path]=self.getvalue()
                super().close()
            def stat(self): return outer.stat(path)
        return File(self.files.get(path,b''))
    @contextmanager
    def connect(self): yield self,self
    def exec_command(self,command,**kwargs):
        self.commands.append(command)
        if command.startswith('nohup'):
            self.launches += 1
            self.launch_config = json.loads(shlex.split(shlex.split(command)[3])[-1])
        return None,io.BytesIO(),io.BytesIO()

class Jobs:
    def __init__(self):self.count=0;self.params=None
    def start(self,owner,key,params,content):self.count+=1;self.params=params;return {'id':'upload-1'}
    def get(self,*args):return dict(status='success',result={'source_sheet':'1/2-life-GRP123'})

def fixture(tmp_path, *, mode='robot', automatic=True):
    remote=Remote();jobs=Jobs()
    service=Automation(tmp_path/'tasks.sqlite3',client_factory=lambda _:remote,jobs_factory=lambda:jobs,
        driver_factory=lambda:SimpleNamespace(get_sheet_metadata=lambda *a,**k:[{'title':'GRP123'}]),root=tmp_path/'data')
    service.start=lambda:None
    task=service.create('user','key',[DEVICE],'1/2 Lifetime',PARAMS,completed_stage='1/4 Lifetime',mode=mode,automatic=automatic)[0]
    return service,remote,jobs,task

def test_full_cycle_survives_restart_and_uploads_only_current_round(tmp_path):
    service,remote,jobs,t=fixture(tmp_path)
    service.tick();service.tick()
    assert remote.launches==1
    run='/data/logs/aging-validation/'+t['id']
    # No status yet: an uncertain launch must never execute a second time.
    service.tick();assert remote.launches==1
    status=dict(task_id=t['id'],sn='GRP123',phase='1/2 Lifetime',state='finished',exit_code=0)
    path='/data/testing_data/gripper_lifetime_test/run/gripper_lifetime_test_run-test_force_20.csv'
    remote.files[run+'/status.json']=json.dumps(status).encode()
    remote.files[run+'/console.log']=('FILE PATH = '+path.rsplit('/',1)[0]+'\nFILE NAME = '+path.rsplit('/',1)[1]+'\n-> Starting Test Cycle 39000/39000\n').encode()
    remote.files[path]=b'cycle,force\n1,20\n'
    service.tick();assert service.list('user')[0]['state']=='stabilizing'
    service.tick();assert service.list('user')[0]['state']=='uploading'
    service.tick();assert jobs.count==1 and jobs.params['advance_next_stage'] is False
    assert jobs.params['completed_stage'] == '1/4 Lifetime'
    # Restarted worker acquires an expired lease and resumes the existing upload id.
    with service.db() as db: db.execute('UPDATE tasks SET lease=0')
    recovered=Automation(service.path,client_factory=lambda _:remote,jobs_factory=lambda:jobs,root=service.root)
    recovered.tick();assert service.list('user')[0]['state']=='success'
    service.tick();assert jobs.count==1
    assert service.list('other-user')==[]

def test_failed_run_and_wrong_manifest_never_download_or_upload(tmp_path):
    service,remote,jobs,t=fixture(tmp_path);service.tick();service.tick()
    run='/data/logs/aging-validation/'+t['id']
    remote.files[run+'/status.json']=json.dumps(dict(task_id=t['id'],sn='GRP123',phase='1/2 Lifetime',state='failed',exit_code=2)).encode()
    service.tick();assert service.list('user')[0]['state']=='failed' and jobs.count==0

def test_idempotent_creation_and_stage_validation(tmp_path):
    service,remote,jobs,t=fixture(tmp_path)
    assert service.create('user','key',[DEVICE],'1/2 Lifetime',PARAMS,completed_stage='1/4 Lifetime')[0]['id']==t['id']
    with pytest.raises(ValueError,match='device_busy'):service.create('user','different',[DEVICE],'1/2 Lifetime',PARAMS)
    with pytest.raises(ValueError,match='stage_cycles_mismatch'):service.create('user','new',[DEVICE],'1/4 Lifetime',PARAMS)
    with pytest.raises(ValueError):output_path('FILE PATH = /etc\nFILE NAME = gripper_lifetime_test_x.csv\n')
    compile(REMOTE_RUNNER,'remote-runner','exec')


def test_automatic_creation_calculates_cycles_from_the_selected_start(tmp_path):
    service = Automation(tmp_path / 'tasks.sqlite3')
    service.start = lambda: None
    with pytest.raises(ValueError, match='stage_cycles_mismatch'):
        service.create('user', 'too-few', [DEVICE], '1/4 Lifetime', dict(PARAMS, cycles=19500), completed_stage='')
    with pytest.raises(ValueError, match='invalid_completed_stage'):
        service.create('user', 'invalid', [DEVICE], '1/4 Lifetime', PARAMS, completed_stage='1/4 Lifetime')
    task = service.create('user', 'new', [DEVICE], '1/4 Lifetime', PARAMS, completed_stage='')[0]
    assert task['config']['completed_stage'] == ''
    assert task['config']['cycles'] == 39000


def test_automatic_run_passes_fixture_mode_at_launch(tmp_path):
    service, remote, _, task = fixture(tmp_path, mode='rig')
    service.tick()
    service.tick()
    assert remote.launch_config['id'] == task['id']
    assert remote.launch_config['mode'] == 'rig'
    assert remote.launch_config['progress_label'] == '1_2'


def artifact_fixture(remote, task, *, sn='GRP123', cycle_count=39000):
    run = 'run-26-11-25-01-19-51'
    name = f'gripper_lifetime_test_{run}_force_20_SN-{sn}_progress-1_2_life.csv'
    path = f'/data/testing_data/gripper_lifetime_test/{run}/{name}'
    data = (
        'Robot Name,Machine\nTest Mode,rig\nAxis,G,Z_G\n'
        'Time,Cycle,Gripper,State,Jaw State,Jaw Displacement,Encoder Position,Stall,Total Stalls\n'
        + ''.join(f'0,{cycle},{sn},Dropping,OPEN,0,(0.0;0.0;0.0),0,0\n' for cycle in range(1, cycle_count + 1))
    ).encode()
    remote.files[path] = data
    status = dict(task_id=task['id'], sn='GRP123', phase='1/2 Lifetime', state='finished', exit_code=0,
                  artifact=dict(path=path, run_id=run, sn=sn, progress='1_2', cycles=39000,
                                size=len(data), sha256=hashlib.sha256(data).hexdigest()))
    status_path = '/data/logs/aging-validation/' + task['id'] + '/status.json'
    remote.files[status_path] = json.dumps(status).encode()
    return path, status_path


def test_manifest_downloads_once_and_preserves_csv_preamble(tmp_path):
    service, remote, jobs, task = fixture(tmp_path)
    service.tick()
    service.tick()
    path, _ = artifact_fixture(remote, task)
    for _ in range(4):
        service.tick()
    assert service.list('user')[0]['state'] == 'success'
    assert remote.reads.count(path) == 1
    assert jobs.count == 1 and jobs.params['filename'] == path.rsplit('/', 1)[-1]
    assert Path(service.list('user')[0]['local_path']).read_bytes() == remote.files[path]


@pytest.mark.parametrize('problem, error', [
    ('wrong_sn', 'output_sn_mismatch'),
    ('checksum', 'remote_checksum_mismatch'),
    ('partial', 'incomplete_csv_cycles'),
])
def test_invalid_manifest_or_csv_never_queues_upload(tmp_path, problem, error):
    service, remote, jobs, task = fixture(tmp_path)
    service.tick()
    service.tick()
    path, _ = artifact_fixture(remote, task, sn='OTHER' if problem == 'wrong_sn' else 'GRP123',
                               cycle_count=38999 if problem == 'partial' else 39000)
    if problem == 'checksum':
        remote.files[path] = remote.files[path].replace(b'Machine', b'Damaged', 1)
    for _ in range(3):
        service.tick()
    result = service.list('user')[0]
    assert result['state'] == 'paused'
    assert error in result['error']
    assert jobs.count == 0


def test_legacy_filename_log_resolves_the_nested_run_directory():
    parent = '/data/testing_data/gripper_lifetime_test'
    run = 'run-26-11-25-01-19-51'
    name = f'gripper_lifetime_test_{run}_force_20_SN-GRP123_progress-1_2_life.csv'
    assert output_path(f'FILE PATH = {parent}\nFILE NAME = {name}\n') == f'{parent}/{run}/{name}'


def test_launch_without_upload_uses_runner_without_google_or_downloads(tmp_path):
    service, remote, jobs, task = fixture(tmp_path, automatic=False)
    def no_google():
        pytest.fail('No-upload launch must not access Google Sheets')
    service.driver_factory = no_google
    service.tick()
    assert service.list('user')[0]['state'] == 'starting'
    service.tick()
    assert remote.launches == 1
    assert remote.launch_config['automatic'] is False
    run = '/data/logs/aging-validation/' + task['id']
    assert run + '/runner.py' in remote.files
    remote.files[run + '/status.json'] = json.dumps(dict(task_id=task['id'], sn='GRP123',
        phase='1/2 Lifetime', state='finished', exit_code=0, artifact=None)).encode()
    service.tick()
    assert service.list('user')[0]['state'] == 'finished'
    assert jobs.count == 0
    assert not list(service.root.rglob('*.csv'))
    service.tick()
    assert remote.launches == 1
    second = service.create('user', 'second-run', [DEVICE], '1/2 Lifetime', PARAMS, automatic=False)
    assert second[0]['id'] != task['id']


def test_upload_choice_is_frozen_and_duplicate_submit_does_not_restart(tmp_path):
    service, remote, _, task = fixture(tmp_path, automatic=False)
    duplicate = service.create('user', 'key', [DEVICE], '1/2 Lifetime', PARAMS,
                               completed_stage='1/4 Lifetime', automatic=False)[0]
    assert duplicate['id'] == task['id']
    with pytest.raises(ValueError, match='request_changed'):
        service.create('user', 'key', [DEVICE], '1/2 Lifetime', PARAMS,
                       completed_stage='1/4 Lifetime', automatic=True)
    service.tick()
    service.tick()
    service.tick()
    assert remote.launches == 1


def test_no_upload_failed_run_remains_failed(tmp_path):
    service, remote, jobs, task = fixture(tmp_path, automatic=False)
    service.tick()
    service.tick()
    run = '/data/logs/aging-validation/' + task['id']
    remote.files[run + '/status.json'] = json.dumps(dict(task_id=task['id'], sn='GRP123',
        phase='1/2 Lifetime', state='failed', exit_code=2, error='test_exit_2')).encode()
    service.tick()
    assert service.list('user')[0]['state'] == 'failed' and jobs.count == 0


@pytest.mark.parametrize('automatic', [True, False])
def test_api_captures_upload_choice_without_launching(tmp_path, monkeypatch, automatic):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.routers import aging_ot3 as routes
    from modules.auth.dependencies import require_authenticated_user
    service = Automation(tmp_path / 'api.sqlite3')
    service.start = lambda: None
    monkeypatch.setattr(routes, 'automation', lambda: service)
    monkeypatch.setattr(routes, 'live_monitor', lambda: SimpleNamespace(store=SimpleNamespace(public=lambda: {'devices': [DEVICE]})))
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_authenticated_user] = lambda: SimpleNamespace(id='user')
    client = TestClient(app)
    response = client.post('/production/aging-validation/ot3/automation', json={
        'request_key': 'api-key', 'ips': [DEVICE['ip']], 'phase': '1/2 Lifetime',
        'completed_stage': '1/4 Lifetime', 'automatic': automatic, **PARAMS,
    })
    assert response.status_code == 202, response.text
    assert response.json()[0]['config'].get('automatic', True) is automatic
    assert response.json()[0]['state'] == 'queued'


def test_backend_uses_login_shell_and_keeps_launch_log(tmp_path):
    import subprocess
    service, remote, _, task = fixture(tmp_path, automatic=False)
    service.tick()
    service.tick()
    command = next(c for c in remote.commands if c.startswith('nohup'))
    assert command.startswith('nohup bash -lc ')
    assert task['id'] + '/runner.log' in command
    assert 'python3 -c' not in command
    assert subprocess.run(['sh', '-n'], input=command, text=True, capture_output=True).returncode == 0
    assert shlex.split(shlex.split(command)[3])[:3] == ['exec', 'python3', '-u']


@pytest.mark.parametrize('automatic', [True, False])
def test_auxiliary_runner_finishes_with_upload_choice(tmp_path, automatic):
    import builtins
    import os
    logs = tmp_path / 'logs'
    logs.mkdir()
    run_dir = logs / 'task'
    proc_stat = tmp_path / 'proc-stat'
    proc_stat.write_text('321 (python3) ' + ' '.join(['x'] * 19 + ['123']))
    config = dict(id='task', run_dir=str(run_dir), sn='GRP123', phase='1/2 Lifetime',
                  cycles=39000, mode='robot', force=20, slot=5, height=145,
                  progress_label='1_2', fast=True, automatic=automatic)
    calls = []
    class Child:
        def __init__(self, args, **kwargs):
            calls.append(args)
            kwargs['stdout'].write(b'test output\n')
            if '--result-manifest' in args:
                Path(args[args.index('--result-manifest') + 1]).write_text(json.dumps({'path': 'data.csv'}))
        def wait(self):
            return 0
    fake_os = SimpleNamespace(listdir=lambda _: [], getpid=os.getpid, replace=os.replace,
                              fsync=os.fsync, fstat=os.fstat)
    def imports(name, *args, **kwargs):
        if name == 'os':
            return fake_os
        if name == 'sys':
            return SimpleNamespace(argv=['runner.py', json.dumps(config)])
        if name == 'subprocess':
            return SimpleNamespace(Popen=Child, DEVNULL=-3, STDOUT=-2)
        return builtins.__import__(name, *args, **kwargs)
    source = REMOTE_RUNNER.replace('/data/logs', str(logs)).replace('/proc/self/stat', str(proc_stat))
    exec(compile(source, '<test-gripper-runner>', 'exec'), {'__builtins__': {**vars(builtins), '__import__': imports}})
    status = json.loads((run_dir / 'status.json').read_text())
    assert status['state'] == 'finished' and status['exit_code'] == 0
    assert status['artifact'] == ({'path': 'data.csv'} if automatic else None)
    assert ('--result-manifest' in calls[0]) is automatic
    assert '--expected-sn' in calls[0] and '--fast' in calls[0]
    assert 'Lifetime Test Completed!' in (logs / 'gripper-lifetime-console.log').read_text()
    lines = (logs / 'gripper-lifetime-console.log').read_text().splitlines()
    result = json.loads(next(line.split(': ', 1)[1] for line in lines if line.startswith('Gripper Result: ')))
    assert result['finished_at'] == status['ended']
    assert result['task_id'] == 'task' and result['sn'] == 'GRP123'
    assert result['phase'] == '1/2 Lifetime' and result['exit_code'] == 0
