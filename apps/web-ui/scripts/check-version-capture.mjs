import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'
import ts from 'typescript'
import { computed, reactive, ref } from 'vue'
import { buildVersionCsv } from '../src/scripts/modules/version_modules/csv.ts'
import { displayTestVersion, shortCommitId } from '../src/scripts/modules/version_modules/testVersion.ts'

const component = fs.readFileSync(new URL('../src/views/version_modules/TestVersionsView.vue', import.meta.url), 'utf8')
const source = component.split('<script setup lang="ts">')[1].split('</script>')[0]
const setup = source.slice(source.indexOf('type ActiveTab'))
const script = ts.transpileModule(setup, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
const helper = fs.readFileSync(new URL('../src/scripts/modules/version_modules/capture.ts', import.meta.url), 'utf8')
const captureScript = ts.transpileModule(helper.replace(/^import .*$/gm, '').replaceAll('export async', 'async'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
const instantiate = new Function('dependencies', `
  const { computed, reactive, ref, onMounted, useRobotScanStore, useAuthStore, useAppLocale,
    robotApi, duroApi, ElMessage, ElMessageBox, sessionStorage, displayTestVersion, shortCommitId } = dependencies
  const i18n = { global: useAppLocale() }
  ${captureScript}
  ${script}
  return { addForm, addDialogVisible, addDialogError, canCaptureVersion, captureAddVersion,
    openAddVersionDialog, onAddProductChange, onAddParentChange, captureTestOptions, inferProductType, barcodeRows, duroCatalog,
    comparisonRules, testRecords, comparisonRowsForRule, referenceChildren, copyComparisonRule, dashboard, testSearch,
    openComparisonDialog, comparisonDialogGroups, selectedTestKeyByRecord,
    openRuleDialog, ruleForm, ruleTestOptions, saveComparisonRule, onRuleDuroProductChange, canSaveRule,
    addManualTest, numberedTest, canAddManualTest,
    expandedTreeKeys, versionTreeData, setTreeExpanded, toggleDuroComparison, loadDuro }
`)

const testName = '1. CURRENT & SPEED TEST'
const product = { key: 'pipette_single_channel', test_names: [testName] }
const group = {
  product_id: 'single', parent_id: 'parent', product_name: 'P50 SINGLE GEN3',
  product_cpn: '999-00186', parent_name: 'PIPETTE GEN 3 SINGLE SOFTWARE/FIRMWARE TOUCHPOINTS',
  children: [{ id: 'child', name: 'CURRENT & SPEED TEST', path: [], firmware_version: '72', comparison_enabled: true }],
}

function comparisonRule(target = product) {
  return {
    product_type: target.key, duro_product_id: group.product_id, duro_parent_id: group.parent_id,
    test_names: [...target.test_names], fields: ['firmware'],
  }
}

async function form(captureVersion, prompt, completeVersionBarcode, overrides = {}) {
  const page = instantiate({
    displayTestVersion, shortCommitId,
    computed, reactive, ref, onMounted: () => {}, ElMessage: { success: () => {} },
    useAuthStore: () => ({ user: { display_name: 'Alice' } }),
    useRobotScanStore: () => ({
      scanResult: { online_robots: [{ ip: '192.168.6.1', port: 31952 }] },
      loadFromCache() {}, async loadCachedScan() {},
    }),
    useAppLocale: () => ({ t: key => key }),
    duroApi: { versionCatalog: async () => ({ data: { groups: [structuredClone(group)] } }) },
    ...overrides,
    ElMessageBox: { prompt, alert: async () => {}, ...overrides.ElMessageBox },
    robotApi: {
      captureVersion, completeVersionBarcode,
      getVersionProducts: async () => ({ data: { products: [product] } }),
      getVersionComparisonRules: async () => ({ data: { rules: [comparisonRule()] } }),
      ...overrides.robotApi,
    },
  })
  await page.openAddVersionDialog()
  page.addForm.productId = group.product_id
  page.onAddProductChange()
  return page
}

test('dashboard follows filtered barcodes, excludes incomplete results and counts each failed test once', async () => {
  const page = await form()
  assert.equal(page.dashboard.value.rate, '—')
  const makeRecord = (barcode, firmware) => ({
    _id: barcode, barcode, product_type: product.key, tests: { test1: {
      test_name: testName, duro_product_id: 'single', duro_parent_id: 'parent',
      instrument: { firmware_version: firmware },
    } },
  })
  const failed = makeRecord('SAMPLE-A', '77')
  const passed = makeRecord('SAMPLE-B', '72')
  passed.alert_count = 2
  page.testRecords.value = [failed, passed, makeRecord('SAMPLE-C', ''), { ...makeRecord('SAMPLE-D', '79'), product_type: 'robot' }]
  assert.deepEqual(page.dashboard.value, {
    total: 4, types: 2, pass: 1, fail: 1, todo: 1, excluded: 1, rate: '50.0%', alerts: 3, affected: 2,
  })
  page.comparisonRules.value.push({ ...page.comparisonRules.value[0], id: 'duplicate' })
  assert.equal(page.dashboard.value.alerts, 3)
  page.testSearch.value = 'sample-a'
  assert.equal(page.dashboard.value.total, 1)
  assert.equal(page.dashboard.value.rate, '0.0%')
  page.testRecords.value[0].alert_count = 1
  page.testRecords.value[0].tests.test1.comparison_status = 'FAIL'
  assert.equal(page.dashboard.value.alerts, 1)
  page.testSearch.value = 'no match'
  assert.equal(page.dashboard.value.total, 0)
  assert.equal(page.dashboard.value.rate, '—')
})

test('a passing retest carries over an older failed result', async () => {
  const page = await form(async payload => {
    const entry = { ...payload, queried_at: 'now', instrument: { firmware_version: '72' } }
    const record = { _id: 'row', barcode: 'P50S123', product_type: product.key, tests: { test1: entry } }
    return { data: { test_key: 'test1', record, previous_test: { ...entry, instrument: { firmware_version: '73' } } } }
  }, undefined, undefined, { robotApi: {
    recordVersionComparison: async (id, payload) => {
      assert.equal(id, 'row')
      assert.deepEqual(payload, { test_key: 'test1', queried_at: 'now', status: 'PASS', previous_failed: true })
      return { data: { alert_count: 1 } }
    },
  } })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(page.dashboard.value.alerts, 1)
  assert.equal(page.dashboard.value.rate, '100.0%')
})

test('product detection ignores digits in part numbers and recognizes Flex variants', async () => {
  assert.ok(!component.includes('v-model="addForm.productType"'))
  const page = await form()
  assert.equal(page.addForm.productType, product.key)
  assert.equal(page.addForm.componentId, 'child')
  for (const [name, expected] of [
    ['P50 8CHANNEL GEN3', 'pipette_8_channels'],
    ['96 CHANNEL LOW VOLUME PIPETTE', 'pipette_96_channels_200ul'],
    ['96 CHANNEL PIPETTE', 'pipette_96_channels_1000ul'],
    ['FLEX GRIPPER', 'gripper'], ['OT3', 'robot'], ['Unknown', null],
  ]) assert.equal(page.inferProductType({ ...group, product_name: name, parent_name: '' }), expected)
})

test('capture lists only configured tests for this product and group, in rule order', async () => {
  const diagnostics = '2. DIAGNOSTICS'
  const shipping = '4. SHIPPING FIRMWARE'
  const target = { ...product, test_names: [testName, diagnostics, shipping] }
  const rules = [
    { ...comparisonRule(), test_names: [shipping] },
    { ...comparisonRule(), test_names: [diagnostics, shipping, 'obsolete'] },
    { ...comparisonRule(), duro_product_id: 'other' },
    { ...comparisonRule(), duro_parent_id: 'another-parent' },
    { ...comparisonRule(), product_type: 'pipette_8_channels' },
  ]
  const page = await form(undefined, undefined, undefined, { duroApi: {
    versionCatalog: async () => ({ data: { groups: [{ ...group, children: [
      ...group.children, { id: 'diag', name: 'PIPETTE - DIAGNOSTICS' }, { id: 'shipping', name: 'SHIPPING FIRMWARE' },
    ] }] } }),
  }, robotApi: {
    getVersionProducts: async () => ({ data: { products: [target] } }),
    getVersionComparisonRules: async () => ({ data: { rules } }),
  } })
  page.addForm.deviceIp = '192.168.6.1'
  assert.deepEqual(page.captureTestOptions.value.map(child => child.id), ['shipping', 'diag'])
  assert.equal(page.addForm.componentId, 'shipping')
  assert.equal(page.canCaptureVersion.value, true)
  page.addForm.componentId = 'child'
  assert.equal(page.canCaptureVersion.value, false)
  page.duroCatalog.value.groups.push({ ...group, parent_id: 'unconfigured' })
  page.addForm.parentId = 'unconfigured'
  page.onAddParentChange()
  assert.deepEqual(page.captureTestOptions.value, [])
  assert.equal(page.addForm.componentId, '')
  assert.equal(page.canCaptureVersion.value, false)
})

test('new rules and captures use enabled Duro IDs even for new and duplicate names', async () => {
  const custom = { id: 'fixture', name: 'NEW FIXTURE', cpn: '710-10000', firmware_version: '71' }
  const other = { ...custom, id: 'second', cpn: '710-10001', firmware_version: '72' }
  const children = [custom, other, { ...custom, id: 'disabled', comparison_enabled: false }]
  const requests = []
  const alerts = []
  const page = await form(async payload => {
    requests.push(payload)
    const entry = { ...payload, instrument: { firmware_version: '72' } }
    return { data: { test_key: 'key', record: { _id: 'doc', barcode: 'P50S1', product_type: product.key, tests: { key: entry } } } }
  }, undefined, undefined, {
    duroApi: { versionCatalog: async () => ({ data: { groups: [{ ...group, children }] } }) },
    robotApi: {
      getVersionComparisonRules: async () => ({ data: { rules: [] } }),
      createVersionComparisonRule: async payload => ({ data: { ...payload, _id: 'new' } }),
    },
    ElMessageBox: { alert: async (message, title) => alerts.push(title) },
  })
  assert.equal(page.captureTestOptions.value.length, 0)
  await page.openRuleDialog()
  Object.assign(page.ruleForm, { productType: product.key, duroProductId: 'single', duroParentId: 'parent', fields: ['firmware'] })
  assert.deepEqual(page.ruleTestOptions.value.map(child => child.id), ['fixture', 'second'])
  page.ruleForm.componentIds = ['second']
  await page.saveComparisonRule()
  const saved = page.comparisonRules.value[0]
  assert.deepEqual(saved.componentIds, ['second'])
  assert.deepEqual(saved.testNames, ['NEW FIXTURE'])
  await page.openRuleDialog(saved)
  assert.deepEqual(page.ruleForm.componentIds, ['second'])
  page.onRuleDuroProductChange()
  assert.equal(page.canSaveRule.value, false)
  await page.copyComparisonRule(saved)
  page.onAddProductChange()
  page.addForm.deviceIp = '192.168.6.1'
  assert.deepEqual(page.captureTestOptions.value.map(child => child.id), ['second'])
  assert.equal(page.referenceChildren.value[0].firmware_version, '72')
  await page.captureAddVersion()
  assert.equal(requests[0].duro_component_id, 'second')
  assert.equal(requests[0].test_name, 'NEW FIXTURE')
  assert.ok(alerts[0].endsWith('PASS'))
  page.duroCatalog.value.groups[0].children[1].comparison_enabled = false
  assert.equal(page.captureTestOptions.value.length, 0)
})

test('manual tests stay ordered with Duro fields, renumber and survive copying and capture', async () => {
  const captures = []
  const page = await form(async payload => {
    captures.push(payload)
    const entry = { ...payload, instrument: { firmware_version: '72' } }
    return { data: { test_key: 'key', record: { _id: 'doc', barcode: 'P50S1', product_type: product.key, tests: { key: entry } } } }
  }, undefined, undefined, {
    robotApi: {
      getVersionComparisonRules: async () => ({ data: { rules: [] } }),
      createVersionComparisonRule: async payload => ({ data: { ...payload, _id: 'created' } }),
    },
  })
  await page.openRuleDialog()
  Object.assign(page.ruleForm, { productType: product.key, duroProductId: 'single', duroParentId: 'parent', fields: ['firmware'] })
  page.ruleForm.manualTest = '  测试 A  '
  page.addManualTest()
  page.ruleForm.componentIds.push('child')
  page.ruleForm.manualTest = '测试 a'
  assert.equal(page.canAddManualTest.value, false)
  page.addManualTest()
  page.ruleForm.manualTest = '测试 B'
  page.addManualTest()
  await page.saveComparisonRule()
  const rule = page.comparisonRules.value[0]
  assert.deepEqual(rule.testNames, ['测试 A', 'CURRENT & SPEED TEST', '测试 B'])
  assert.deepEqual(rule.testNames.map((name, index) => page.numberedTest(name, index, rule.componentIds[index])),
    ['1. 测试 A', '2. CURRENT & SPEED TEST', '3. 测试 B'])
  assert.equal(page.numberedTest('5. Previous test', 1), '2. Previous test')
  await page.copyComparisonRule(rule)
  await page.openRuleDialog(page.comparisonRules.value[0])
  assert.deepEqual(page.ruleForm.componentIds, ['manual:测试 A', 'child', 'manual:测试 B'])
  page.ruleForm.componentIds.splice(1, 1)
  assert.deepEqual(page.ruleTestOptions.value.filter(child => page.ruleForm.componentIds.includes(child.id))
    .map((child, index) => page.numberedTest(child.name, index, child.id)), ['1. 测试 A', '2. 测试 B'])
  page.onAddProductChange()
  assert.deepEqual(page.captureTestOptions.value.map(child => child.name), rule.testNames)
  page.addForm.componentId = 'manual:测试 B'
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(captures[0].test_name, '测试 B')
  assert.equal(captures[0].duro_component_id, 'manual:测试 B')
  assert.equal(page.barcodeRows.value[0].testOptions[0].label, '3. 测试 B')
  const row = page.comparisonRowsForRule(page.testRecords.value[0], rule)[2]
  assert.equal(row.status, 'TODO')
  assert.equal(row.target.firmware, '—')
})

test('manual IP, signature and scope survive retry and update the saved row immediately', async () => {
  const calls = []
  const page = await form(async payload => {
    calls.push(payload)
    if (calls.length === 1) throw new Error('offline')
    const record = { _id: 'record', barcode: 'P50S123', ...payload, tests: { test1: {
      ...payload, instrument: { firmware_version: '72' }, robot: { fw_version: '69' },
    } } }
    return { data: { record, test_key: 'test1' } }
  })
  const state = page.addForm
  assert.equal(state.queriedBy, 'Alice')
  state.deviceIp = '192.168.6.1'
  assert.equal(page.canCaptureVersion.value, true)
  await page.captureAddVersion()
  assert.equal(calls[0].port, 31952)
  assert.equal(page.addDialogError.value, 'offline')
  assert.equal(page.addDialogVisible.value, true)
  state.manual = true
  for (const ip of ['', '192.168.6.999', '192.168.06.1']) {
    state.manualIp = ip
    assert.equal(page.canCaptureVersion.value, false)
  }
  state.manualIp = ' 192.168.6.20 '
  state.queriedBy = ' '
  assert.equal(page.canCaptureVersion.value, false)
  state.queriedBy = ' Bob '
  await Promise.all([page.captureAddVersion(), page.captureAddVersion()])
  assert.equal(calls.length, 2)
  assert.deepEqual(calls[1], {
    ip: '192.168.6.20', port: 31950, queried_by: 'Bob', product_type: product.key,
    test_name: testName, duro_product_id: 'single', duro_parent_id: 'parent',
  })
  assert.equal(page.addDialogVisible.value, false)
  assert.equal(page.barcodeRows.value[0].queriedBy, 'Bob')
  assert.equal(page.barcodeRows.value[0].firmware, '72')
})

for (const [firmware, status, type] of [['72', 'PASS', 'success'], ['N/A', 'PASS', 'success'], ['73', 'FAIL', 'error'], ['', 'TODO', 'warning']]) {
  test(`capture alert shows ${status} for firmware "${firmware}" despite an unrelated pending test`, async () => {
    const alerts = []
    const page = await form(async payload => {
      const entry = { ...payload, instrument: { firmware_version: firmware } }
      const record = { _id: 'row', barcode: 'P50S123', product_type: product.key, tests: { test1: entry } }
      return { data: { test_key: 'test1', test: entry, record } }
    }, undefined, undefined, { ElMessageBox: {
      alert: async (message, title, options) => alerts.push({ message, title, options }),
    } })
    page.comparisonRules.value[0].testNames.push('2. DIAGNOSTICS')
    page.addForm.deviceIp = '192.168.6.1'
    await page.captureAddVersion()
    assert.equal(page.testRecords.value.length, 1)
    assert.equal(alerts.length, 1)
    assert.equal(alerts[0].title, `versions.testVersions.captureComparison · ${status}`)
    assert.equal(alerts[0].options.type, type)
    assert.ok(alerts[0].message.includes(testName))
    assert.ok(alerts[0].message.includes('P50S123'))
    assert.equal(alerts[0].message.includes('versions.testVersions.stopTest'), status === 'FAIL')
    assert.equal(alerts[0].message.includes('versions.testVersions.comparisonIncomplete'), status === 'TODO')
  })
}

test('Duro references stay within the selected product, parent and single test section', async () => {
  const page = await form()
  const selected = page.duroCatalog.value.groups[0]
  const diagnostics = '2. DIAGNOSTICS'
  const rule = { ...page.comparisonRules.value[0], testNames: [diagnostics], fields: ['test_version', 'app_version', 'firmware'] }
  const entry = { test_name: diagnostics, duro_product_id: 'single', duro_parent_id: 'parent',
    robot: { api_version: '8.8.0' }, instrument: { firmware_version: '67' }, test_commit_id: 'cdbb0a59dc' }
  const record = { product_type: product.key, tests: { test2: entry } }
  const otherSection = { id: 'other', name: 'GEN 3 SINGLE PIPETTE - CURRENT & SPEED TEST',
    description: 'DIAGNOSTICS', test_commit_id: 'aaaaaaaaaa', app_version: '9.1.0', firmware_version: '69' }
  const matching = { id: 'diag', cpn: '710-00033', name: 'GEN 3 SINGLE PIPETTE - DIAGNOSTICS',
    app_version: 'v8.8.0', firmware_version: 'v67', test_commit_id: null }
  selected.children = [otherSection, matching]
  page.duroCatalog.value.groups.unshift(
    { ...selected, product_id: 'oem', children: [{ ...matching, firmware_version: '70' }] },
    { ...selected, parent_id: 'other', children: [{ ...matching, firmware_version: '71' }] },
  )
  const rows = () => page.comparisonRowsForRule(record, rule)
  assert.deepEqual(rows()[0].target, { test_version: '—', app_version: '8.8.0', firmware: '67' })
  assert.equal(rows()[0].status, 'PASS')
  assert.equal(rows()[0].componentId, 'diag')
  assert.equal(rows()[0].statusHint, '')
  matching.test_commit_id = 'cdbb0a59dc'
  assert.equal(rows()[0].status, 'PASS')
  matching.comparison_enabled = false
  assert.equal(rows()[0].status, 'N/A')
  matching.comparison_enabled = true
  selected.children.push({ ...matching, id: 'duplicate' })
  assert.equal(rows()[0].status, 'TODO')
  assert.equal(rows()[0].statusHint, 'versions.testVersions.unmatchedSection')
  assert.equal(rows()[0].target.firmware, '—')
})

test('legacy records with multiple possible Duro products do not use a guessed version', async () => {
  const page = await form()
  const rule = page.comparisonRules.value[0]
  page.comparisonRules.value.push({ ...rule, duroProductId: 'oem' })
  const entry = { test_name: testName, instrument: { firmware_version: '72' } }
  const record = { product_type: product.key, tests: { test1: entry } }
  const row = () => page.comparisonRowsForRule(record, rule)[0]
  assert.equal(row().status, 'TODO')
  assert.equal(row().target.firmware, '—')
  entry.duro_product_id = group.product_id
  entry.duro_parent_id = group.parent_id
  assert.equal(row().status, 'PASS')
})

test('Robot diagnostics and diagnostics finished cannot borrow each other’s references', async () => {
  const page = await form()
  const robotGroup = page.duroCatalog.value.groups[0]
  robotGroup.children = [
    { id: 'fixture', name: 'FIXTURE AUTOMATION Z STAGE SOFTWARE', firmware_version: '55' },
    { id: 'diag', name: 'FLEX ROBOT - DIAGNOSTICS AND SERIAL NUMBER PROGRAMMING TOUCHPOINT', firmware_version: '67' },
  ]
  const testNames = ['2. DIAGNOSTICS & SERIAL NUMBER PROGRAMMING', '3. DIAGNOSTICS FINISHED']
  const rule = { ...page.comparisonRules.value[0], productType: 'robot', testNames }
  const record = { product_type: 'robot', tests: { test3: { test_name: testNames[1], robot: { fw_version: '67' } } } }
  const rows = page.comparisonRowsForRule(record, rule)
  assert.equal(rows[0].target.firmware, '67')
  assert.equal(rows[1].target.firmware, '—')
  assert.equal(rows[1].status, 'TODO')
})

test('display and comparison use exactly the first ten hash characters', async () => {
  const page = await form()
  const rule = page.comparisonRules.value[0]
  rule.fields = ['test_version']
  const child = page.duroCatalog.value.groups[0].children[0]
  child.test_commit_id = 'cdbb0a59dc' + 'a'.repeat(30)
  const entry = { test_name: testName, test_commit_id: 'CDBB0A59DC' + 'b'.repeat(30) }
  const record = { product_type: product.key, tests: { test1: entry } }
  const row = () => page.comparisonRowsForRule(record, rule)[0]
  assert.equal(row().current.test_version, 'CDBB0A59DC')
  assert.equal(row().target.test_version, 'cdbb0a59dc')
  assert.equal(row().status, 'PASS')
  entry.test_commit_id = 'cdbb0a59df' + 'a'.repeat(30)
  assert.equal(row().status, 'FAIL')
  entry.test_commit_id = 'cdbb0a5'
  assert.equal(row().status, 'FAIL')
  entry.test_version = 'version_gcdbb0a59dc1234-dirty'
  assert.equal(displayTestVersion(entry), 'cdbb0a59dc')
  assert.equal(row().status, 'PASS')
  child.test_commit_id = 'cdbb0a5'
  assert.equal(row().status, 'TODO')
  assert.equal(displayTestVersion({ test_version: 'N/A' }), 'N/A')
})

test('OT3 rule, capture, saved history and details show the same seven short test labels', async () => {
  const page = await form(undefined, undefined, undefined, {
    robotApi: { getVersionProducts: async () => ({ data: { products: [{ key: 'robot', test_names: [] }] } }) },
    duroApi: { versionCatalog: async () => ({ data: { groups: [
      { ...group, product_name: 'OT3', parent_name: 'FLEX ROBOT SOFTWARE FIRMWARE TOUCHPOINTS' },
    ] } }) },
  })
  const names = ['Z STAGE SUBASSEMBLY TEST', 'TESTS USING JOGGING SCRIPT', 'GANTRY STRESS TEST',
    'XY BELT CALIBRATION', 'QC PROTOCOL', 'SHIPPING FIRMWARE', 'DIAGNOSTICS & SERIAL NUMBER PROGRAMMING']
  const children = [47, 49, 51, 50, 53, 81, 48].map((number, index) => ({
    id: String(number), cpn: '710-000' + number,
    name: 'FLEX ROBOT - ' + names[index] + (number === 81 ? '' : ' TOUCHPOINT'),
  }))
  const expected = names.map((name, index) => (index + 1) + '. ' + name)
  const rule = { ...page.comparisonRules.value[0], id: 'ot3', productType: 'robot',
    testNames: children.map(child => child.name), componentIds: children.map(child => child.id), fields: ['firmware'] }
  page.duroCatalog.value.groups[0].children = [...children].reverse()
  page.comparisonRules.value = [rule]
  page.onAddProductChange()
  await page.openRuleDialog(rule)
  assert.deepEqual(page.ruleForm.componentIds, rule.componentIds)
  assert.deepEqual(page.captureTestOptions.value.map(test => test.label), expected)
  const saved = { test_name: 'Old name', duro_product_id: group.product_id, duro_parent_id: group.parent_id,
    duro_component_id: '48', robot: { fw_version: '67' } }
  page.testRecords.value = [{ _id: 'row', product_type: 'robot', tests: { saved } }]
  const row = page.barcodeRows.value[0]
  assert.equal(row.testOptions[0].label, expected[6])
  page.openComparisonDialog(row)
  const details = page.comparisonDialogGroups.value[0]
  assert.deepEqual(details.rule.fields, ['firmware'])
  assert.deepEqual(details.rows.map(item => page.numberedTest(item.testName, item.ruleIndex, item.componentId)), expected)
  assert.equal(details.rows[6].current.firmware, '67')
  assert.equal(page.numberedTest('710-00047 · FLEX ROBOT - Z STAGE SUBASSEMBLY TEST TOUCHPOINT', 0), expected[0])
  assert.equal(page.numberedTest('GEN 3 SINGLE PIPETTE - CURRENT & SPEED TEST', 1), '2. CURRENT & SPEED TEST')
  assert.equal(page.numberedTest('GEN3 GRIPPER - QC PROTOCOL', 2), '3. QC PROTOCOL')
  assert.equal(page.numberedTest('Fixture - test A', 3, 'manual:Fixture - test A'), '4. Fixture - test A')
})

test('item details follow the selected group, saved names and original numbering for each rule', async () => {
  const page = await form()
  const selected = page.duroCatalog.value.groups[0]
  selected.children = [
    { id: 'changed', name: 'Renamed in Duro', firmware_version: '72' },
    { id: 'disabled', name: 'Disabled', comparison_enabled: false },
    { id: 'pending', name: 'Same name', firmware_version: '70' },
  ]
  page.duroCatalog.value.groups.push({ ...selected, parent_id: 'other' })
  const rule = {
    ...page.comparisonRules.value[0], id: 'first',
    componentIds: ['manual:Manual test', 'disabled', 'changed', 'pending'],
    testNames: ['Manual test', 'Disabled', 'Saved name', 'Same name'],
  }
  page.comparisonRules.value = [
    { ...rule, id: 'unrelated', duroParentId: 'other', componentIds: ['pending'], testNames: ['Same name'] },
    rule,
    { ...rule, id: 'second', componentIds: ['changed'], testNames: ['Saved name'] },
  ]
  const entry = { test_name: 'Original name', duro_product_id: 'single', duro_parent_id: 'parent',
    duro_component_id: 'changed', instrument: { firmware_version: '72' } }
  page.testRecords.value = [{ _id: 'item', barcode: 'P50S123', product_type: product.key, tests: {
    other: { ...entry, test_name: 'Same name', duro_component_id: 'pending', duro_parent_id: 'other' },
    current: entry,
  } }]
  page.selectedTestKeyByRecord.value.item = 'current'
  page.openComparisonDialog(page.barcodeRows.value[0])
  const labels = () => page.comparisonDialogGroups.value.map(group =>
    group.rows.map(row => page.numberedTest(row.testName, row.ruleIndex)))
  assert.deepEqual(labels(), [['1. Manual test', '2. Disabled', '3. Saved name', '4. Same name'], ['1. Saved name']])
  const rows = page.comparisonDialogGroups.value[0].rows
  assert.equal(rows[1].status, 'N/A')
  assert.equal(rows[2].status, 'PASS')
  assert.equal(rows[3].current.firmware, '—')
  assert.equal(rows[3].status, 'TODO')
  page.selectedTestKeyByRecord.value.item = 'other'
  page.openComparisonDialog(page.barcodeRows.value[0])
  assert.deepEqual(labels(), [['1. Same name']])
  assert.equal(page.barcodeRows.value[0].compareStatus, 'FAIL')
  page.duroCatalog.value = null
  page.openComparisonDialog(page.barcodeRows.value[0])
  assert.deepEqual(labels(), [['1. Same name']])
  assert.equal(page.comparisonDialogGroups.value[0].rows[0].status, 'TODO')
})

test('comparison details use the device short hash when the full commit is unavailable', async () => {
  const page = await form()
  const rule = page.comparisonRules.value[0]
  rule.fields = ['test_version']
  const child = page.duroCatalog.value.groups[0].children[0]
  child.test_commit_id = 'cdbb0a59dc' + 'a'.repeat(30)
  const entry = { test_name: testName, test_version: 'labware_library@3.7.0_4_gcdbb0a59dc-cdbb0a59dc',
    test_commit_id: '', test_commit_hash: 'cdbb0a59dc' }
  const record = { product_type: product.key, tests: { test1: entry } }
  const row = () => page.comparisonRowsForRule(record, rule)[0]
  assert.equal(row().current.test_version, 'cdbb0a59dc')
  assert.equal(row().status, 'PASS')
  delete entry.test_commit_hash
  assert.equal(row().current.test_version, 'cdbb0a59dc')
  assert.equal(row().status, 'PASS')
  child.test_commit_id = 'f'.repeat(40)
  assert.equal(row().status, 'FAIL')
  entry.test_version = 'N/A'
  assert.equal(row().status, 'PASS')
})

test('comparison respects selection, edits, missing firmware and the selected Duro group', async () => {
  const page = await form()
  const groupData = page.duroCatalog.value.groups[0]
  const child = groupData.children[0]
  const rule = { id: 'rule', productType: product.key, duroProductId: 'single', duroParentId: 'parent',
    testNames: [testName], fields: ['firmware', 'test_version'] }
  const entry = { test_name: testName, duro_product_id: 'single', duro_parent_id: 'parent',
    test_commit_id: 'a'.repeat(40), instrument: { firmware_version: '72' } }
  page.comparisonRules.value = [rule]
  page.testRecords.value = [{ _id: 'row', product_type: product.key, tests: { test1: entry } }]
  const status = () => page.barcodeRows.value[0].compareStatus
  child.test_commit_id = 'a'.repeat(10)
  assert.equal(status(), 'PASS')
  child.firmware_version = '73'
  assert.equal(status(), 'FAIL')
  child.comparison_enabled = false
  assert.equal(status(), 'N/A')
  assert.equal(page.referenceChildren.value.length, 0)
  child.comparison_enabled = true
  child.firmware_version = null
  assert.equal(status(), 'PASS')
  page.testRecords.value[0].tests.test1.duro_product_id = 'different-oem'
  assert.equal(status(), 'N/A')
  delete page.testRecords.value[0].tests.test1.duro_product_id
  delete page.testRecords.value[0].tests.test1.duro_parent_id
  child.firmware_version = '72'
  assert.equal(status(), 'PASS')
})

test('CSV handles signed names, quotations, Unicode and formulas', () => {
  assert.equal(buildVersionCsv([['查询人', '版本'], ['A, "B"', '=1+1']]),
    '\uFEFF"查询人","版本"\r\n"A, ""B""","\'=1+1"')
})

test('copy creates an independent rule and ignores repeated clicks during save', async () => {
  const requests = []
  const page = await form(undefined, undefined, undefined, {
    robotApi: {
      getVersionProducts: async () => ({ data: { products: [product] } }),
      createVersionComparisonRule: async payload => {
        requests.push(payload)
        return { data: { ...payload, _id: 'new' } }
      },
    },
  })
  const original = {
    id: 'source', productType: product.key, productName: 'P50', duroProductId: 'single',
    duroProductLabel: 'P50 SINGLE', duroParentId: 'parent', duroParentLabel: 'Versions',
    testNames: [testName], fields: ['firmware', 'app_version'],
  }
  page.comparisonRules.value = [original]
  await Promise.all([page.copyComparisonRule(original), page.copyComparisonRule(original)])
  assert.equal(requests.length, 1)
  assert.equal(page.comparisonRules.value.length, 2)
  const copy = page.comparisonRules.value[0]
  assert.deepEqual(copy, { ...original, id: 'new' })
  copy.fields.pop()
  assert.equal(original.fields.length, 2)
})

test('Duro keeps expanded groups across toggles and reloads, and respects manual collapse', async () => {
  const storage = new Map()
  const catalog = structuredClone(group)
  const options = {
    sessionStorage: {
      getItem: key => storage.get(key),
      setItem: (key, value) => storage.set(key, value),
    },
    duroApi: {
      versionCatalog: async () => ({ data: { groups: [structuredClone(catalog)] } }),
      updateVersionSettings: async payload => {
        catalog.children[0].comparison_enabled = payload.comparison_enabled
        return { data: structuredClone(catalog.children[0]) }
      },
    },
  }
  const reload = () => form(undefined, undefined, undefined, options)
  const page = await reload()
  const parent = page.versionTreeData.value[0]
  page.setTreeExpanded(parent, true)
  for (const enabled of [false, true]) {
    await page.toggleDuroComparison(page.versionTreeData.value[0].children[0], enabled)
    await page.loadDuro(true)
    assert.equal(page.versionTreeData.value[0].children[0].comparison_enabled, enabled)
    assert.deepEqual(page.expandedTreeKeys.value, [parent.key])
  }
  const restored = await reload()
  assert.deepEqual(restored.expandedTreeKeys.value, [parent.key])
  restored.setTreeExpanded(parent, false)
  assert.deepEqual((await reload()).expandedTreeKeys.value, [])
})

test('SSH retry keeps the original request and supports manual barcode completion', async () => {
  const calls = []
  const page = await form(async payload => {
    calls.push(payload)
    if (calls.length === 1) throw { response: { data: { detail: { code: 'robot_http_unavailable' } } } }
    return { data: { requires_barcode: true, capture_id: 'pending' } }
  }, undefined, async (id, barcode) => {
    assert.equal(id, 'pending')
    return { data: { test_key: 'test1', record: { _id: 'row', barcode, tests: {}, product_type: product.key } } }
  }, { ElMessageBox: {
    confirm: async () => { assert.equal(calls.length, 1) },
    prompt: async () => ({ value: 'P50S123' }),
  } })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(calls.length, 2)
  assert.equal(calls[0].use_ssh, undefined)
  assert.deepEqual(calls[1], { ...calls[0], use_ssh: true })
  assert.equal(page.barcodeRows.value[0].barcode, 'P50S123')
})

test('cancelling SSH leaves the form open without retry or save', async () => {
  let calls = 0
  const page = await form(async () => {
    calls++
    throw { response: { data: { detail: { code: 'robot_http_unavailable' } } } }
  }, undefined, undefined, { ElMessageBox: { confirm: async () => { throw 'cancel' } } })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(calls, 1)
  assert.equal(page.addDialogVisible.value, true)
  assert.equal(page.addDialogError.value, '')
  assert.equal(page.testRecords.value.length, 0)
  assert.equal(page.canCaptureVersion.value, true)
})

test('SSH failure is shown once without another confirmation or a save', async () => {
  let confirmations = 0
  const page = await form(async payload => {
    if (payload.use_ssh) throw new Error('SSH connection failed')
    throw { response: { data: { detail: { code: 'robot_http_unavailable' } } } }
  }, undefined, undefined, { ElMessageBox: { confirm: async () => { confirmations++ } } })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(confirmations, 1)
  assert.equal(page.addDialogError.value, 'SSH connection failed')
  assert.equal(page.testRecords.value.length, 0)
  assert.equal(page.canCaptureVersion.value, true)
})

test('saved tests skip N/A readings and dash references without masking mismatches', async () => {
  const page = await form()
  const rule = page.comparisonRules.value[0]
  rule.fields = ['test_version', 'app_version', 'firmware']
  const child = page.duroCatalog.value.groups[0].children[0]
  Object.assign(child, { test_commit_id: '-', app_version: '9.0.0', firmware_version: '—' })
  const entry = { test_name: testName, test_version: 'abcd012345', robot: { api_version: ' n/a ' },
    instrument: { firmware_version: '73' } }
  const record = { _id: 'saved', product_type: product.key, tests: { test1: entry } }
  const original = structuredClone(record)
  page.testRecords.value = [record]
  const status = () => page.barcodeRows.value[0].compareStatus
  assert.equal(status(), 'PASS')
  page.openComparisonDialog(page.barcodeRows.value[0])
  assert.equal(page.comparisonDialogGroups.value[0].rows[0].status, 'PASS')
  assert.deepEqual(record, original)
  child.firmware_version = '72'
  assert.equal(status(), 'FAIL')
  page.testRecords.value[0].tests.test1.instrument.firmware_version = 'N/A'
  assert.equal(status(), 'PASS')
  page.testRecords.value[0].tests.test1.robot.api_version = '9.1.0'
  assert.equal(status(), 'FAIL')
  child.app_version = '-'
  assert.equal(status(), 'PASS')
})

test('Robot firmware skips unavailable nodes', async () => {
  const page = await form()
  page.comparisonRules.value[0].productType = 'robot'
  page.testRecords.value = [{ _id: 'row', product_type: 'robot', tests: { test1: {
    test_name: testName, subsystems: [{ firmware_version: 'N/A' }, { firmware_version: '67' }],
  } } }]
  assert.equal(page.barcodeRows.value[0].firmware, '67')
  page.testRecords.value[0].tests.test1.subsystems.pop()
  assert.equal(page.barcodeRows.value[0].firmware, 'N/A')
  assert.equal(page.barcodeRows.value[0].compareStatus, 'PASS')
})

test('Z Stage prompts for the Robot SN and saves only the typed barcode', async () => {
  const stage = '1. Z STAGE SUBASSEMBLY TEST'
  const robot = { key: 'robot', test_names: [stage] }
  const page = await form(undefined, async (message, title, options) => {
    assert.equal(title, 'versions.testVersions.enterRobotBarcode')
    assert.equal(message, 'versions.testVersions.zStageBarcode')
    assert.equal(options.inputPlaceholder, 'Robot SN')
    assert.equal(options.inputValue, '')
    return { value: ' FLXA2002 ' }
  }, undefined, {
    robotApi: {
      getVersionProducts: async () => ({ data: { products: [robot] } }),
      getVersionComparisonRules: async () => ({ data: { rules: [comparisonRule(robot)] } }),
      captureVersion: async payload => {
        assert.equal(payload.test_name, stage)
        return { data: { requires_barcode: true, barcode_reason: 'z_stage', capture_id: 'pending' } }
      },
      completeVersionBarcode: async (id, barcode) => {
        assert.equal(id, 'pending')
        return { data: { test_key: 'test1', record: { _id: 'row', barcode, tests: {}, product_type: robot.key } } }
      },
    },
    duroApi: { versionCatalog: async () => ({ data: { groups: [
      { ...group, product_name: 'OT3', parent_name: 'FLEX ROBOT SOFTWARE FIRMWARE TOUCHPOINTS',
        children: [{ id: 'stage', name: 'FLEX ROBOT - Z STAGE SUBASSEMBLY TEST TOUCHPOINT' }] },
    ] } }) },
  })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(page.barcodeRows.value[0].barcode, 'FLXA2002')
})

test('missing serial prompts once, preserves the capture and shows the saved barcode', async () => {
  let reads = 0
  const page = await form(async () => {
    reads++
    return { data: { requires_barcode: true, capture_id: 'pending' } }
  }, async (message, title, options) => {
    assert.notEqual(options.inputValidator('N/A'), true)
    assert.notEqual(options.inputValidator(' '), true)
    assert.equal(options.inputValidator('P50S123'), true)
    return { value: ' P50S123 ' }
  }, async (id, barcode) => {
    assert.equal(id, 'pending')
    assert.equal(barcode, 'P50S123')
    return { data: { test_key: 'test1', record: { _id: 'row', barcode, tests: {}, product_type: product.key } } }
  })
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(reads, 1)
  assert.equal(page.barcodeRows.value[0].barcode, 'P50S123')
})

test('cancelling manual barcode entry keeps the form open and does not save', async () => {
  const page = await form(async () => ({ data: { requires_barcode: true, capture_id: 'pending' } }),
    () => Promise.reject('cancel'), () => assert.fail('unexpected save'))
  page.addForm.deviceIp = '192.168.6.1'
  await page.captureAddVersion()
  assert.equal(page.addDialogVisible.value, true)
  assert.equal(page.addDialogError.value, '')
  assert.equal(page.testRecords.value.length, 0)
  assert.equal(page.canCaptureVersion.value, true)
})
