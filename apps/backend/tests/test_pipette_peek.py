import json
from copy import deepcopy

from modules.pipette_aging.monitor import PROBE, PipetteStore, reduce_sample
from modules.aging_workspace.overview import overview


def probe(*, trial=117, trials=500, base=0, checkpoint=0, status='RUNNING', process=True):
    path='/data/logs/peek_burn_in_qc_ot3_1_4.log'
    return dict(mode='peek_burn_in',path=path,file_id='file',mtime=1000,
        processes=[dict(id='boot:pid:birth',path=path,mode='peek_burn_in',cycles='130',progress='1_4')] if process else [],
        head='Progress: 1_4; cycles: 130; trials: 10\n',
        tail=f'| CURRENT = 1: SPEED = 90: TRIAL = {trial}/{trials}: CYCLE = {base} |\n',
        peek=dict(test_run_id='run-1',test_device_id='P1K123',RUN_STATUS=status,COMPLETED_CYCLES=str(checkpoint),
                  EXECUTION_PHASE='initializing',BURN_IN_TEST_RESULTS='INCOMPLETE',report_path='/data/testing_data/peek-burn-in/run-1/test-results.csv'))


def test_peek_actual_target_is_blocks_times_500_and_in_progress_pair_is_not_complete():
    p=probe()
    s=reduce_sample({},p,1000)
    assert s['target_cycles']==65000 and s['current_cycle']==116
    assert s['phase']=='1/4 Lifetime' and s['observed_sn']=='P1K123'
    assert s['mode']=='peek_burn_in' and not s['completed'] and not s['fatal']
    assert p==probe(), 'Probe is not modified'


def test_current_check_trials_never_count_as_burn_in_pairs():
    s=reduce_sample({},probe(trial=10,trials=10),1000)
    assert s['current_cycle']==0 and s['progress_detail']=='current-check/cycle-0'
    s=reduce_sample(s,probe(trial=3,trials=10,base=500,checkpoint=500),1180)
    assert s['current_cycle']==500 and s['target_cycles']==65000


def test_stopped_current_test_is_error_even_without_exception():
    p=probe(trial=8,trials=10,status='STOPPED',process=False)
    p['peek'].update(BURN_IN_TEST_RESULTS='FAIL',CURRENTS_SPEEDS_CHECK_FAIL_REASON='cycle-0/current-0.6A/speed-90/trial-8/up')
    s=reduce_sample({},p,1000)
    assert s['fatal'] and s['current_cycle']==0 and not s['completed']
    assert '0.6A' in s['failure'] and s['finished_at'] is None


def test_final_checks_and_quality_failure_prevent_false_success():
    p=probe(base=65000,checkpoint=65000,trials=10,status='COMPLETED')
    p['peek']['BURN_IN_TEST_RESULTS']='PASS'
    s=reduce_sample({},p,1000)
    assert s['current_cycle']==65000 and not s['completed']
    assert s['progress_detail']=='post-burn-in-current-check'
    p['processes']=[]
    s=reduce_sample(s,p,1010)
    assert s['completed'] and s['finished_at']==1000
    p['peek']['BURN_IN_TEST_RESULTS']='FAIL'
    s=reduce_sample(s,p,1020)
    assert s['fatal'] and not s['completed'] and s['finished_at'] is None


def test_process_restart_clears_progress_history_and_sn():
    first=reduce_sample({},probe(),1000)
    next_probe=probe(trial=3,trials=10)
    next_probe['processes'][0]['id']='new'
    next_probe['peek'].update(test_run_id='run-2',test_device_id='other-SN')
    second=reduce_sample(first,next_probe,1180)
    assert second['session_id']!=first['session_id']
    assert second['current_cycle']==0 and second['observed_sn']=='other-SN'
    assert len(second['history'])==1


def test_current_process_and_csv_target_must_agree():
    p=probe();p['processes'][0]['cycles']='50'
    assert reduce_sample({},p,1000)['conflict']=='process_target_mismatch'
    p=probe();p['processes'][0]['progress']='1_2'
    assert reduce_sample({},p,1000)['conflict']=='process_stage_mismatch'
    p=probe();p['processes'][0]['path']='wrong.log'
    assert reduce_sample({},p,1000)['conflict']=='log_not_current'
    p=probe();p['processes'].append(p['processes'][0])
    assert reduce_sample({},p,1000)['conflict']=='multiple_processes'


def test_estimates_need_completed_blocks_and_overview_keeps_identity_and_step(tmp_path):
    clock=[1000]
    store=PipetteStore(tmp_path/'pipette.sqlite3',clock=lambda:clock[0])
    store.configure('192.168.6.207','LT005')
    with store.connect() as db:db.execute("UPDATE aging_live_devices SET manual_sn='P1K123'")
    store.claim('192.168.6.207','test')
    s=reduce_sample({},probe(trial=300),1000)
    store.save('192.168.6.207','test',s)
    assert store.public()['devices'][0]['channels'][0]['estimated_end'] is None
    s=reduce_sample(s,probe(checkpoint=500,base=500),2000)
    store.save('192.168.6.207','test',s);clock[0]=2000
    assert store.public()['devices'][0]['channels'][0]['estimated_end'] is None
    p=probe(checkpoint=1000,base=1000);p['mtime']=3000
    s=reduce_sample(s,p,3000);store.save('192.168.6.207','test',s);clock[0]=3000
    d=overview(clock=lambda:3000,providers={'pipette':store.public})['devices'][0]
    assert d['name']=='LT005' and d['sn']=='P1K123'
    t=d['tests'][0]
    assert t['mode']=='peek_burn_in' and t['status']=='running' and t['target_cycles']==65000
    assert t['estimated_end']==3000+(65000-1116)*2
    assert t['progress_detail']=='cycling/cycle-1000'


def test_remote_probe_reads_only_small_results_not_recorder():
    compile(PROBE,'peek-probe','exec')
    assert 'hardware_testing.production_qc.peek_burn_in_qc_ot3' in PROBE
    assert '1048576' in PROBE and "report.name.endswith('-results.csv')" in PROBE
    assert 'import hardware_testing' not in PROBE
