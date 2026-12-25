import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../harmony.ts',import.meta.url),'utf8'))
const {harmonicNotes,hybridChords}=runInNewContext(code+'\n;({harmonicNotes,hybridChords})')
const note=(m,start=0,end=1,part='acoustic_guitar')=>[start,end,'',part,m]
const triad=[note(48),note(52),note(55)]
const render=(raw,notes,mode='detailed')=>JSON.parse(JSON.stringify(hybridChords(raw,notes,[0],2,.5,mode)))

test('arpeggios add extensions without changing the source or counting short passing notes',()=>{
  const raw=[[0,2,'Em7']]
  const notes=[note(40,0,.3),note(47,.25,.55),note(50,.55,.59),note(54,.6,.95),note(55,1,1.35)]
  const before=structuredClone({raw,notes})
  assert.deepEqual(render(raw,notes),[[0,2,'Emadd9']])
  assert.deepEqual(render(raw,notes,'standard'),[[0,2,'Em']])
  assert.deepEqual(render(raw,notes,'original'),raw)
  assert.deepEqual({raw,notes},before)
})

test('recognizes inversions and a separate bass, with simpler display options',()=>{
  assert.deepEqual(render([[0,2,'C']],[note(40),note(48),note(55)]),[[0,2,'C/E']])
  const notes=[...triad,note(47,0,1,'electric_bass')]
  assert.deepEqual(render([[0,2,'C']],notes),[[0,2,'Cmaj7/B']])
  assert.deepEqual(render([[0,2,'C']],notes,'basic'),[[0,2,'C']])
})

test('preserves real changes within a measure and falls back when evidence is sparse',()=>{
  const raw=[[0,1,'C'],[1,2,'Cm']]
  assert.deepEqual(render(raw,[...triad,note(48,1,2),note(51,1,2),note(55,1,2)]),raw)
  assert.deepEqual(render(raw,[note(48)]),raw)
  assert.deepEqual(render(raw,[]),raw)
  assert.deepEqual(render([],triad),[[0,2,'C']])
  assert.deepEqual(render([],[]),[])
})

test('uses nested harmonic tracks without duplicating parents, voices, drums or sibling projects',()=>{
  const tracks=[['mix',null],['group','mix'],['guitar','group'],['drums','mix'],['voice','mix'],['other',null]].map(([id,group])=>({id,group}))
  const map=Object.fromEntries(tracks.map(({id})=>[id,{result:{notes:[note(48,0,1,id)]}}]))
  map.guitar.result.notes=triad
  assert.deepEqual(Array.from(harmonicNotes(map,tracks,'mix')),triad)
  assert.equal(harmonicNotes(map,tracks,'voice').length,0)
  assert.equal(harmonicNotes(map,tracks,'drums').length,0)
})

test('grid gaps and original timing survive at intro, tail and silent measures',()=>{
  const raw=[[0,.5,'F'],[1,3,'C'],[5,5.5,'D']]
  const notes=triad.map(n=>note(n[4],1,2))
  assert.equal(hybridChords(raw,notes,[],5,.5,'detailed'),raw)
  assert.deepEqual(JSON.parse(JSON.stringify(hybridChords(raw,notes,[1,3],5,.5,'detailed'))),raw)
})
