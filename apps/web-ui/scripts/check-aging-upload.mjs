import assert from 'node:assert/strict'
import { estimateRunEnd, planFor, progressOptions, suggestType, targetSheet, validatePlan } from '../src/scripts/modules/aging-validation/uploadPlan.ts'
import { makeGroup, readUploadDevices, reconcileMatches, saveUploadDevices, sendPendingFiles } from '../src/scripts/modules/aging-validation/uploadQueue.ts'
import { uploadWithProgress } from '../src/scripts/modules/aging-validation/uploadClient.ts'

const group = (changes = {}) => ({
  serialNumber: 'GRPV1220240529004', progress: '1/4 Lifetime', nextStartAt: '2026-12-01T10:00',
  files: [{ testType: 'life' }, { testType: 'cap' }, { testType: 'force' }], ...changes,
})
assert.deepEqual(progressOptions.map(stage => planFor(stage).currentCycles), [19500, 19500, 39000, 78000, 156000, 156000])
assert.deepEqual(progressOptions.map(stage => planFor(stage).currentDays), [4.09, 4.09, 8.18, 16.36, 32.72, 32.72])
assert.deepEqual(planFor('1/4 Lifetime'), { currentCycles: 19500, currentDays: 4.09, nextStage: '1/2 Lifetime', nextCycles: 39000, nextDays: 8.18 })
assert.equal(planFor('3 Lifetime').nextStage, null)
assert.equal(estimateRunEnd('2026-12-29T23:00', planFor('1/8 Lifetime').nextCycles), '2027-01-03 01:09:36')
assert.equal(estimateRunEnd('2026-12-01T10:00', planFor('1/4 Lifetime').nextCycles), '2026-12-09 14:19:12')
assert.equal(estimateRunEnd('2026-12-01T10:00', planFor('1/2 Lifetime').nextCycles), '2026-12-17 18:38:24')
assert.equal(estimateRunEnd('2026-02-30T10:00', 19500), null)
assert.equal(estimateRunEnd('9999-12-31T23:59', 19500), null)
assert.equal(estimateRunEnd('2026-12-01T10:00', planFor('3 Lifetime').nextCycles), null)
assert.equal(targetSheet(' GRPV1220240529004 ', '1/4 Lifetime', 'life'), '1/4-life-GRPV1220240529004')
assert.equal(suggestType('gripper_lifetime_test_run-26-11-25-02-56-44_force_20.csv'), 'life')
assert.equal(suggestType('device_cap.csv'), 'cap')
assert.equal(suggestType('gripper_lifetime_cap.csv'), 'cap')
assert.equal(suggestType('device_force.csv'), 'force')
assert.equal(validatePlan([group()]), null)
assert.equal(validatePlan([group(), group({ serialNumber: 'GRPV1320261114001' })]), null)
assert.equal(validatePlan([group(), group({ progress: '1/2 Lifetime' })]), null)
assert.equal(validatePlan([group(), group()]), 'duplicate')
assert.equal(validatePlan([group({ files: [{ testType: 'cap' }, { testType: 'cap' }] })]), 'duplicate')
assert.equal(validatePlan([group({ serialNumber: '' })]), 'missingSn')
assert.equal(validatePlan([group({ serialNumber: 'invalid/SN' })]), 'invalidSn')
assert.equal(validatePlan([group({ nextStartAt: '' })]), 'missingTime')
assert.equal(validatePlan([group({ nextStartAt: '2026-02-30T10:00' })]), 'invalidTime')
assert.equal(validatePlan([group({ nextStartAt: '2026-12-01T24:00' })]), 'invalidTime')
assert.equal(validatePlan([group({ nextStartAt: '2028-02-29T10:00' })]), null)
assert.equal(validatePlan([group({ progress: '3 Lifetime', nextStartAt: '' })]), null)
assert.equal(validatePlan([group({ files: [{ testType: 'cap' }, { testType: 'force' }], nextStartAt: '' })]), null)
assert.equal(validatePlan([group({ files: [] }), group()]), null)
assert.equal(validatePlan([group({ files: [] })]), 'empty')

const savedDevices = new Map()
const storage = {
  getItem: key => savedDevices.get(key) ?? null,
  setItem: (key, value) => savedDevices.set(key, value),
}
const settings = [
  { ...makeGroup(), serialNumber: ' SN-001 ', progress: '1/2 Lifetime', mode: 'Normal', nextStartAt: '2026-12-01T10:00', files: [{ jobId: 'old-job' }] },
  { ...makeGroup(), serialNumber: 'SN-002', progress: '1/4 Lifetime' },
]
assert.equal(saveUploadDevices('account-a', settings, storage), true)
const restored = readUploadDevices('account-a', storage)
assert.deepEqual(restored.map(({ serialNumber, progress, mode, nextStartAt, files }) => ({ serialNumber, progress, mode, nextStartAt, files })), [
  { serialNumber: 'SN-001', progress: '1/2 Lifetime', mode: 'Normal', nextStartAt: '', files: [] },
  { serialNumber: 'SN-002', progress: '1/4 Lifetime', mode: 'Fast', nextStartAt: '', files: [] },
])
assert.deepEqual(readUploadDevices('account-b', storage), [])
assert.equal(saveUploadDevices('account-a', [restored[1]], storage), true)
assert.deepEqual(readUploadDevices('account-a', storage).map(device => device.serialNumber), ['SN-002'])

const a = makeGroup(), b = makeGroup()
a.serialNumber = 'SN-A'; b.serialNumber = 'SN-B'
const queueFile = (id, testType) => ({ id, testType, file: { name: `${id}.csv` }, status: 'queued', error: '', result: null })
const ot3Group = { ...makeGroup(), ...group({ files: [] }) }
const ot3File = { ip: '192.168.6.66', relative_path: 'run/matched.csv', size: 10, modified_at: 1741000000 }
reconcileMatches(ot3Group, [{
  testType: 'force', candidates: [], selected: {
    id: 'ot3/matched', name: 'matched.csv', size: 10, lastModified: 1741000000000,
    path: '192.168.6.66:/data/testing_data/run/matched.csv', ot3File,
    identity: { serialNumber: ot3Group.serialNumber, progress: ot3Group.progress, testType: 'force', run: '26-11-25-01-19-51' },
  },
}])
await sendPendingFiles([ot3Group], async payload => {
  assert.deepEqual(payload.ot3File, ot3File)
  assert.equal(payload.configFile, undefined)
  assert.equal(payload.serverFile, undefined)
  return { success: true, data: { rows_written: 1 } }
}, 'Upload failed')
assert.equal(ot3Group.files[0].status, 'success')
a.files = [queueFile('first', 'life'), queueFile('second', 'cap')]
b.files = [queueFile('third', 'force')]
const calls = []
await sendPendingFiles([a, b], async payload => {
  calls.push(payload)
  if (payload.testType === 'cap') throw { response: { data: { detail: 'Write timeout' } } }
  return { success: true, data: { rows_written: 2 } }
}, 'Upload failed')
assert.deepEqual(calls.map(p => p.serialNumber), ['SN-A', 'SN-B'])
assert.deepEqual([...a.files, ...b.files].map(f => f.status), ['queued', 'error', 'success'])
assert.equal(a.files[1].error, 'Write timeout')
calls.length = 0
await sendPendingFiles([a, b], async payload => {
  calls.push(payload)
  return { success: true, data: { rows_written: 3 } }
}, 'Upload failed', ['second'])
assert.equal(calls.length, 1)
assert.equal(calls[0].testType, 'cap')
assert.equal(a.files[1].status, 'success')
assert.equal(a.files[1].error, '')
assert.equal(a.files[1].result.rows_written, 3)
assert.equal(a.files[0].result, null)
await sendPendingFiles([a, b], async payload => {
  assert.equal(payload.testType, 'life')
  return { success: true, data: { rows_written: 2 } }
}, 'Upload failed')
assert.equal(a.files[0].result.rows_written, 2)

// A lost polling response reattaches to the same background task, never reuploads a file.
let starts = 0, polls = 0, retries = 0
const savedJob = { requestKey: 'stable-request' }
const result = { rows_written: 5000 }
const client = {
  startUpload: async () => { starts++; return { data: { id: 'job-1', status: 'uploading', rows_written: 2000, total_rows: 5000 } } },
  getUpload: async id => {
    assert.equal(id, 'job-1')
    if (++polls === 1) throw new Error('Network interrupted')
    return { data: { id, status: 'success', rows_written: 5000, total_rows: 5000, result } }
  },
  retryUpload: async () => { retries++; throw new Error('Unexpected retry') },
}
assert.equal((await uploadWithProgress(client, {}, savedJob, async () => {})).data, result)
assert.equal(starts, 1); assert.equal(retries, 0); assert.equal(savedJob.writtenRows, 5000)
await uploadWithProgress(client, {}, savedJob, async () => {})
assert.equal(starts, 1)

// Deferred sends prove the two-device bound and per-SN ordering under real concurrency.
const groups = ['SN1', 'SN2', 'SN3'].map(serialNumber => ({ ...makeGroup(), serialNumber,
  files: [queueFile(`${serialNumber}-life`, 'life'), queueFile(`${serialNumber}-cap`, 'cap')] }))
let concurrent = 0, peak = 0
const devices = new Set(), pending = []
const batch = sendPendingFiles(groups, async payload => {
  assert.ok(!devices.has(payload.serialNumber))
  devices.add(payload.serialNumber); concurrent++; peak = Math.max(peak, concurrent)
  await new Promise(resolve => pending.push(resolve))
  concurrent--; devices.delete(payload.serialNumber)
  return { success: true, data: result }
}, 'Failed')
for (let tick = 0; tick < 30 && groups.some(g => g.files.some(f => f.status !== 'success')); tick++) {
  pending.shift()?.()
  await new Promise(resolve => setImmediate(resolve))
}
await batch
assert.equal(peak, 2)
assert.ok(groups.every(g => g.files.every(f => f.status === 'success')))
console.log('Aging upload: per-SN targets, overwrite prevention, next-run scheduling, stage plans and partial retry verified')
