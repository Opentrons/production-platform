import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'
import { ref, computed } from 'vue'
import { linkedUploadSn, selectOt3UploadGroup } from '../src/scripts/modules/aging-validation/uploadIdentity.ts'
import { makeGroup } from '../src/scripts/modules/aging-validation/uploadQueue.ts'
import { validatePlan } from '../src/scripts/modules/aging-validation/uploadPlan.ts'

assert.equal(linkedUploadSn({ linked_gripper_sn: ' GRP123 ' }), 'GRP123')
for (const linked_gripper_sn of [null, '', 'unknown', 'bad sn']) assert.equal(linkedUploadSn({ linked_gripper_sn }), '')
assert.equal(linkedUploadSn(undefined), '')
const groups = [{ ...makeGroup(), serialNumber: 'OLD', progress: '1/2 Lifetime', nextStartAt: '2026-12-10T10:00' }]
const group = selectOt3UploadGroup(groups, 'NEW')
assert.equal(group.serialNumber, 'NEW', 'The single idle card follows the selected OT3')
assert.equal(groups.length, 1)
assert.equal(group.progress, '1/2 Lifetime')
assert.equal(group.nextStartAt, '2026-12-10T10:00')
group.files = [{ id: 'old-file', status: 'error', jobId: 'old-job', ot3File: { ip: '192.168.6.78' } }]
const other = selectOt3UploadGroup(groups, 'OTHER')
assert.equal(groups.length, 2)
assert.equal(group.serialNumber, 'NEW', 'Existing file targets are preserved on robot switch')
assert.equal(group.files[0].jobId, 'old-job')
assert.equal(other.serialNumber, 'OTHER')
assert.equal(selectOt3UploadGroup(groups, 'NEW'), group, 'Existing matching group is reused')
assert.equal(groups.length, 2)

// Exercise the actual page handlers: explicit robot changes and arbitrary CSV
// selection both fill SN without relying on a filename convention.
const view = readFileSync(new URL('../src/views/production_modules/GripperPmiLifetimeView.vue', import.meta.url), 'utf8')
const source = view.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1]
const ast = ts.createSourceFile('upload.ts', source, ts.ScriptTarget.Latest, true)
const printer = ts.createPrinter()
const selected = ast.statements.filter(s => ts.isFunctionDeclaration(s) && ['matchSelectedOt3Sn', 'selectOt3Device', 'setDirectLife'].includes(s.name.text))
const code = ts.transpileModule(selected.map(s => printer.printNode(ts.EmitHint.Unspecified, s, ast)).join('\n'), { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText
const pageGroups = ref([{ ...makeGroup(), serialNumber: 'GRP001' }])
const resets = [], browsed = []
const scope = { linkedUploadSn, selectOt3UploadGroup, groups: pageGroups,
  ot3Ip: ref('192.168.6.83'), ot3Devices: ref([{ ip: '192.168.6.83', linked_gripper_sn: 'GRP002' }]),
  submitting: ref(false), scanning: ref(false), ot3Loading: ref(false), errorMessage: ref(''),
  browseOt3: path => browsed.push(path), queueId: () => 'queued', resetGroup: g => resets.push(g.serialNumber) }
const handlers = new Function(...Object.keys(scope), `${code};return {selectOt3Device,setDirectLife}`)(...Object.values(scope))
handlers.selectOt3Device()
assert.equal(pageGroups.value[0].serialNumber, 'GRP002')
assert.deepEqual(browsed, [''])
pageGroups.value[0].serialNumber = 'GRP001'
handlers.setDirectLife(pageGroups.value[0], { id:'csv', name:'arbitrary.csv', path:'run/arbitrary.csv', size:10, lastModified:1, identity:null, ot3File:{ip:'192.168.6.83'} })
assert.equal(pageGroups.value[0].serialNumber, 'GRP002')
assert.equal(pageGroups.value[0].files[0].file.name, 'arbitrary.csv')
assert.deepEqual(resets, ['GRP002'])
console.log('Upload identity: selected robot, idle cards, existing file preservation, arbitrary CSVs and unknown SN verified')

// Reproduce the screenshot: one selected file plus a saved idle SN card must
// enable upload, while missing time/SN, duplicate targets and file limits hold.
const issueDeclaration = ast.statements.flatMap(s => ts.isVariableStatement(s) ? [...s.declarationList.declarations] : []).find(d => d.name.getText(ast) === 'issue')
const issueCode = ts.transpileModule(`const issue = ${printer.printNode(ts.EmitHint.Expression, issueDeclaration.initializer, ast)};`, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText
const planned = ref([
  { ...makeGroup(), serialNumber: 'GRP001' },
  { ...makeGroup(), serialNumber: 'GRP002', progress:'1/2 Lifetime', nextStartAt:'2026-12-10T10:00', files:[{testType:'life',status:'queued',file:{size:100}}] },
])
const activeGroups = computed(() => planned.value.filter(g => g.files.length))
const allFiles = computed(() => activeGroups.value.flatMap(g => g.files))
const issueScope = { computed, groups:planned, activeGroups, allFiles, folders:ref([]), validatePlan,
  matchFor: () => ({slots:[{candidates:[],selected:null}]}) }
const issue = new Function(...Object.keys(issueScope), `${issueCode};return issue`)(...Object.values(issueScope))
assert.equal(issue.value,null,'A saved SN card with no selected files must not block another device')
planned.value[0].serialNumber='bad sn'
assert.equal(issue.value,null,'Idle cards are outside this upload plan')
planned.value[1].nextStartAt=''
assert.equal(issue.value,'missingTime')
planned.value[1].nextStartAt='2026-12-10T10:00'
planned.value[1].serialNumber=''
assert.equal(issue.value,'missingSn')
planned.value[1].serialNumber='GRP002'
planned.value[1].files[0].file.size=33*1024*1024
assert.equal(issue.value,'fileTooLarge')
planned.value[1].files=[]
assert.equal(issue.value,'chooseLifeFile')
console.log('Upload readiness: selected CSVs ignore idle cards; required SN/time and file-size checks remain active')
