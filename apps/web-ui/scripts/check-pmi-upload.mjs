import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import ts from 'typescript'
import {computed, ref, watch, nextTick} from 'vue'
import {pmiNextStage,pmiScheduleEnd} from '../src/scripts/modules/ot3-pmi/scriptModel.ts'
import {agingOperationsZh, agingOperationsEn} from '../src/i18n/locales/agingOperations.ts'
const view=readFileSync(new URL('../src/views/production_modules/Ot3PmiUploadView.vue',import.meta.url),'utf8')
const script=view.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1]
const parsed=ts.createSourceFile('upload.ts',script,ts.ScriptTarget.Latest,true,ts.ScriptKind.TS)
const printer=ts.createPrinter()
const source=parsed.statements.filter(s=>!ts.isImportDeclaration(s)).map(s=>printer.printNode(ts.EmitHint.Unspecified,s,parsed)).join('\n')
const body=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.None}}).outputText
const requests=[]
const target={name:'RL1',sheet_id:1001,targets:[{title:'1/4-RL1-low_throughput',stage:'1/4 Lifetime',mode:'low_throughput'}]}
const bindings={computed,ref,watch,pmiNextStage,pmiScheduleEnd,agingOperationsZh,agingOperationsEn,onMounted(){},onUnmounted(){},FormData,
 useRoute:()=>({query:{}}),
 usePmiSource:(loadReport)=>{assert.equal(loadReport,false);return {source:ref('test-source'),c:ref({failed:'failed'}),locale:ref('zh-CN')}},
 pmiApi:{uploadTargets:async()=>({data:{devices:[target],stages:['1/4 Lifetime'],spreadsheet_id:'test-source'}}),
 uploads:async()=>({data:[]}),upload:async form=>requests.push(form),remoteUpload:async request=>requests.push(request)},
}
const state=new Function(...Object.keys(bindings),`${body};return {file,remotePath,files,ip,upload,selectedTarget,completedAt,nextMode,nextStage,nextEnd}`)(...Object.values(bindings))
await nextTick();await nextTick()
assert.equal(state.selectedTarget.value.title,'1/4-RL1-low_throughput')
state.completedAt.value='2026-12-08T12:00:00'
assert.equal(state.nextStage.value,'1/2 Lifetime')
assert.equal(state.nextMode.value,'')
assert.equal(state.nextEnd.value,'')
state.nextMode.value='low_throughput'
assert.equal(state.nextEnd.value,'2026-12-15 09:36:00')
state.file.value=new File(['Robot Name,RL1'],'data.csv',{type:'text/csv'})
await state.upload()
assert.equal(requests.length,1)
assert.equal(requests[0].get('sheet_id'),'1001')
assert.equal(requests[0].has('expected'),false)
assert.equal(requests[0].get('completed_at'),'2026-12-08T12:00:00+08:00')
assert.equal(requests[0].get('next_mode'),'low_throughput')
state.nextMode.value='high_throughput_1000'
assert.equal(state.nextEnd.value,'2026-12-14 03:07:12')
state.file.value=undefined
state.ip.value='192.168.6.244'
await nextTick()
state.files.value=[{path:'run/data.csv',size:10,modified_at:1}]
state.remotePath.value='run/data.csv'
await state.upload()
assert.equal(requests.length,2)
assert.equal(requests[1].path,'run/data.csv')
assert.equal(requests[1].stage,'1/4 Lifetime')
assert.equal(requests[1].completed_at,'2026-12-08T12:00:00+08:00')
assert.equal(requests[1].next_mode,'high_throughput_1000')
assert.equal(pmiNextStage('1 Lifetime'),undefined)
assert.equal(pmiNextStage('unknown'),undefined)
state.completedAt.value=''
await state.upload()
assert.equal(requests[2].completed_at,undefined)
assert.equal(requests[2].next_mode,undefined)
state.completedAt.value='2026-12-08T12:00:00'
state.nextMode.value=''
assert.equal(state.nextEnd.value,'')
await state.upload()
assert.equal(requests[3].completed_at,undefined)
assert.equal(requests[3].next_mode,undefined)
state.file.value=new File(['Robot Name,RL1'],'data.csv',{type:'text/csv'})
await state.upload()
assert.equal(requests[4].has('completed_at'),false)
assert.equal(requests[4].has('next_mode'),false)
assert.match(view, /<el-select v-model="nextMode" clearable/)

assert.ok(!view.includes('o.preview') && !view.includes('pmiApi.review') && !view.includes('pmiApi.remoteReview'))
console.log('PMI upload: local and remote files submit directly to matching targets without a preview or target-cycle requirement')
