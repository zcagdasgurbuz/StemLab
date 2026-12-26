import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const source=readFileSync(new URL('../models.ts',import.meta.url),'utf8')
const plan=runInNewContext(stripTypeScriptTypes(source)+'\nseparatorPlan',{})
const tools={script:true,powershell:true,uv:true,environment:false,nvidia:false}

test('setup only offers uv after script and PowerShell checks pass',()=>{
  const missing={...tools,uv:false}
  assert.equal(plan({...missing,script:false},8).step,'blocked')
  assert.equal(plan({...missing,powershell:false},8).step,'blocked')
  assert.equal(plan(missing,8).step,'uv')
})

test('CPU installation works without NVIDIA and repair is distinct from first setup',()=>{
  assert.equal(plan(tools,8).step,'install')
  assert.match(plan(tools,8).hint,/8 models/)
  assert.match(plan({...tools,environment:true},8).hint,/repair/)
})
