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
    scanLimits, monitorSettings, monitorDraft, openMonitorSettings, saveMonitorSettings, monitorSettingsOpen, comparisonSides, monitorAlertGroups,
    openReport, loadReport, clearReport, reportSubmitter, reportUrl, reportFilename, refreshApproval, recordFilters, approvalOptions, approvalLabel, loadMonitor, monitorSummary, monitorResults, runMonitorScan }
`)

const mailComponent = fs.readFileSync(new URL('../src/views/modules/ecn/EcnMailDialog.vue', import.meta.url), 'utf8')
const mailSource = mailComponent.split('<script setup lang="ts">')[1].split('</script>')[0]
const mailScript = ts.transpileModule(mailSource.replace(/^import .*$/gm, ''), {
  compilerOptions: { target: ts.ScriptTarget.ES2022 },
}).outputText
const mailSetup = new Function('recordData', 'computed', 'reactive', 'ref', 'ecnApi', 'watch', `
  const defineProps = () => ({ record: recordData })
  const defineEmits = () => () => {}
  const onMounted = () => {}
  const onBeforeUnmount = () => {}
  const useI18n = () => ({ t: (key, args) => args ? args.label + ' ' + args.value : key })
  ${mailScript}
  return { draft, validationError, preview, loadDraft, send, image, loading, sending, sent, sendError, recipients, copies }
`)

function createMail(api = {}) {
  return mailSetup({ id: 'record-1', ecn_number: 'ECN-0570', ecn_title: '1CH 8CH Pipette Software Touchpoints Update', record_url: 'https://docs.google.com/spreadsheets/d/example/edit', before_change: 'old', after_change: 'new', extra_fields: {} }, computed, reactive, ref, api, watch)
}

test('ECN mail uses the number and title, editable named recipients, inline screenshot and direct send', async () => {
  const calls = []
  const api = {
    getMailDraft: async () => ({data: {to: ['Frank Zhang <frank@opentrons.com>', 'Andy Hu <andy.hu@opentrons.com>'], cc: [], subject: 'ECN-0570 1CH 8CH Pipette Software Touchpoints Update', image: 'data:image/png;base64,fixture'}}),
    sendMail: async (id, payload) => { calls.push({id, payload}) },
  }
  const mail = createMail(api)
  await mail.loadDraft()
  assert.equal(mail.draft.subject, 'ECN-0570 1CH 8CH Pipette Software Touchpoints Update')
  assert.equal(mail.validationError.value, '')
  mail.draft.to = 'Frank Zhang <frank@opentrons.com>;Custom <custom@example.com>'
  mail.draft.cc = 'copy@example.com'
  mail.draft.body = 'Edited text'
  await mail.send()
  assert.equal(calls.length, 1)
  assert.deepEqual(calls[0].payload.to, ['Frank Zhang <frank@opentrons.com>', 'Custom <custom@example.com>'])
  assert.equal(calls[0].payload.body, 'Edited text')
  assert.deepEqual(calls[0].payload.cc, ['copy@example.com'])
  assert.equal(mail.sent.value, true)
  await mail.send()
  assert.equal(calls.length, 1)
  assert.ok(!mailComponent.includes('mail.google.com'))
})

test('missing screenshot or invalid addresses block sending, and errors retain the draft', async () => {
  let calls = 0
  const mail = createMail({getMailDraft: async () => {throw Error('capture failed')}, sendMail: async () => {calls++; throw Error('failed')} })
  await mail.loadDraft()
  assert.equal(mail.image.value, '')
  assert.equal(mail.sendError.value, 'ecn.mail.screenshotFailed')
  await mail.send()
  assert.equal(calls, 0)
  mail.draft.to = 'bad address'
  assert.equal(mail.validationError.value, 'ecn.mail.invalidAddress')
  mail.draft.to = 'custom@example.com'
  mail.image.value = 'data:image/png;base64,fixture'
  await mail.send()
  assert.equal(calls, 1)
  assert.equal(mail.sent.value, false)
  assert.equal(mail.sending.value, false)
  assert.equal(mail.draft.to, 'custom@example.com')
})

function createPage(sync = async () => ({ data: { in_sync: true } }), storage = new Map()) {
  const localStorage = { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) }
  const calls = []
  const queries = []
  const ecnApi = {
    async refreshApprovals() {
      calls.push('approvals')
      return { data: { failed: false } }
    },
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
  return { calls, queries, ecnApi, ...setup({ computed, reactive, ref, watch, ecnApi, localStorage }) }
}

test('PDF preview and download follow the latest submitter selection', async () => {
  const page = createPage()
  const pending = Promise.withResolvers()
  page.ecnApi.getReportSubmitters = async () => ({ data: { Alice: 2, Bob: 1 } })
  page.ecnApi.getScanReport = async (id, owner) => {
    assert.equal(id, 'test-scan')
    if (owner === 'Alice') return pending.promise
    return { data: new Blob([owner || 'all'], { type: 'application/pdf' }) }
  }
  page.openReport({ id: 'test-scan', scan_date: '2026-12-21' })
  await flush()
  const firstUrl = page.reportUrl.value
  assert.equal(await (await fetch(firstUrl)).text(), 'all')
  page.reportSubmitter.value = 'Alice'
  const first = page.loadReport()
  page.reportSubmitter.value = 'Bob'
  await page.loadReport()
  pending.resolve({ data: new Blob(['Alice']) })
  await first
  assert.equal(await (await fetch(page.reportUrl.value)).text(), 'Bob')
  assert.match(page.reportFilename.value, /-Bob\.pdf$/)
  await assert.rejects(fetch(firstUrl))
  page.clearReport()
  assert.equal(page.reportUrl.value, '')
})

test('scan groups use distinct counts and flag missing historical numbers for review', () => {
  const { monitorAlertGroups } = createPage()
  const groups = monitorAlertGroups({
    selected_items: ['sync', 'count', 'sequence', 'master_links'],
    categories: [
      { category: 'count', count: 0, details: [{ count_eng: 6, count_ipqc: 4 }] },
      { category: 'sequence', count: 3, details: [{ missing_numbers: [1, 2, 3] }] },
    ],
    process_logs: [{ step: 'sync', status: 'warning', message: 'Updated' }],
  })
  assert.deepEqual(groups.map(group => group.count), [0, null, 3, 0])
})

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
  assert.equal(page.visibleIpqcColumns.value.length, 14)
  page.selectedIpqcColumns.value = optional.filter(key => key !== 'before_change')
  assert.equal(page.ipqcTableWidth.value, fullWidth - 260)
  assert.equal(page.visibleIpqcColumns.value.find(column => column.key === 'status').width, 116)
  assert.equal(page.visibleIpqcColumns.value.find(column => column.key === 'approval_status').label, 'ecn.recordStatus')
  page.selectedIpqcColumns.value = []
  await flush()
  const reopened = createPage(undefined, storage)
  assert.deepEqual(reopened.visibleIpqcColumns.value.map(column => column.key),
    ['ecn_number', 'approval_status', 'product_name', 'issuer', 'change_date', 'category', 'purpose', 'status'])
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

test('approval filtering works alongside IPQC status, persists on refresh and resets on tab change', async () => {
  const page = createPage()
  page.switchTable('ipqc')
  await flush()
  page.statusFilter.value = 'Done'
  page.recordFilters.value = ['未创建', '审批中', 'ipqc:yes']
  page.page.value = 5
  page.applyStatusFilter()
  await flush()
  assert.equal(page.queries.at(-1).page, 1)
  assert.equal(page.queries.at(-1).status, 'Done')
  assert.deepEqual(page.queries.at(-1).approval_status, ['未创建', '审批中'])
  assert.equal(page.queries.at(-1).ipqc_registered, true)
  await page.refreshRecords()
  assert.deepEqual(page.queries.at(-1).approval_status, ['未创建', '审批中'])
  page.switchTable('eng')
  await flush()
  assert.equal(page.queries.at(-1).approval_status, undefined)
  assert.equal(page.queries.at(-1).ipqc_registered, undefined)
  page.recordFilters.value = ['已完成', 'ipqc:no']
  page.applyStatusFilter()
  await flush()
  assert.deepEqual(page.queries.at(-1).approval_status, ['已完成'])
  assert.equal(page.queries.at(-1).ipqc_registered, false)
  page.recordFilters.value = ['ipqc:yes', 'ipqc:no']
  page.applyStatusFilter()
  await flush()
  assert.equal(page.queries.at(-1).ipqc_registered, undefined)
  assert.equal(page.queries.at(-1).approval_status, undefined)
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
    assert.deepEqual(page.calls, ['list ' + table, 'sync ' + table, 'approvals'])
    assert.equal(page.syncing.value, true)
    assert.equal(page.records.value[0].table, table)
    const status = { in_sync: table === 'eng', changed_count: table === 'eng' ? 0 : 1 }
    pending.resolve({ data: status })
    await refreshing
    assert.deepEqual(page.calls, ['list ' + table, 'sync ' + table, 'approvals', 'list ' + table])
    assert.deepEqual(page.syncStatus.value, status)
    assert.equal(page.syncing.value, false)
  })
}

test('uncreated labels share one filter when the IPQC match changes', async () => {
  const page = createPage()
  const record = { id: 'one', approval_status: '未创建', approval_status_key: 'NOT_CREATED', ipqc_registered: false }
  page.records.value = [record]
  page.recordFilters.value = ['未创建']
  page.ecnApi.refreshApproval = async () => ({ data: { ...record, ipqc_registered: true } })
  assert.equal(page.approvalLabel(record), '未创建')
  await page.refreshApproval(record)
  assert.equal(page.records.value[0].ipqc_registered, true)
  assert.equal(page.approvalLabel(record), '未创建')
  assert.deepEqual(page.approvalOptions.value, ['未创建'])
})

test('a single approval refresh only changes the requested number and handles errors', async () => {
  const page = createPage()
  page.records.value = [{ id: 'one', approval_status: 'Undefined' }, { id: 'two', approval_status: 'Pending' }]
  page.ecnApi.refreshApproval = async id => {
    assert.equal(id, 'one')
    return { data: { approval_status: 'Approved' } }
  }
  await page.refreshApproval(page.records.value[0])
  assert.equal(page.records.value[0].approval_status, 'Approved')
  page.ecnApi.refreshApproval = async () => { throw new Error('timeout') }
  await page.refreshApproval(page.records.value[0])
  assert.equal(page.records.value[0].approval_status, 'Error')
  assert.equal(page.records.value[1].approval_status, 'Pending')
  assert.deepEqual(page.calls, [])
})

test('failed approval refresh does not prevent Google sync', async () => {
  const page = createPage()
  page.switchTable('eng')
  await flush()
  page.ecnApi.refreshApprovals = async () => { throw new Error('timeout') }
  await page.refreshRecords()
  assert.equal(page.records.value[0].approval_status, 'Error')
  assert.equal(page.syncStatus.value.in_sync, true)
})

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
  assert.deepEqual(page.calls, ['list eng', 'sync eng', 'approvals', 'list ipqc'])
  assert.equal(page.syncStatus.value, null)
  assert.equal(page.records.value[0].table, 'ipqc')
})


test('dashboard uses all-history summary and refreshes after a new scan', async () => {
  const page = createPage()
  page.ecnApi.getMonitorSummary = async () => ({data: {scan_count: 51, total_alerts: 183, pending_alerts: 2, last_scanned_at: '2026-12-22T00:00:00Z'}})
  page.ecnApi.getMonitorResults = async () => ({data: [{id: 'latest', total_alerts: 2}]})
  page.ecnApi.getMonitorSettings = async () => ({data: {scan_items: []}})
  await page.loadMonitor()
  assert.equal(page.monitorResults.value.length, 1)
  assert.equal(page.monitorSummary.value.scan_count, 51)
  assert.equal(page.monitorSummary.value.total_alerts, 183)
  assert.equal(page.monitorSummary.value.pending_alerts, 2)
  page.ecnApi.runMonitorScan = async () => ({data: {id: 'new', total_alerts: 0}})
  page.ecnApi.getMonitorSummary = async () => ({data: {scan_count: 52, total_alerts: 183, pending_alerts: 0, last_scanned_at: '2026-12-22T01:00:00Z'}})
  await page.runMonitorScan()
  assert.equal(page.monitorSummary.value.pending_alerts, 0)
  assert.equal(page.monitorSummary.value.scan_count, 52)
})
