import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import ts from 'typescript'
import {ref} from 'vue'
import {sendPendingFiles, makeGroup, queueId} from '../src/scripts/modules/aging-validation/uploadQueue.ts'
import {uploadWithProgress} from '../src/scripts/modules/aging-validation/uploadClient.ts'
import {agingWorkspaceZh} from '../src/i18n/locales/agingWorkspace.ts'
const view=readFileSync(new URL('../src/views/production_modules/GripperPmiLifetimeView.vue', import.meta.url),'utf8')
const script=view.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1]
const parsed=ts.createSourceFile('upload.ts',script,ts.ScriptTarget.Latest,true,ts.ScriptKind.TS)
const printer=ts.createPrinter()
const source=parsed.statements.filter(s=>ts.isFunctionDeclaration(s)&&['submit','reviewLabel','setDirectLife','selectDirectLife','chooseDirectLocal','syncMatches','changeDirectType','resetFile','hasLife'].includes(s.name.text)).map(s=>printer.printNode(ts.EmitHint.Unspecified,s,parsed)).join('\n')
const body=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.None}}).outputText
for (const types of [['life'],['cap','life']]) {
  const group={serialNumber:'GRP123',progress:'1/4 Lifetime',mode:'Fast',nextStartAt:'2026-12-01T10:00',files:types.map(testType=>({id:testType,testType,file:new File(['cycle,gripper\n1,OTHER\n'],`${testType}.csv`),status:'queued',error:'',result:null}))}
  const reviews=[],sent=[];let confirmations=0
  const bindings={groups:ref([group]),syncMatches(){},canSubmit:ref(true),submitting:ref(false),errorMessage:ref(''),activeGroups:ref([group]),allFiles:ref(group.files),c:ref(agingWorkspaceZh),fmt:String,h:(...args)=>args,
    ElMessageBox:{confirm:async()=>{confirmations++}},requestError:error=>String(error),sendPendingFiles,uploadWithProgress,
    gripperPmiLifetimeApi:{reviewUploads:async targets=>{reviews.push(...targets);assert.ok(targets.every(t=>t.test_type!=='life'));return {data:targets.map(t=>({source_sheet:t.test_type,completion:'measurement',occupied:false,review_token:'token'}))}},
    startUpload:async payload=>{sent.push(payload);return {data:{id:payload.testType,status:'success',result:{rows_written:2}}}}},
  }
  const submit=new Function(...Object.keys(bindings),`${body};return submit`)(...Object.values(bindings))
  await submit()
  assert.equal(sent.length,types.length)
  assert.equal(reviews.length,types.length-1)
  assert.equal(confirmations,types.length-1)
  assert.equal(sent.find(p=>p.testType==='life').reviewToken,undefined)
  assert.ok(group.files.every(f=>f.status==='success'))
}
for (const kind of ['cap','force']) {
 const group={...makeGroup(),serialNumber:'GRP123',progress:'1/2 Lifetime',directType:kind,nextStartAt:'',
  files:[{id:kind,directLife:true,testType:kind,file:new File(['a,b\n1,2\n'],'arbitrary.csv'),status:'queued',error:'',result:null}]}
 const sent=[]
 const bindings={groups:ref([group]),syncMatches(){},canSubmit:ref(true),submitting:ref(false),errorMessage:ref(''),activeGroups:ref([group]),allFiles:ref(group.files),c:ref(agingWorkspaceZh),sendPendingFiles,uploadWithProgress,
  gripperPmiLifetimeApi:{reviewUploads:()=>assert.fail('Direct cap / force must not review'),startUpload:async payload=>{sent.push(payload);return {data:{id:kind,status:'success',result:{rows_written:2}}}}}}
 const submit=new Function(...Object.keys(bindings),`${body};return submit`)(...Object.values(bindings))
 await submit()
 assert.equal(sent[0].directLife,true);assert.equal(sent[0].testType,kind);assert.equal(sent[0].nextStartAt,'')
}
console.log('Gripper manual life submits without preview or completion checks; cap/force retain their review flow')

// The visible direct-life controls accept a CSV without a recognized filename.
const device=makeGroup()
assert.equal(device.uploadMode,'life')
const candidates=ref([{id:'server-data',name:'arbitrary-life.csv',path:'run/arbitrary-life.csv',size:10,lastModified:1,identity:null,serverFile:{relative_path:'run/arbitrary-life.csv',size:10,modified_ns:'1'}}])
const scope={queueId,submitting:ref(false),errorMessage:ref(''),candidates,groups:ref([device]),matchFor(){throw new Error('Direct life must not run filename matching')}}
const controls=new Function(...Object.keys(scope),`${body};return {selectDirectLife,chooseDirectLocal,syncMatches,changeDirectType,hasLife}`)(...Object.values(scope))
controls.selectDirectLife(device,'server-data')
controls.syncMatches()
assert.equal(device.files.length,1)
assert.equal(device.files[0].directLife,true)
device.files[0].jobId='previous-life-job'
device.files[0].requestKey='previous-key'
controls.changeDirectType(device,'cap')
assert.equal(device.files[0].testType,'cap')
assert.equal(device.files[0].jobId,undefined)
assert.equal(device.files[0].requestKey,undefined)
assert.equal(controls.hasLife(device),false)
controls.changeDirectType(device,'force')
assert.equal(device.files[0].testType,'force')
assert.equal(controls.hasLife(device),false)
console.log('Direct cap/force: selected type, no preview or dates, and stale job reset verified')
controls.changeDirectType(device,'life')
assert.equal(device.files[0].testType,'life')
await sendPendingFiles([device],async payload=>{
 assert.equal(payload.directLife,true)
 assert.equal(payload.serverFile.relative_path,'run/arbitrary-life.csv')
 return {success:true,data:{rows_written:1}}
},'failed')
const file=new File(['cycle\n1\n'],'another.csv')
controls.chooseDirectLocal(device,{target:{files:[file],value:'another.csv'}})
assert.equal(device.files[0].file.name,'another.csv')
assert.equal(device.files[0].directLife,true)
assert.ok(view.includes('chooseDirectLocal(group, $event)') && view.includes('selectDirectLife(group, $event)'))
console.log('Gripper direct life: default UI mode, arbitrary CSV selection and direct target payload verified')
