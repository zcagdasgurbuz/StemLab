import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../tablature.ts',import.meta.url),'utf8'))
const {arrangeTab,tunings}=runInNewContext(code+'\n;({arrangeTab,tunings})')

test('open strings, simultaneous attacks, drum filtering and repeated notes',()=>{
  const input=['E2','A2','D3','G3','B3','E4'].map(name=>[.025,1,name])
  input.push([0,1,'C2','drums',36],[.51,1,'E4'],[.51,1,'E4'],[1,2,'C1'])
  const {score,omitted}=arrangeTab(input,[0],120,4,4,tunings.Standard,0)
  assert.equal(omitted,2)
  assert.equal(score.notes.length,7)
  assert.equal(new Set(score.notes.slice(0,6).map(n=>n.string)).size,6)
  assert.ok(score.notes.every(n=>n.fret===0))
  const e=score.notes.find(n=>n.midi===64)
  assert.equal(e.time,.025)
  assert.equal(e.end,4)
})

test('capo, pickup, silence and alternate tuning preserve sounding pitch',()=>{
  const {score,count}=arrangeTab([[.2,1,'E2'],[6.01,7,'Bb3']],[2],120,4,4,tunings['Drop D'],2)
  assert.equal(count,4)
  assert.equal(score.notes[0].fret,0)
  assert.equal(score.notes[1].tick,48)
  assert.equal(score.notes[1].midi,58)
  for(const n of score.notes)assert.equal(score.tuning[n.string-1]+n.fret+score.capo,n.midi)
})

test('timing uses measured beats, including early attacks and irregular bar lengths',()=>{
  const {score,count}=arrangeTab([[2.42,2.7,'E4'],[3.64,3.8,'F#4'],[4.55,5,'G4']],
    [2.44,4.56],120,4,4,tunings.Standard,0,[2.44,3,3.65,4,4.56])
  assert.equal(count,2)
  assert.equal(score.notes.map(n=>n.tick).join(), '0,8,16')
  assert.equal(score.notes[1].time,3.64)
})
