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
    openReport, loadReport, clearReport, reportSubmitter, reportUrl, reportFilename, refreshApproval, recordFilters, approvalOptions, approvalLabel }
`)

const mailComponent = fs.readFileSync(new URL('../src/views/modules/ecn/EcnMailDialog.vue', import.meta.url), 'utf8')
const mailSource = mailComponent.split('<script setup lang="ts">')[1].split('</script>')[0]
const mailScript = ts.transpileModule(mailSource.replace(/^import .*$/gm, ''), {
  compilerOptions: { target: ts.ScriptTarget.ES2022 },
}).outputText
const mailSetup = new Function('recordData', 'computed', 'reactive', 'ref', `
  const defineProps = () => ({ record: recordData })
  const defineEmits = () => () => {}
  const useI18n = () => ({ t: (key, args) => args ? args.label + ' ' + args.value : key })
  ${mailScript}
  return { draft, composeUrl, validationError, preview }
`)

test('ECN compose uses the current sheet, edited text and recipients without sending', () => {
  const link = 'https://docs.google.com/spreadsheets/d/example/edit?foo=1&bar=2#gid=34'
  const mail = mailSetup({
    ecn_number: 'ECN-0599', ecn_title: '材料 & 版本', change_item: '尺寸 + 颜色', record_url: link,
    before_change: 'A', after_change: 'B', changed_by: 'Test',
  }, computed, reactive, ref)
  const original = new URL(mail.composeUrl.value)
  assert.equal(original.origin, 'https://mail.google.com')
  assert.equal(original.searchParams.get('view'), 'cm')
  assert.equal(original.searchParams.get('to'), 'andy.hu@opentrons.com')
  assert.equal(original.searchParams.get('su'), '[ECN-0599] 材料 & 版本')
  assert.ok(original.searchParams.get('body').includes('尺寸 + 颜色'))
  assert.ok(original.searchParams.get('body').endsWith(link))
  mail.preview.value = true
  mail.preview.value = false
  mail.draft.to = 'andy.hu@opentrons.com;second@example.com'
  mail.draft.cc = 'second@example.com，copy@example.com'
  mail.draft.subject = 'ECN #42'
  mail.draft.body = 'A & B\nC + D'
  assert.equal(mail.validationError.value, '')
  const edited = new URL(mail.composeUrl.value).searchParams
  assert.equal(edited.get('to'), 'andy.hu@opentrons.com,second@example.com')
  assert.equal(edited.get('cc'), 'copy@example.com')
  assert.equal(edited.get('su'), 'ECN #42')
  assert.ok(edited.get('body').startsWith(mail.draft.body))
})

test('IPQC drafts use issuer and purpose and allow manually supplying a missing sheet link', () => {
  const mail = mailSetup({
    ecn_number: 'ECN-0600', ecn_title: 'ECN-0600', product_name: 'Product',
    extra_fields: { issuer: 'Someone', purpose: 'Example purpose' },
  }, computed, reactive, ref)
  assert.equal(mail.draft.subject, '[ECN-0600] Product')
  assert.ok(mail.draft.body.includes('Someone'))
  assert.ok(mail.draft.body.includes('Example purpose'))
  assert.equal(mail.draft.link, '')
  mail.draft.link = 'javascript:alert(1)'
  assert.equal(mail.validationError.value, 'ecn.mail.invalidLink')
  mail.draft.link = 'https://docs.google.com/spreadsheets/d/example'
  assert.ok(new URL(mail.composeUrl.value).searchParams.get('body').endsWith(mail.draft.link))
  mail.draft.cc = 'bad address'
  assert.equal(mail.validationError.value, 'ecn.mail.invalidAddress')
  mail.draft.to = ''
  assert.equal(mail.validationError.value, 'ecn.mail.required')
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
