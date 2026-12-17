import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'
import { sortDownloadEntries, reconcileDownloadSelection } from '../src/scripts/modules/aging-validation/downloadSelection.ts'

const entry = (name, modified_at = 0) => ({ name, path: `/data/test/${name}`, is_dir: true, size: 0, modified_at })
const older = entry('run-26-11-25-01-19-51', 9999)
const newer = entry('run-26-12-02-01-19-51', 1)
const newest = entry('run-26-12-02-02-19-51', 0)
const source = [older, newer, newest]
assert.deepEqual(sortDownloadEntries(source), [newest, newer, older])
assert.deepEqual(source, [older, newer, newest])
assert.deepEqual(reconcileDownloadSelection(sortDownloadEntries(source), [older.path]), [older.path])
assert.deepEqual(reconcileDownloadSelection([newer], [older.path]), [newer.path])
assert.deepEqual(reconcileDownloadSelection([], []), [])
assert.deepEqual(sortDownloadEntries([entry('2026-11-25'), entry('2026-12-02')]).map(e => e.name), ['2026-12-02', '2026-11-25'])

// Exercise the real view handlers without opening SSH connections or downloading files.
const view = readFileSync(new URL('../src/views/production_modules/OT3DataDownloadView.vue', import.meta.url), 'utf8')
const script = view.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1]
const parsed = ts.createSourceFile('view.ts', script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const printer = ts.createPrinter()
const body = parsed.statements.filter(s => !ts.isImportDeclaration(s)).map(s => printer.printNode(ts.EmitHint.Unspecified, s, parsed)).join('\n')
const compiled = ts.transpileModule(body, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText
const calls = [], notices = []
const api = {
  listFiles: async () => ({ data: { entries: source } }),
  downloadFileToServer: async (...args) => { calls.push(args); return { data: { data: { local_path: args[1] } } } },
}
const scope = {
  useRoute: () => ({ query: {} }),
  ref: value => ({ value }), computed: get => ({ get value() { return get() } }), onMounted: () => {},
  useAppLocale: () => ({ locale: { value: 'en-US' }, t: key => key }),
  ElMessage: { warning: message => notices.push(message), success: () => {} }, agingOt3Api: api,
  sortDownloadEntries, reconcileDownloadSelection, localStorage: { setItem() {} },
}
const state = new Function(...Object.keys(scope), `${compiled}; return { createFolder, folders, selectedIp, inspectFolder, downloadFolder, downloadSelected, clearResults, handleFolderPathChange }`)(...Object.values(scope))
state.selectedIp.value = '192.168.6.66'
const folder = state.createFolder('/data/test', 'device66')
state.folders.value = [folder]
await state.inspectFolder(folder)
assert.deepEqual(folder.selectedPaths, [newest.path])
folder.selectedPaths = [older.path, newer.path]
await state.inspectFolder(folder)
assert.deepEqual(folder.selectedPaths, [older.path, newer.path])
await state.downloadSelected()
assert.deepEqual(calls.map(c => c[1]), [older.path, newer.path])
assert.ok(calls.every(c => c[0] === '192.168.6.66' && c[2] === 'device66'))
folder.selectedPaths = []
await state.downloadSelected()
assert.equal(calls.length, 2, 'An explicit empty selection must not download latest data')

folder.selectedPaths = [older.path, newer.path]
api.downloadFileToServer = async (...args) => { calls.push(args); if (args[1] === older.path) throw new Error('SSH failed'); return { data: {} } }
await state.downloadFolder(folder)
assert.equal(calls.length, 4, 'A failed older entry must not prevent remaining downloads')
assert.match(folder.error, /SSH failed/)
assert.equal(folder.downloading, false)

let resolve
api.listFiles = () => new Promise(done => { resolve = done })
const pending = state.inspectFolder(folder)
state.selectedIp.value = '192.168.6.67'
state.clearResults()
resolve({ data: { entries: source } })
await pending
assert.deepEqual(folder.entries, [], 'A response from the previous robot must be ignored')
assert.equal(folder.loading, false)
folder.path = '/data/other'
state.handleFolderPathChange(folder)
assert.deepEqual(folder.selectedPaths, [])
console.log('Historical downloads: dates/runs, multi-select, preserved selections, partial failure and stale robot responses verified')
