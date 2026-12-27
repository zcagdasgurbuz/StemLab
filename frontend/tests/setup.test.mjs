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

test('separation distinguishes first inference from completed chunks',()=>{
  const label=runInNewContext(stripTypeScriptTypes(source)+'\nseparationLabel',{})
  assert.match(label(0,260),/First chunk of 260/)
  assert.match(label(1,260),/1\/260 chunks/)
  assert.match(label(259,260),/^99%/)
  assert.match(label(260,260),/Finalizing/)
})

const hint=runInNewContext(stripTypeScriptTypes(source)+'\ndeviceHint',{})

test('Mega 53 explains DirectML speed and only recommends available devices',()=>{
  const mega={id:'mvsep-mega-53',devices:['dml','cpu']}
  assert.match(hint(mega,'dml',false),/Try CPU/)
  assert.doesNotMatch(hint(mega,'cpu',false),/Try DirectML/)
  assert.match(hint(mega,'dml',true),/Setup/)
  mega.devices.unshift('cuda')
  assert.match(hint(mega,'dml',true),/Choose GPU · CUDA/)
  assert.match(hint(mega,'cuda',true),/ONNX CUDA/)
})

test('Browse devices and built-in processing have distinct guidance',()=>{
  const m={devices:['torch-cpu','torch-gpu']}
  assert.match(hint(m,'torch-gpu',true),/PyTorch CUDA/)
  const mdx={architecture:'MDX-Net',devices:['torch-cpu']}
  assert.match(hint(mdx,'torch-cpu',true),/ONNX CUDA.*Setup/)
  assert.match(hint(mdx,'torch-cpu',false),/CPU without/)
  mdx.devices.unshift('cuda')
  assert.match(hint(mdx,'torch-cpu',true),/GPU .* CUDA/)
  assert.match(hint(mdx,'cuda',true),/ONNX CUDA/)
  assert.match(hint(m,'local',false),/without a model download/)
  assert.match(hint(m,'',false),/Setup/)
  assert.equal(hint(undefined,'',false),'')
})
