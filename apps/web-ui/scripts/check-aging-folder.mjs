import assert from 'node:assert/strict'
import { parseFilename, matchDevice, parseSerialNumbers } from '../src/scripts/modules/aging-validation/folderMatch.ts'
import { makeGroup, sendPendingFiles, reconcileMatches } from '../src/scripts/modules/aging-validation/uploadQueue.ts'

const names = {
  life: 'gripper_lifetime_test_run-26-11-25-01-19-51_force_20_SN-GRP123_progress-1_4_life.csv',
  cap: 'gripper_robot_sensor_check_run-26-11-25-01-19-51_force_20_SN-GRP123_progress-1_4_cap.csv',
  force: 'gripper_robot_force_check_run-26-11-25-01-19-51_SN-GRP123_force_20_progress-1_4_force.csv',
}
for (const [testType, name] of Object.entries(names)) assert.deepEqual(parseFilename(name), { serialNumber: 'GRP123', progress: '1/4 Lifetime', testType, run: '26-11-25-01-19-51' })
assert.equal(parseFilename(names.life.replace('_life.csv', '_force.csv')), null)
assert.equal(parseFilename(names.cap.replace('26-11-25', '26-02-30')), null)
assert.equal(parseFilename('device_force.csv'), null)
assert.equal(parseFilename(names.force.replace('GRP123', 'GRP_123-X')).serialNumber, 'GRP_123-X')
for (const [slug, progress] of [['1_8','1/8'],['1_4','1/4'],['1_2','1/2'],['1','1'],['2','2'],['3','3']]) {
  assert.equal(parseFilename(names.life.replace('progress-1_4', `progress-${slug}`)).progress, `${progress} Lifetime`)
}
const candidate = (name, id = name) => ({ id, name, path: `folder/${name}`, size: 100, lastModified: 0, identity: parseFilename(name) })
const files = Object.values(names).map(name => candidate(name))
const config = { ...makeGroup(), serialNumber: 'GRP123', progress: '1/4 Lifetime' }
assert.deepEqual(matchDevice(files, config).slots.map(s => s.selected.identity.testType), ['cap','force','life'])
assert.ok(matchDevice(files, { ...config, serialNumber: 'GRP1234' }).slots.every(s => s.selected === null))
assert.ok(matchDevice(files, { ...config, progress: '1/2 Lifetime' }).slots.every(s => s.selected === null))
const newer = candidate(names.life.replace('26-11-25', '26-11-26'))
const latest = matchDevice([...files, newer], { ...config, batchPolicy: 'same' })
assert.equal(latest.run, '26-11-26-01-19-51')
assert.equal(latest.slots.filter(s => s.selected).length, 1) // never fill gaps from old batches
const each = matchDevice([...files, newer], config)
assert.equal(each.slots.filter(s => s.selected).length, 3)
assert.equal(each.slots.find(s => s.testType === 'life').selected.id, newer.id)
assert.equal(each.slots.find(s => s.testType === 'life').candidates.length, 2)
assert.equal(matchDevice([...files, newer], { ...config, choices: { life: files[0].id } }).slots.find(s => s.testType === 'life').selected.id, files[0].id)
const duplicate = candidate(names.cap, 'other-directory')
assert.equal(matchDevice([...files, duplicate], config).slots.find(s => s.testType === 'cap').selected, null)
assert.equal(matchDevice([...files, duplicate], { ...config, choices: { cap: duplicate.id } }).slots.find(s => s.testType === 'cap').selected.id, duplicate.id)
assert.equal(matchDevice([...files, newer], { ...config, batchPolicy: 'same', batchRun: '26-11-25-01-19-51' }).slots.filter(s => s.selected).length, 3)
const second = Object.values(names).map(name => candidate(name.replace('GRP123','GRP456')))
assert.ok(matchDevice([...files,...second], { ...config, serialNumber: 'GRP456' }).slots.every(s => s.selected.identity.serialNumber === 'GRP456'))
const shared = [
  candidate(names.life.replace('_life.csv', '_batch-RUN1_life.csv')),
  candidate(names.cap.replace('_cap.csv', '_batch-RUN1_cap.csv').replace('01-19-51', '02-19-51')),
  candidate(names.force.replace('_force.csv', '_batch-RUN1_force.csv').replace('01-19-51', '03-19-51')),
]
const otherBatch = candidate(names.force.replace('_force.csv', '_batch-RUN2_force.csv').replace('01-19-51', '04-19-51'))
assert.deepEqual(matchDevice([...shared, otherBatch], config).slots.map(slot => slot.selected.identity.batch), ['RUN1','RUN1','RUN1'])
assert.deepEqual(matchDevice([...shared, otherBatch], { ...config, batchRun: 'batch:RUN1', batchPolicy: 'same' }).slots.map(slot => slot.selected.identity.batch), ['RUN1','RUN1','RUN1'])
assert.deepEqual(parseSerialNumbers(' GRP123\nGRP456, GRP123；GRP789 '), ['GRP123','GRP456','GRP789'])
const liveGroup = { ...config, files: [] }
reconcileMatches(liveGroup, matchDevice(files, liveGroup).slots)
liveGroup.files[0].status = 'success'
liveGroup.files[0].jobId = 'existing-job'
const saved = liveGroup.files[0]
reconcileMatches(liveGroup, matchDevice(files, liveGroup).slots)
assert.equal(liveGroup.files[0], saved)
assert.equal(liveGroup.files[0].jobId, 'existing-job')
const changed = candidate(names.cap, 'updated-mtime')
reconcileMatches(liveGroup, matchDevice([files[0], changed, files[2]], liveGroup).slots)
assert.equal(liveGroup.files[0].status, 'queued')
assert.equal(liveGroup.files[0].jobId, undefined)
assert.equal(liveGroup.files.length, 3)
const serverGroup = { ...config, files: ['life','force','cap'].map(type => ({ id: type, file: { name: names[type], size: 100, lastModified: 0 }, testType: type,
  serverFile: { relative_path: names[type], size: 100, modified_ns: '123' }, status: 'queued', error: '', result: null })) }
const order = []
await sendPendingFiles([serverGroup], async payload => {
  assert.equal(payload.configFile, undefined)
  assert.equal(payload.serverFile.relative_path, names[payload.testType])
  order.push(payload.testType)
  return { success: true, data: { rows_written: 10 } }
}, 'Failed')
assert.deepEqual(order, ['cap','force','life'])
console.log('Folder matching: all types/stages, exact SNs, multiple devices, newest batches, duplicate resolution and missing files verified')
