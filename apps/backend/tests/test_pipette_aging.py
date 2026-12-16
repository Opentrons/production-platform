import json
from copy import deepcopy

import pytest

from modules.aging_workspace.overview import overview
from modules.aging_workspace.sampling import SAMPLE_TTL
from modules.pipette_aging.monitor import DEVICES, PROBE, PipetteReader, PipetteStore, pipette_monitor, reduce_sample


def probe(cycle=100, *, process='pid1', **changes):
    result = dict(path='/data/logs/eight_channel_rail_lifetime_test_right_1_4.log',
        file_id='dev:inode', mtime=1000,
        processes=[dict(id=process, cycles='65000', progress='1_4',
            path='/data/logs/eight_channel_rail_lifetime_test_right_1_4.log')] if process else [],
        head='Progress: 1_4; cycles: 65000; volume: 1000.0 uL/channel\n',
        tail=f'Cycle {cycle}/65000 completed\n',
        summary=dict(status='running', progress='1_4', completed_cycles=cycle,
            cycles=65000, pipette_sn=DEVICES['192.168.6.71'], error=''))
    result.update(changes)
    return result


def saved(tmp_path, state, now=1000):
    store = PipetteStore(tmp_path/'pipette.sqlite3', clock=lambda:now)
    store.configure('192.168.6.71','8-channel 1000')
    with store.connect() as db:
        db.execute('UPDATE aging_live_devices SET manual_sn=?', (DEVICES['192.168.6.71'],))
    assert store.claim('192.168.6.71','test')
    assert store.save('192.168.6.71','test',state)
    return store


def channel(store):
    return store.public()['devices'][0]['channels'][0]


def test_probe_is_standalone_read_only_python():
    compile(PROBE,'pipette-probe','exec')
    assert 'hardware_testing.scripts.eight_channel_rail_lifetime_test' in PROBE
    assert 'subprocess' not in PROBE and 'import hardware_testing' not in PROBE


def test_completed_cycle_semantics_target_phase_and_anchored_speed(tmp_path):
    first=reduce_sample({},probe(),1000)
    assert first['phase']=='1/4 Lifetime'
    assert first['target_cycles']==65000
    second=reduce_sample(first,probe(110),1060)
    original=deepcopy(second)
    store=saved(tmp_path,second,1060)
    test=channel(store)
    assert test['status']=='running' and test['estimate_source']=='observed'
    assert test['estimated_end']==1060+(65000-110)*6
    assert second==original
    store.clock=lambda:1060 + SAMPLE_TTL + 1
    assert channel(store)['status']=='offline'
    assert channel(store)['estimated_end']==test['estimated_end']
    projected=overview(clock=lambda:1060 + SAMPLE_TTL + 1,providers={'pipette':store.public})['devices'][0]
    assert projected['device_type']=='pipette' and projected['sn']==DEVICES['192.168.6.71']
    assert projected['tests'][0]['estimated_end']==test['estimated_end']
    assert projected['tests'][0]['log_path'].endswith('right_1_4.log')


def test_waits_for_speed_samples_and_explicit_success(tmp_path):
    state=reduce_sample({},probe(65000),1000)
    assert not state['completed']
    assert channel(saved(tmp_path,state))['estimated_end'] is None
    p=probe(65000,process=None)
    p['summary']['status']='completed'
    p['summary_mtime']=995
    state=reduce_sample(state,p,1010)
    test=channel(saved(tmp_path,state,1010))
    assert test['status']=='finished' and test['finished_at']==995
    assert test['completion_time_source']=='log'
    assert reduce_sample(state,p,1100)['finished_at']==995


def test_failure_and_sn_mismatch_suppress_estimates_and_false_completion(tmp_path):
    state=reduce_sample({},probe(),1000)
    p=probe(110)
    p['summary'].update(status='failed',error='FailedTipStateCheck: tip ABSENT')
    failure=reduce_sample(state,p,1060)
    test=channel(saved(tmp_path,failure,1060))
    assert test['status']=='error' and 'tip ABSENT' in test['error']
    assert test['estimated_end'] is None and test['finished_at'] is None
    p=probe(110)
    p['summary']['pipette_sn']='different-device'
    test=channel(saved(tmp_path,reduce_sample(state,p,1060),1060))
    assert test['status']=='conflict' and test['error']=='pipette_sn_mismatch'
    assert test['estimated_end'] is None


@pytest.mark.parametrize('change',[{'processes':[]}, {'processes':[dict(id='new',cycles='65000',progress='1_4',path='wrong.log')]},
    {'processes':[{},{}]}])
def test_missing_or_ambiguous_process_never_claims_running(tmp_path,change):
    p=probe();p.update(change)
    test=channel(saved(tmp_path,reduce_sample({},p,1000)))
    assert test['status'] in ('stopped','conflict')
    assert test['estimated_end'] is None


def test_replacement_truncation_and_new_process_reset_history():
    state=reduce_sample({},probe(100),1000)
    state=reduce_sample(state,probe(110),1060)
    for p in [probe(1),probe(120,process='pid2'),probe(120,file_id='newinode')]:
        new=reduce_sample(state,p,1120)
        assert new['session_id']!=state['session_id']
        assert len(new['history'])==1
        assert not new['completed'] and new.get('finished_at') is None


def test_seed_once_and_no_resurrection(tmp_path,monkeypatch):
    monkeypatch.setenv('PRODUCTION_PLATFORM_PIPETTE_AGING_DB_PATH',str(tmp_path/'seed.sqlite3'))
    pipette_monitor.cache_clear()
    try:
        monitor=pipette_monitor()
        assert {r['ip']:r['manual_sn'] for r in monitor.store.rows()}==DEVICES
        assert monitor.workspace_kind=='pipette'
        monitor.store.remove('192.168.6.71')
        pipette_monitor.cache_clear()
        assert len(pipette_monitor().store.rows())==len(DEVICES)-1
    finally:
        pipette_monitor.cache_clear()


def test_reader_only_probes_and_resolves_actual_process_output(monkeypatch):
    from modules.pipette_aging import monitor
    from contextlib import contextmanager
    calls=[]
    class Output:
        channel=None
        def read(self,n): return json.dumps(probe()).encode()
        def recv_exit_status(self): return 0
    class SSH:
        @contextmanager
        def connect(self): yield self, None
        def exec_command(self,cmd,timeout):
            calls.append(cmd)
            out=Output();out.channel=out
            return None,out,None
    monkeypatch.setattr(monitor,'aging_ssh_client',lambda ip:SSH())
    state=PipetteReader('192.168.6.71').sample({},1000)
    assert state['current_cycle']==100 and state['log_path'].endswith('right_1_4.log')
    assert len(calls)==1 and calls[0].startswith('python3 -c ')


def test_offline_restores_snapshot_without_network(tmp_path):
    state=reduce_sample({},probe(100),1000)
    state=reduce_sample(state,probe(110),1060)
    store=saved(tmp_path,state,1060)
    recovered=PipetteStore(store.path,clock=lambda:2000)
    test=channel(recovered)
    assert test['status']=='offline' and test['current_cycle']==110
    assert test['estimated_end'] is not None


def test_stage_changes_follow_command_or_summary_and_new_log_resets():
    original=probe()
    state=reduce_sample({},original,1000)
    next_probe=probe(1)
    next_probe['path']=next_probe['processes'][0]['path']='/data/logs/eight_channel_rail_lifetime_test_1_2.log'
    next_probe['processes'][0]['progress']='1_2'
    next_probe['summary']['progress']='1_2'
    updated=reduce_sample(state,next_probe,1060)
    assert updated['phase']=='1/2 Lifetime'
    assert updated['session_id']!=state['session_id']
    # No summary: the supplied command/log naming is supported as well.
    next_probe.update(summary={},tail='',head='')
    next_probe['processes'][0]['cycles']='12500'
    assert reduce_sample({},next_probe,1060)['target_cycles']==12500


def test_pipette_source_failure_does_not_hide_other_families():
    def fail(): raise OSError('cache unavailable')
    result=overview(clock=lambda:1000,providers={
        'pipette':fail,
        'ot3':lambda:dict(devices=[dict(ip='192.168.6.244',name='RL1',channels=[])]),
    })
    assert result['sources']['pipette']['available'] is False
    assert result['sources']['ot3']['available'] is True
    assert len(result['devices'])==1


def test_ninety_six_progress_and_identity_reach_workspace(tmp_path):
    p = probe(520, mode='ninety_six_rail')
    p['summary'].update(pipette_sn=DEVICES['192.168.6.82'], cycles=7969)
    p['head'] = 'Progress: 1_4; cycles: 7969; volume: 1000.0 uL/channel\n'
    p['tail'] = 'Cycle 520/7969 completed\n'
    p['path'] = p['processes'][0]['path'] = '/data/logs/ninety_six_rail_lifetime_test_resume.log'
    p['processes'][0].update(mode='ninety_six_rail', cycles='7969')
    store = PipetteStore(tmp_path/'96.sqlite3', clock=lambda:1000)
    store.configure('192.168.6.82', '96l0', gripper_sn=DEVICES['192.168.6.82'])
    assert store.claim('192.168.6.82', 'test')
    assert store.save('192.168.6.82', 'test', reduce_sample({}, p, 1000))
    device = overview(clock=lambda:1000, providers={'pipette':store.public})['devices'][0]
    assert device['name'] == '96l0' and device['sn'] == DEVICES['192.168.6.82']
    test = device['tests'][0]
    assert test['mode'] == 'ninety_six_rail' and test['status'] == 'running'
    assert test['current_cycle'] == 520 and test['target_cycles'] == 7969


def test_ninety_six_migrates_existing_monitor_once(tmp_path, monkeypatch):
    path = tmp_path/'existing.sqlite3'
    store = PipetteStore(path)
    with store.connect() as db:
        db.execute('CREATE TABLE pipette_settings (key TEXT PRIMARY KEY)')
        db.executemany('INSERT INTO pipette_settings VALUES (?)',
                       [('seeded',), ('ot3_names_v1',), ('peek_devices_v1',)])
    store.configure('192.168.6.71', 'custom existing name')
    monkeypatch.setenv('PRODUCTION_PLATFORM_PIPETTE_AGING_DB_PATH', str(path))
    pipette_monitor.cache_clear()
    try:
        rows = {r['ip']:r for r in pipette_monitor().store.rows()}
        assert len(rows) == 5 and rows['192.168.6.71']['name'] == 'custom existing name'
        for ip in ('192.168.6.82', '192.168.6.249', '192.168.6.132', '192.168.6.99'):
            assert rows[ip]['manual_sn'] == DEVICES[ip] and rows[ip]['enabled']
        pipette_monitor().store.remove('192.168.6.82')
        pipette_monitor.cache_clear()
        assert len(pipette_monitor().store.rows()) == 4
    finally:
        pipette_monitor.cache_clear()


def test_pipette_endpoint_reads_snapshot_only_and_inherits_auth(monkeypatch):
    from fastapi import Depends, FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from api.routers import aging_overview
    from modules.auth.dependencies import require_platform_access
    calls=[]
    monkeypatch.setattr(aging_overview,'pipette_monitor',lambda:SimpleNamespace(
        store=SimpleNamespace(public=lambda:calls.append('snapshot') or dict(devices=[]))))
    app=FastAPI()
    app.include_router(aging_overview.router,dependencies=[Depends(require_platform_access)])
    def denied(): raise HTTPException(401)
    app.dependency_overrides[require_platform_access]=denied
    client=TestClient(app)
    path='/production/aging-validation/pipettes/monitor'
    assert client.get(path).status_code==401 and calls==[]
    app.dependency_overrides[require_platform_access]=lambda:object()
    assert client.get(path).json()==dict(devices=[])
    assert calls==['snapshot']
    assert client.post(path).status_code==405
