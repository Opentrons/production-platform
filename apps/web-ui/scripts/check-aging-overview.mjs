import assert from 'node:assert/strict'
import { currentTest, endsWithin24Hours, mergeOverview, remainingParts, weekendDay } from '../src/scripts/modules/aging-validation/overviewModel.ts'
import { agingOverviewZh, agingOverviewEn } from '../src/i18n/locales/agingOverview.ts'

const test = { status: 'running', sampled_at: 1000, stale: false, progress_at: 1000,
  progress_timeout: 60, identity_expires_at: null, estimated_end: 2000,
  estimate_while_waiting: false, percent: 100 }
assert.equal(currentTest(test, 1050).status, 'running', '100% cycle-start count is not completion')
assert.equal(currentTest(test, 1061).status, 'waiting')
assert.equal(currentTest(test, 1061).estimated_end, null, 'OT3 pauses its estimate when progress is stale')
assert.equal(currentTest({ ...test, estimate_while_waiting: true }, 1061).estimated_end, 2000, 'Verified Gripper waiting estimates remain anchored')
assert.equal(currentTest(test, 1541).status, 'offline')
assert.equal(currentTest(test, 1541).estimated_end, 2000, 'Offline devices retain the last estimate')
assert.equal(currentTest({ ...test, status: 'offline' }, 2000).estimated_end, 2000)
assert.equal(currentTest({ ...test, status: 'stopped' }, 2000).estimated_end, null)
assert.equal(currentTest({ ...test, finished_at: 1050 }, 2000).estimated_end, null)
assert.equal(currentTest({ ...test, status: 'conflict' }, 2000).estimated_end, null)
assert.equal(currentTest({ ...test, identity_expires_at: 1020 }, 1050).status, 'identity_unknown')
assert.equal(currentTest({ ...test, status: 'conflict' }, 1091).status, 'conflict')
assert.equal(currentTest({ ...test, status: 'disabled' }, 1091).status, 'disabled')
assert.equal(currentTest({ ...test, estimated_end: 900 }, 1010).status, 'running', 'An overdue estimate must not complete a test')
assert.equal(currentTest({ ...test, estimated_end: 900 }, 1010).estimated_end, 900)
assert.deepEqual(remainingParts(1000 + 86400 + 7200 + 60, 1000), { days: 1, hours: 2, minutes: 1 })
assert.deepEqual(remainingParts(1001, 1000), { days: 0, hours: 0, minutes: 1 })
assert.equal(endsWithin24Hours(1000 + 86400, 1000), false, 'Exactly 24 hours is outside the less-than-24-hour reminder')
assert.equal(endsWithin24Hours(1000 + 86399, 1000), true)
assert.equal(endsWithin24Hours(1001, 1000), true)
assert.equal(endsWithin24Hours(1000, 1000), false, 'An expired estimate uses the overdue reminder')
assert.equal(endsWithin24Hours(999, 1000), false)
for (const invalid of [null, undefined, NaN, Infinity]) assert.equal(endsWithin24Hours(invalid, 1000), false)
assert.equal(endsWithin24Hours(1001, NaN), false)

const at = value => Date.parse(value) / 1000
assert.equal(weekendDay(at('2026-12-11T15:59:59Z')), null, 'Friday 23:59:59 Beijing time')
assert.equal(weekendDay(at('2026-12-11T16:00:00Z')), 'saturday', 'Weekend starts at Beijing midnight, even on UTC Friday')
assert.equal(weekendDay(at('2026-12-12T16:00:00Z')), 'sunday')
assert.equal(weekendDay(at('2026-12-13T15:59:59Z')), 'sunday')
assert.equal(weekendDay(at('2026-12-13T16:00:00Z')), null, 'UTC Sunday is already Monday in Beijing')
for (const invalid of [null, undefined, NaN, Infinity, 1e20]) assert.equal(weekendDay(invalid), null)

const sources = { gripper: { available: true }, ot3: { available: true } }
const previous = { sources, devices: [{ device_key: 'g', device_type: 'gripper' }, { device_key: 'p', device_type: 'ot3' }] }
const partial = { sources: { ...sources, ot3: { available: false } }, devices: [{ device_key: 'new', device_type: 'gripper' }] }
const merged = mergeOverview(previous, partial)
assert.deepEqual(merged.devices.map(d => d.device_key), ['new', 'p'])
assert.deepEqual(previous.devices.map(d => d.device_key), ['g', 'p'])
assert.deepEqual(mergeOverview(merged, { sources, devices: [] }).devices, [], 'Successful empty sources remove obsolete devices')
assert.deepEqual(mergeOverview(null, partial).devices, partial.devices)

function keys(value, prefix = '') {
  return Object.entries(value).flatMap(([k, v]) => typeof v === 'object' ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}:${typeof v}`]).sort()
}
assert.deepEqual(keys(agingOverviewZh), keys(agingOverviewEn))
console.log('Aging overview: freshness, identity expiry, cycle boundaries, estimates, 24-hour and Beijing weekend boundaries, partial refresh, removal and translations verified')
