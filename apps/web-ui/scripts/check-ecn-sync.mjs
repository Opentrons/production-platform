import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'
import { setImmediate as flush } from 'node:timers/promises'
import ts from 'typescript'
import { computed, reactive, ref, watch } from 'vue'

const component = fs.readFileSync(new URL('../src/views/modules/ecn/EcnView.vue', import.meta.url), 'utf8')
const source = component.split('<script setup lang="ts">')[1].split('</script>')[0]
const script = ts.transpileModule(source.replace(/^import .*$/gm, ''), {
  compilerOptions: { target: ts.ScriptTarget.ES2022 },
}).outputText
const setup = new Function('dependencies', `
  const { computed, reactive, ref, watch, ecnApi, localStorage } = dependencies
  const useI18n = () => ({ t: key => key })
  const onMounted = () => {}
  const onBeforeUnmount = () => {}
  ${script}
  return { switchTable, applySearch, applyStatusFilter, statusFilter, page, refreshRecords, records, syncing, syncStatus, notice,
    optionalIpqcKeys, selectedIpqcColumns, visibleIpqcColumns, ipqcTableWidth,
    scanLimits, monitorSettings, monitorDraft, openMonitorSettings, saveMonitorSettings, monitorSettingsOpen, comparisonSides }
`)

function createPage(sync = async () => ({ data: { in_sync: true } }), storage = new Map()) {
  const localStorage = { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  const calls = []
  const queries = []
  const ecnApi = {
    async saveMonitorSettings(settings) {
      calls.push('save ' + settings.scan_limit)
      return { data: { ...settings } }
    },
    sync(table) {
      calls.push('sync ' + table)
      return sync()
    },
    async list(params) {
      queries.push(params)
      const { table } = params
      calls.push('list ' + table)
      return { data: { records: [{ table }], total: 1 } }
    },
  }
  return { calls, queries, ...setup({ computed, reactive, ref, watch, ecnApi, localStorage }) }
}

test('count differences distinguish a verified empty list from unavailable historical data', () => {
  const { comparisonSides } = createPage()
  const result = { categories: [{ category: 'missing_ipqc', details: [{ ecn_number: 'ECN-0592' }] }] }
  assert.deepEqual(comparisonSides(result, {}), [
    { source: 'ENG', missing: 'IPQC', numbers: ['ECN-0592'] },
    { source: 'IPQC', missing: 'ENG', numbers: undefined },
  ])
  assert.deepEqual(comparisonSides(result, { missing_ipqc: [], missing_eng: ['ECN-0600'] }), [
    { source: 'ENG', missing: 'IPQC', numbers: [] },
    { source: 'IPQC', missing: 'ENG', numbers: ['ECN-0600'] },
  ])
})

test('scan settings discard unsaved edits and retain the chosen range after save', async () => {
  const page = createPage()
  assert.deepEqual(page.scanLimits, [0, 10, 50, 100, 200])
  page.openMonitorSettings()
  page.monitorDraft.scan_limit = 10
  page.monitorSettingsOpen.value = false
  page.openMonitorSettings()
  assert.equal(page.monitorDraft.scan_limit, 0)
  page.monitorDraft.scan_limit = 50
  await page.saveMonitorSettings()
  assert.equal(page.monitorSettingsOpen.value, false)
  assert.equal(page.monitorSettings.scan_limit, 50)
  assert.deepEqual(page.calls, ['save 50'])
})

test('IPQC column selection resizes the table and survives reopening without changing records', async () => {
  const storage = new Map()
  const page = createPage(undefined, storage)
  const optional = ['handling', 'before_change', 'after_change', 'actual_date', 'verify_date', 'notes']
  assert.deepEqual(page.optionalIpqcKeys, optional)
  const fullWidth = page.ipqcTableWidth.value
  assert.equal(page.visibleIpqcColumns.value.length, 13)
  page.selectedIpqcColumns.value = optional.filter(key => key !== 'before_change')
  assert.equal(page.ipqcTableWidth.value, fullWidth - 260)
  assert.equal(page.visibleIpqcColumns.value.find(column => column.key === 'status').width, 100)
  page.selectedIpqcColumns.value = []
  await flush()
  const reopened = createPage(undefined, storage)
  assert.deepEqual(reopened.visibleIpqcColumns.value.map(column => column.key),
    ['ecn_number', 'product_name', 'issuer', 'change_date', 'category', 'purpose', 'status'])
  reopened.selectedIpqcColumns.value = reopened.optionalIpqcKeys.slice()
  assert.equal(reopened.ipqcTableWidth.value, fullWidth)
  assert.deepEqual(page.calls, [])
})

test('IPQC status filters start on page one, survive refresh and clear for ENG', async () => {
  const page = createPage()
  page.switchTable('ipqc')
  await flush()
  page.page.value = 3
  page.statusFilter.value = 'undefined'
  page.applyStatusFilter()
  await flush()
  assert.equal(page.queries.at(-1).page, 1)
  assert.equal(page.queries.at(-1).status, 'undefined')
  await page.refreshRecords()
  assert.equal(page.queries.at(-1).status, 'undefined')
  page.switchTable('eng')
  await flush()
  assert.equal(page.queries.at(-1).status, undefined)
  assert.equal(page.statusFilter.value, '')
})

test('opening either tab and searching only read cached rows', async () => {
  const page = createPage()
  page.switchTable('eng')
  page.switchTable('eng')
  await flush()
  assert.equal(page.syncStatus.value, null)
  page.applySearch()
  await flush()
  page.switchTable('ipqc')
  await flush()
  page.switchTable('eng')
  await flush()
  assert.deepEqual(page.calls, ['list eng', 'list eng', 'list ipqc', 'list eng'])
})

for (const table of ['eng', 'ipqc']) {
  test(table + ' refresh syncs once, reloads the list and reports the result', async () => {
    const pending = Promise.withResolvers()
    const page = createPage(() => pending.promise)
    page.switchTable(table)
    await flush()
    const refreshing = page.refreshRecords()
    await page.refreshRecords()
    assert.equal(page.syncing.value, true)
    assert.equal(page.records.value[0].table, table)
    const status = { in_sync: table === 'eng', changed_count: table === 'eng' ? 0 : 1 }
    pending.resolve({ data: status })
    await refreshing
    assert.deepEqual(page.calls, ['list ' + table, 'sync ' + table, 'list ' + table])
    assert.deepEqual(page.syncStatus.value, status)
    assert.equal(page.syncing.value, false)
  })
}

test('sync failure clears old sync status and keeps cached records with a warning', async () => {
  const page = createPage(async () => { throw new Error('Unavailable') })
  page.switchTable('eng')
  await flush()
  page.syncStatus.value = { in_sync: true }
  await page.refreshRecords()
  assert.equal(page.syncStatus.value, null)
  assert.equal(page.syncing.value, false)
  assert.equal(page.notice.value.message, 'ecn.syncUnavailable')
  assert.equal(page.records.value[0].table, 'eng')
})

test('a late ENG sync cannot replace IPQC records or status', async () => {
  const pending = Promise.withResolvers()
  const page = createPage(() => pending.promise)
  page.switchTable('eng')
  await flush()
  const refreshing = page.refreshRecords()
  page.switchTable('ipqc')
  pending.resolve({ data: { in_sync: true } })
  await refreshing
  assert.deepEqual(page.calls, ['list eng', 'sync eng', 'list ipqc'])
  assert.equal(page.syncStatus.value, null)
  assert.equal(page.records.value[0].table, 'ipqc')
})
