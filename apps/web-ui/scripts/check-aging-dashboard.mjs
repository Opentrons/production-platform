import assert from 'node:assert/strict'
import { spreadsheetId, readSnapshot, saveSnapshot } from '../src/scripts/modules/aging-validation/dashboardSnapshot.ts'
import { filterDevices, needsAttention } from '../src/scripts/modules/aging-validation/dashboardModel.ts'
import { deviceTrend, orderedStages, stageCounts, statusCounts } from '../src/scripts/modules/aging-validation/dashboardCharts.ts'

class Storage {
  items = new Map()
  get length() { return this.items.size }
  key(i) { return [...this.items.keys()][i] ?? null }
  getItem(k) { return this.items.get(k) ?? null }
  setItem(k,v) { this.items.set(k,v) }
  removeItem(k) { this.items.delete(k) }
}
const id = 'abcdefghijklmnopqrstuv'
const url = `https://docs.google.com/spreadsheets/d/${id}/edit#gid=11`
const storage = new Storage()
const data = { spreadsheet_id: id, title: 'Report', url, fetched_at: new Date().toISOString(), devices: [], warnings: [], summary: { devices: 0 }, cached: false }
saveSnapshot(data, 'user-a', storage)
assert.equal(spreadsheetId(url), id)
assert.equal(spreadsheetId('https://example.com/spreadsheets/d/test'), null)
assert.equal(readSnapshot(url, 'user-a', storage).spreadsheet_id, id)
assert.equal(readSnapshot(id, 'user-b', storage), null)
saveSnapshot({ ...data, fetched_at: new Date(Date.now() - 700000).toISOString() }, 'user-a', storage)
assert.equal(readSnapshot(id, 'user-a', storage).stale, true)
storage.items.set(storage.key(0), '{invalid JSON')
assert.equal(readSnapshot(id, 'user-a', storage), null)
for (let i=0; i<6; i++) saveSnapshot({ ...data, spreadsheet_id: `${id}${i}` }, 'user-a', storage)
assert.equal(storage.length, 4)
const disabled = { ...storage, getItem() { throw new Error('disabled') }, setItem() { throw new Error('full') }, length: 0 }
assert.equal(readSnapshot(id, 'user-a', disabled), null)
saveSnapshot(data, 'user-a', disabled)

const device = (sn, status, stage_percent, stalls=0, warnings=[]) => ({ sn, status, stage_percent, stalls, warnings })
const devices = [device('SN10', 'completed', 100), device('SN2', 'running', 20), device('SN3', 'failed', 10), device('SN4', 'pending', 0), device('SN5', 'running', 40, 1)]
assert.equal(needsAttention(devices[0]), false)
assert.equal(needsAttention(devices[2]), true)
assert.equal(needsAttention(devices[4]), true)
assert.equal(needsAttention(device('SN6','pending',0,null)), false)
assert.deepEqual(filterDevices(devices, '', 'attention', 'sn').map(d => d.sn), ['SN3', 'SN5'])
assert.deepEqual(filterDevices(devices, ' sn2 ', 'all', 'attention').map(d => d.sn), ['SN2'])
assert.deepEqual(filterDevices(devices, '', 'all', 'sn').map(d => d.sn), ['SN2','SN3','SN4','SN5','SN10'])
assert.equal(filterDevices(devices,'','all','progress')[0].sn, 'SN4')
assert.equal(filterDevices(devices,'','all','attention')[0].sn, 'SN5')
assert.equal(devices[0].sn, 'SN10')
assert.deepEqual(statusCounts([...devices, device('SN6','unexpected',0)]), { completed: 1, running: 2, pending: 1, failed: 1, unknown: 1 })
assert.deepEqual(filterDevices(devices, '', 'failed', 'sn').map(d => d.sn), ['SN3'])
const chartDevice = {
  ...device('SN1','running',25),
  stages: [
    { stage: '1/2 Lifetime', status_key: 'pending', cycles: null, planned_cycles: 39000, jaw_avg: null, jaw_max: null },
    { stage: '1/8 Lifetime', status_key: 'completed', cycles: 0, planned_cycles: 19500, jaw_avg: 4.9, jaw_max: 5.2 },
    { stage: '1/4 Lifetime', status_key: 'running', cycles: 12345, planned_cycles: 19500, jaw_avg: null, jaw_max: 5.3 },
  ],
  pmi: [{ stage: '1/8 lifetime', input_force: 20, force: 21, s0_air: 0, s0_slot: NaN }, { stage: '1/4 Lifetime', input_force: 20, force: null }],
}
assert.deepEqual(orderedStages(['1 Lifetime','1/4 Lifetime','1/8 Lifetime','1/4 Lifetime','1/2 Lifetime']), ['1/8 Lifetime','1/4 Lifetime','1/2 Lifetime','1 Lifetime'])
assert.deepEqual(orderedStages(['1/4 Lifetime', '1/4 lifetime', '2/8 Lifetime']), ['1/4 Lifetime'])
assert.deepEqual(stageCounts(chartDevice), { completed: 1, running: 1, pending: 1, failed: 0, unknown: 0 })
const cycles = deviceTrend(chartDevice, 'cycles')
assert.deepEqual(cycles.stages, ['1/8 Lifetime', '1/4 Lifetime', '1/2 Lifetime'])
assert.deepEqual(cycles.series[0].values, [0, 12345, null])
assert.equal(cycles.measuredStages, 2)
assert.deepEqual(deviceTrend(chartDevice, 'force').series[1].values, [21, null, null])
assert.deepEqual(deviceTrend(chartDevice, 'jaw').series[0].values, [4.9, null, null])
assert.deepEqual(deviceTrend(chartDevice, 'cap').series[0].values, [0, null, null])
assert.deepEqual(deviceTrend(chartDevice, 'cap').series[1].values, [null, null, null])
assert.equal(deviceTrend({ ...chartDevice, stages: chartDevice.stages.map(s => ({ ...s, cycles: null })) }, 'cycles').hasData, false)
const duplicatePmi = deviceTrend({ ...chartDevice, pmi: [...chartDevice.pmi, { stage: '1/8 Lifetime', force: 30 }] }, 'force')
assert.equal(duplicatePmi.ambiguousStages, 1)
assert.equal(duplicatePmi.series[1].values[0], null)
console.log('Dashboard: account-scoped snapshots, cache expiry/fallback, exact sources, filters and sorting verified')
console.log('Charts: ordered stages, status counts, missing values, real zeros, PMI label matching and duplicate measurements verified')
