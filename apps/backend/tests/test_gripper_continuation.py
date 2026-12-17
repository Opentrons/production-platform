import json
from copy import deepcopy

import pytest

from modules.aging_validation.live_progress import LiveStore, empty_run, parse_lines
from modules.aging_workspace.overview import overview


def fixture(tmp_path):
    now = [1000]
    store = LiveStore(tmp_path/'live.sqlite3', clock=lambda: now[0])
    ip = '192.168.6.128'
    store.configure(ip, 'GPL8')
    assert store.claim(ip, 'test')
    state = {**empty_run('session', 'file'), 'sampled_at': 1000, 'identity_at': 1000,
        'gripper_sn': 'GRP123', 'log_sn': 'GRP123', 'phase': '1/8 Lifetime',
        'process_id': 'boot:pid:birth', 'process_running': True, 'current_cycle': 321,
        'target_cycles': 8504, 'progress_at': 1000, 'cycle_observed_at': 1000,
        'history': [dict(at=820,cycle=311),dict(at=1000,cycle=321)]}
    store.save(ip, 'test', state)
    record = dict(process_id=state['process_id'],file_id='file',sn='GRP123',phase='1/8 Lifetime',
        previous_completed_cycles=10996,phase_target_cycles=19500,run_target_cycles=8504,
        previous_csv='/data/old.csv',current_csv='/data/new.csv')
    return store, ip, state, record, now


def test_verified_continuation_counts_and_remaining_work_are_separate(tmp_path):
    store,ip,state,record,now=fixture(tmp_path)
    assert store.public()['devices'][0]['conflict']=='stage_target_mismatch'
    store.register_continuation(ip,record)
    d=store.public()['devices'][0]
    assert d['status']=='running' and d['conflict'] is None
    assert d['current_cycle']==10996+321 and d['target_cycles']==19500
    assert d['run_current_cycle']==321 and d['run_target_cycles']==8504
    assert d['percent']==round(11317/19500*100,2)
    assert d['remaining_seconds']==(8504-321+1)*18
    assert d['history']==[dict(at=820,cycle=11307),dict(at=1000,cycle=11317)]
    assert json.loads(store.rows()[0]['snapshot'])==state, 'Raw cycle and timing evidence must stay unchanged'
    projected=overview(clock=lambda:1000,providers={'gripper':store.public})['devices'][0]['tests'][0]
    assert projected['current_cycle']==11317 and projected['target_cycles']==19500
    assert projected['previous_completed_cycles']==10996 and projected['run_target_cycles']==8504
    assert projected['estimated_end']==1000+d['remaining_seconds']
    # Persisted association survives API restart; repeated reads do not double-count.
    restored=LiveStore(store.path,clock=lambda:1000)
    assert restored.public()['devices'][0]['current_cycle']==11317
    now[0]=2000
    offline=store.public()['devices'][0]
    assert offline['status']=='offline' and offline['current_cycle']==11317
    assert offline['remaining_seconds']==d['remaining_seconds']


@pytest.mark.parametrize('changes',[
    {'process_id':'other-process'},{'file_id':'new-file'},{'sn':'OTHER'},
    {'phase':'1/4 Lifetime'},{'previous_completed_cycles':10995},
    {'previous_completed_cycles':True},{'phase_target_cycles':39000},
    {'run_target_cycles':8505}, {'previous_csv':''},
])
def test_unverified_associations_are_rejected(tmp_path,changes):
    store,ip,state,record,_=fixture(tmp_path)
    with pytest.raises(ValueError):store.register_continuation(ip,{**record,**changes})
    assert store.public()['devices'][0]['conflict']=='stage_target_mismatch'


@pytest.mark.parametrize('changes',[
    {'process_id':'boot:new:birth'}, {'file_id':'rotated'},
    {'log_sn':'OTHER','gripper_sn':'OTHER'}, {'phase':'1/4 Lifetime'},
    {'target_cycles':9002},
])
def test_prior_counts_never_follow_another_process_file_device_or_stage(tmp_path,changes):
    store,ip,state,record,_=fixture(tmp_path)
    store.register_continuation(ip,record)
    store.save(ip,'test',{**state,**changes})
    d=store.public()['devices'][0]
    assert d['previous_completed_cycles']==0 and d['current_cycle']==321
    assert d['conflict'] is not None


def test_completion_stays_explicit_and_preserves_continuation_after_detachment(tmp_path):
    store,ip,state,record,_=fixture(tmp_path)
    store.register_continuation(ip,record)
    state.update(current_cycle=8504)
    store.save(ip,'test',state)
    assert store.public()['devices'][0]['status']=='running', 'Last cycle started is not completion'
    state.update(completed=True,process_running=False,finished_at=990,completion_time_source='log')
    store.save(ip,'test',state)
    d=store.public()['devices'][0]
    assert d['status']=='finished' and d['current_cycle']==19500
    assert d['finished_at']==990 and d['remaining_seconds'] is None
    store.preserve_completed_run(store.rows()[0],state,1000)
    assert state['completed_run']['sn']=='GRP123'
    state.update(gripper_sn=None,identity_at=None,http_gripper_sn=None)
    store.save(ip,'test',state)
    d=store.public()['devices'][0]
    assert d['target_cycles']==19500 and d['current_cycle']==19500 and d['conflict'] is None


def test_multiple_cycle_lines_share_one_timing_observation():
    state=empty_run('session','file')
    parse_lines(state,b'-> Starting Test Cycle 1/100\n-> Starting Test Cycle 2/100\n',1000)
    parse_lines(state,b'-> Starting Test Cycle 3/100\n-> Starting Test Cycle 4/100\n',1180)
    assert state['history']==[dict(at=1000,cycle=2),dict(at=1180,cycle=4)]


def test_existing_grouped_history_uses_last_cycle_of_each_sample(tmp_path):
    store,ip,state,record,_=fixture(tmp_path)
    state['history']=[dict(at=820,cycle=310),dict(at=820,cycle=311),dict(at=1000,cycle=320),dict(at=1000,cycle=321)]
    store.save(ip,'test',state)
    store.register_continuation(ip,record)
    d=store.public()['devices'][0]
    assert d['remaining_seconds']==(8504-321+1)*18
    assert len(d['history'])==2
