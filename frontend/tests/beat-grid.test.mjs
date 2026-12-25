import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../analysis.ts',import.meta.url),'utf8'))
const {measureBeats,beatIndex}=runInNewContext(code+'\n;({measureBeats,beatIndex})')

test('detected beat timing stays within one measure and follows tempo changes',()=>{
  const starts=measureBeats(2,4,[1.52,2,2.48,2.97,3.51,4],0.5,4)
  assert.deepEqual(Array.from(starts),[2,2.48,2.97,3.51])
  assert.equal(beatIndex(starts,2.47),0)
  assert.equal(beatIndex(starts,2.48),1)
  assert.equal(beatIndex(starts,3.99),3)
})

test('manual meter and tempo honor a partial final bar',()=>{
  assert.deepEqual(Array.from(measureBeats(1,3,undefined,.5,4)),[1,1.5,2,2.5])
  assert.deepEqual(Array.from(measureBeats(0,1.5,undefined,.25,6)),[0,.25,.5,.75,1,1.25])
  assert.deepEqual(Array.from(measureBeats(3,3.75,undefined,.5,4)),[3,3.5])
})
