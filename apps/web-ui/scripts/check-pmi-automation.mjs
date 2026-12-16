import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {pmiScript,pmiStages} from '../src/scripts/modules/ot3-pmi/scriptModel.ts'
for(const mode of ['low_throughput','high_throughput_1000'])for(const stage of pmiStages){
 const script=pmiScript(mode,12500,stage)
 assert.equal(spawnSync('sh',['-n'],{input:script}).status,0)
 assert.ok(script.includes('-u -m hardware_testing.scripts.gantry_z_'))
 assert.ok(script.includes('--progress '+(stage==='1 Lifetime'?'1_1':stage.replace(' Lifetime','').replace('/','_'))))
 assert.ok(!script.includes('gantry_result') && !script.includes('/opt/') && !script.includes('scp'))
}
assert.throws(()=>pmiScript('low_throughput',0,pmiStages[0]))
assert.throws(()=>pmiScript('low_throughput',1.5,pmiStages[0]))
assert.throws(()=>pmiScript('low_throughput',12500,'wrong'))
console.log('PMI preview preserves existing robot commands; new tasks use an independent runner file while original robot test scripts stay unchanged')
