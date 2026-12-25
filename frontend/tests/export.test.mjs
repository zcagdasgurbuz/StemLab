import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../actions.ts',import.meta.url),'utf8'))
function fixture(){
  const parents=[-1,0,1,1,0,-1]
  const tracks=parents.map((_,id)=>({id,frames:100}))
  const mix=tracks.map(({id})=>({mute:id<2,solo:false,gain:0}))
  const selection=new Set([0,1,2])
  const resolve=runInNewContext(code+'\nexportIndices',{parents,session:{tracks},mix,selection})
  return {mix,selection,indices:(scope,whole=false)=>Array.from(resolve(scope,whole))}
}

test('overlapping branches are deduplicated and leaves follow mixer order',()=>{
  const {indices,selection}=fixture()
  assert.deepEqual(indices('selected'),[0,1,2])
  assert.deepEqual(indices('all'),[0,1,2,3,4])
  assert.deepEqual(indices('leaves'),[2,3,4])
  selection.clear()
  selection.add(3)
  assert.deepEqual(indices('leaves'),[3])
})

test('audible branches follow global solo state, mute and the gain floor',()=>{
  const {indices,mix}=fixture()
  mix[2].gain=-60
  mix[3].mute=true
  assert.deepEqual(indices('audible'),[4])
  mix[5].solo=true
  assert.deepEqual(indices('audible'),[])
  assert.deepEqual(indices('selected',true),[5])
  assert.deepEqual(indices('leaves'),[2,3,4])
})
