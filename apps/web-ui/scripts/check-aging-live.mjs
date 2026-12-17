import assert from 'node:assert/strict'
import { ageSeconds, freshLive, matchedLive, overlayLive, LIVE_SAMPLE_TTL, LIVE_IDENTITY_TTL, LIVE_LOG_SAMPLE_SECONDS } from '../src/scripts/modules/aging-validation/liveModel.ts'

const report = (sheet_id, sn, status='pending') => ({ sheet_id, sn, status, current_stage: '1/4 Lifetime', cycles: 19500, stage_percent: 25, completed_stages: 1, stages: [], warnings: [] })
const devices = [report(1,'GRP123'), report(2,'GRP1234'), report(3,'OTHER','running')]
const run = { ip: '192.168.6.66', name: 'Aging station 01', enabled: true, gripper_sn: 'GRP123', identity_confirmed: true,
  association_verified: true, session_id: 'run-1', phase: '1/2 Lifetime', status: 'running', conflict: null,
  current_cycle: 8713, target_cycles: 39000, percent: 22.34, sampled_at: 1000, identity_at: 1000, updated_at: 1000 }
assert.equal(ageSeconds(null,1010),null)
assert.equal(ageSeconds(1000,1010),10)
assert.equal(ageSeconds(1011,1010),0)
assert.equal(freshLive(run,1010),true)
assert.equal(freshLive(run,1000 + LIVE_LOG_SAMPLE_SECONDS + 1),true,'Normal 3-minute sampling must not appear offline')
assert.equal(freshLive(run,1000 + LIVE_SAMPLE_TTL + 1),false)
assert.equal(freshLive({ ...run, identity_at: 1000 - LIVE_IDENTITY_TTL - 1 },1000),false)
assert.equal(freshLive({ ...run, status: 'conflict' },1000),false)
const matches=matchedLive(devices,[run],1000)
assert.equal(matches.size,1)
assert.equal(matches.get(1).name,'Aging station 01')
const manual = { ...run, identity_source: 'manual', configured_gripper_sn: run.gripper_sn, manual_sn_active: true }
assert.equal(matchedLive(devices,[manual],1000).get(1).gripper_sn,'GRP123','Manual identities can match reports')
assert.equal(matchedLive(devices,[{ ...manual,identity_confirmed:false,association_verified:false,manual_sn_pending:true }],1000).size,0,'An expired manual run binding is not auto-linked')
const overlaid=overlayLive(devices,[run],1000)
assert.equal(overlaid[0].status,'running')
assert.equal(overlaid[0].current_stage,'1/2 Lifetime')
assert.equal(overlaid[0].cycles,19500,'Live cycle starts must not be added to historical cycles')
assert.equal(overlaid[0].completed_stages,1)
assert.equal(devices[0].status,'pending','Cached reports remain immutable')
assert.equal(overlaid[1].status,'pending','SN substrings must not match')
assert.equal(overlaid[2].status,'running','Unmonitored historical states are preserved')
assert.equal(overlayLive(devices,[run],1000 + LIVE_SAMPLE_TTL + 1)[0].status,'unknown','Expired monitoring must not remain running')
assert.equal(overlayLive(devices,[{ ...run,status:'finished' }],1000)[0].status,'unknown','Log completion does not complete a report')
assert.equal(matchedLive([...devices,report(4,'GRP123')],[run],1000).size,0,'Duplicate reports are not auto-linked')
assert.equal(matchedLive(devices,[run,{ ...run,ip:'192.168.6.67' }],1000).size,0,'Duplicate OT3 identities are not auto-linked')
assert.equal(matchedLive(devices,[{ ...run,enabled:false }],1000).size,0)
console.log('Aging live: exact SN association, conflicts, freshness, machine names, historical isolation and completion semantics verified')
