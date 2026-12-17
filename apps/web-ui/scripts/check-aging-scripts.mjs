import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import ts from 'typescript'
import { computed, ref, watch } from 'vue'
import { shellQuote, lifetimeScript, scriptRequestKey } from '../src/scripts/modules/aging-validation/scriptModel.ts'
import { planFor, progressOptions } from '../src/scripts/modules/aging-validation/uploadPlan.ts'
import { automationZh,automationEn } from '../src/i18n/locales/automation.ts'
import {pmiScript,pmiStages} from '../src/scripts/modules/ot3-pmi/scriptModel.ts'
import {pmiAutomationZh,pmiAutomationEn} from '../src/i18n/locales/pmiAutomation.ts'
import { agingScriptsZh, agingScriptsEn } from '../src/i18n/locales/agingScripts.ts'

const value = "SN'$(printf unexpected)"
const quoted = spawnSync('sh', ['-c', `printf '%s' ${shellQuote(value)}`], { encoding: 'utf8' })
assert.equal(quoted.stdout, value)
const command = lifetimeScript({ cycles: 39000, force: 20, slot: 5, height: 145, fast: true }, '1/2 Lifetime')
const syntax = spawnSync('sh', ['-n'], { input: command, encoding: 'utf8' })
assert.equal(syntax.status, 0, syntax.stderr)
assert.match(command, /--mode robot /)
assert.match(command, /--cycles 39000 --force 20 --slot 5 --height 145 --fast/)
assert.match(command, /--progress 1_2 --expected-sn "\$GRIPPER_SN"/)
assert.ok(command.startsWith('nohup python3 -u -m hardware_testing.scripts.gripper_lifetime_test '))
assert.ok(!command.includes('python3 -c') && !command.includes('flock') && !command.includes('printf'))
assert.equal(command.split('\n').length, 1)
assert.ok(command.includes('2>&1 < /dev/null &'))
const runParameters = { cycles: 19500, force: 20, slot: 5, height: 145, fast: false }
assert.equal(lifetimeScript(runParameters, '1/8 Lifetime').includes('--fast'), false)
assert.throws(() => lifetimeScript({ ...runParameters, cycles: 1.5 }, '1/8 Lifetime'))
assert.throws(() => lifetimeScript({ ...runParameters, force: 20.5 }, '1/8 Lifetime'))
assert.throws(() => lifetimeScript({ ...runParameters, height: 145.5 }, '1/8 Lifetime'))
// Exercise the actual editor handlers with mock APIs, without any SSH execution.
const view = readFileSync(new URL('../src/views/production_modules/AgingScriptRunnerView.vue', import.meta.url), 'utf8')
const script = view.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1]
const parsed = ts.createSourceFile('scripts-view.ts', script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const printer = ts.createPrinter()
const source = parsed.statements.filter(s => !ts.isImportDeclaration(s)).map(s => printer.printNode(ts.EmitHint.Unspecified, s, parsed)).join('\n')
const body = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None } }).outputText
const requests = []
const automaticRequests = []
const navigation = []
const scope = {
  computed, ref, watch, automationZh, automationEn, planFor, progressOptions, pmiScript,pmiStages,pmiAutomationZh,pmiAutomationEn,
  useRoute:()=>({query:{}}),
  useRouter:()=>({push:async target=>{navigation.push(target)}}),
  createApiClient: () => ({ post: async (path, payload) => { automaticRequests.push({ path, payload }) } }),
  window: { dispatchEvent() {} }, onMounted() {}, onUnmounted() {},
  useAppLocale: () => ({ locale: ref('zh-CN') }), agingScriptsZh, agingScriptsEn,
  lifetimeScript, scriptRequestKey,
  agingScriptsApi: {
    execute: async payload => { requests.push(payload); return { data: { results: [] } } },
    history: async () => ({ data: [] }),
  },
}
const state = new Function(...Object.keys(scope), `${body}; return { presetId, phase, completedStage, automatic, parameters, runOptions, templateDirty, command, selectedIps, pending, confirmOpen, error, applyPreset, generate, execute, submit }`)(...Object.values(scope))
assert.equal(state.presetId.value, 'lifetime')
assert.match(state.command.value, /--cycles 19500 /)
assert.match(state.command.value, /--progress 1_8 /)
assert.deepEqual(state.selectedIps.value, [])
assert.equal(state.confirmOpen.value, false)
assert.equal(requests.length, 0)
assert.equal(automaticRequests.length, 0)
state.selectedIps.value = ['192.168.6.66']
state.phase.value = '1/4 Lifetime'
assert.equal(state.parameters.value.cycles, 39000)
assert.equal(state.templateDirty.value, false)
assert.match(state.command.value, /--cycles 39000 /)
assert.match(state.command.value, /--progress 1_4 /)
state.execute()
assert.equal(state.confirmOpen.value, true)
assert.equal(requests.length, 0)
assert.equal(automaticRequests.length, 0)
assert.equal(state.pending.value.automaticRun.automatic, false)
state.runOptions.value.mode = 'rig'
state.selectedIps.value = ['192.168.6.67']
await state.submit()
assert.equal(requests.length, 0, 'Standard Gripper presets always use the backend runner')
assert.deepEqual(automaticRequests[0].payload.ips, ['192.168.6.66'])
assert.equal(automaticRequests[0].payload.mode, 'robot', 'Confirmed parameters are frozen')
assert.equal(automaticRequests[0].payload.automatic, false)
state.completedStage.value = '1/8 Lifetime'
state.automatic.value = true
assert.equal(state.parameters.value.cycles, 19500)
assert.equal(state.templateDirty.value, false)
state.execute()
await state.submit()
assert.equal(automaticRequests[1].payload.completed_stage, '1/8 Lifetime')
assert.equal(automaticRequests[1].payload.phase, '1/4 Lifetime')
assert.equal(automaticRequests[1].payload.cycles, 19500)
assert.equal(automaticRequests[1].payload.mode, 'rig')
assert.equal(automaticRequests[1].payload.automatic, true)
state.runOptions.value.force = 20.5
assert.equal(state.templateDirty.value, true)
state.execute()
assert.equal(automaticRequests.length, 2, 'Invalid parameters cannot execute a stale command')
state.runOptions.value.force = 20
assert.equal(state.templateDirty.value, false)
state.presetId.value = ''
state.command.value = 'date'
state.execute()
await Promise.resolve()
assert.equal(requests[0].command, 'date', 'Free commands still use generic SSH execution')
console.log('Gripper presets: concise readonly command, live parameter updates, frozen confirmations and backend runners with either upload choice')
const trackedRequests=[]
const pmiScope={...scope,useRoute:()=>({query:{test_type:'ot3_pmi'}}),pmiApi:{launch:async payload=>{trackedRequests.push(payload);return {data:{results:[]}}}}}
const pmiState=new Function(...Object.keys(pmiScope),`${body}; return {presetId,pmiPhase,pmiCycles,pmiAutomatic,command,selectedIps,confirmOpen,pending,applyPreset,choosePmiPreset,execute,submit}`)(...Object.values(pmiScope))
assert.equal(pmiState.presetId.value,'pmi-low')
assert.equal(pmiState.pmiAutomatic.value,true)
assert.match(pmiState.command.value,/gantry_z_low_throughput --cycles 12500 --progress 1_4/)
assert.equal(trackedRequests.length,0)
pmiState.selectedIps.value=['192.168.6.244']
pmiState.choosePmiPreset('pmi-high');pmiState.pmiAutomatic.value=true;pmiState.applyPreset()
assert.match(pmiState.command.value,/gantry_z_high_throughput --cycles 12500 --progress 1_4/)
pmiState.execute()
assert.equal(pmiState.confirmOpen.value,true)
assert.equal(trackedRequests.length,0)
pmiState.pmiCycles.value=12501
await pmiState.submit()
assert.equal(trackedRequests.length,1)
assert.equal(trackedRequests[0].cycles,12500)
assert.equal(trackedRequests[0].mode,'high_throughput_1000')
assert.equal(trackedRequests[0].automatic,true)
console.log('PMI editor: confirmed run parameters use tracked launch API rather than generic untracked commands')

// Both script families are discoverable from the ordinary scripts entry.
assert.match(view, /class="script-type-switch"/)
assert.match(view, /value="pmi-low"/)
assert.match(view, /value="pmi-high"/)
assert.ok(!view.includes('v-if="isPmi" value="pmi-low"'))
const navScope={...scope,useRoute:()=>({query:{source:'gripper-report',ip:'192.168.6.66',device:'old-device'}})}
const createEditor=(bindings)=>new Function(...Object.keys(bindings),`${body}; return {presetId,command,selectedIps,navigating,applyPreset,execute,error,selectType}`)(...Object.values(bindings))
const ordinary=createEditor(navScope)
ordinary.selectedIps.value=['192.168.6.66']
ordinary.presetId.value='pmi-high'
ordinary.applyPreset()
assert.equal(ordinary.navigating.value,true)
const beforeRequests=requests.length
ordinary.execute()
assert.equal(requests.length,beforeRequests)
await Promise.resolve()
assert.deepEqual(navigation.at(-1),{name:'AgingScriptRunner',query:{test_type:'ot3_pmi',preset:'pmi-high'}})
const highEntry=createEditor({...pmiScope,useRoute:()=>({query:navigation.at(-1).query})})
assert.equal(highEntry.presetId.value,'pmi-high')
assert.match(highEntry.command.value,/gantry_z_high_throughput/)
assert.deepEqual(highEntry.selectedIps.value,[])
const failed=createEditor({...navScope,useRouter:()=>({push:async()=>({type:4})})})
const previousCommand=failed.command.value
failed.presetId.value='pmi-low';failed.applyPreset()
await Promise.resolve()
assert.equal(failed.presetId.value,'lifetime')
assert.equal(failed.command.value,previousCommand)
assert.equal(failed.navigating.value,false)
console.log('Script discovery: both types remain visible; type switching clears unrelated report/IP context, preserves the requested mode, and never executes a command')
