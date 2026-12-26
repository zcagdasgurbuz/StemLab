import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=['tablature','score','analysis'].map(name=>
  readFileSync(new URL('../'+name+'.ts',import.meta.url),'utf8')).join('\n')
const {scoreSources,scoreTiming,buildScore,tunings,bassTunings}=runInNewContext(
  stripTypeScriptTypes(code)+'\n;({scoreSources,scoreTiming,buildScore,tunings,bassTunings})')

test('analyzed descendants take priority and mixed sources split by detected instrument',()=>{
  const tracks=[{id:'a',name:'Song'},{id:'b',group:'a',name:'Stem'},{id:'c',group:'b',name:'Vocals'}]
  const parts=scoreSources(tracks,{
    a:{result:{notes:[[0,.2,'G3','electric_bass'],[1,2,'A4','acoustic_piano']]}},
    c:{result:{notes:[[2,3,'B3']]}}
  })
  assert.equal(parts.map(p=>p.id).join(),'a,b,c')
  assert.equal(parts[0].parts.map(p=>p.instrument).join(),'electric_bass,acoustic_piano')
  assert.equal(parts[1].parts.length,0)
  assert.equal(parts[2].parts[0].instrument,'voice')
  assert.equal(parts.filter(p=>p.checked).map(p=>p.id).join(),'c')
})

test('explicit selection still avoids doubling selected descendants',()=>{
  const tracks=[{id:'mix',name:'Mix'},{id:'g',group:'mix',name:'Guitar'},{id:'v',group:'mix',name:'Voice'}]
  const map=Object.fromEntries(tracks.map(t=>[t.id,{result:{notes:[[0,.2,'G3']]}}]))
  const checked=ids=>scoreSources(tracks,map,new Set(ids)).filter(t=>t.checked).map(t=>t.id).join()
  assert.equal(checked([]),'g,v')
  assert.equal(checked(['mix','g']),'g')
  assert.equal(checked(['g','v']),'g,v')
})

test('an early pickup shifts all tracks by the same full bar, including percussion',()=>{
  const parts=[
    {name:'Lead',instrument:'voice',notes:[[.25,.5,'A3'],[2,4,'A3']],capo:0},
    {name:'Bass',instrument:'electric_bass',notes:[[2,2.5,'E1']],tuning:bassTunings.Standard,capo:0},
    {name:'Rhythm',instrument:'acoustic_guitar',notes:[[2,3,'E2']],tuning:tunings['Drop D'],capo:2},
    {name:'Kit',instrument:'drums',notes:[[2,2.1,'Kick','drums',36],[2,2.1,'Hat','drums',42]],capo:0}
  ]
  const {score,omitted}=buildScore(parts,scoreTiming({result:{bpm:100,downbeats:[0,2.4]},overrides:{bpm:120,offset:2}}))
  assert.equal(omitted,0)
  assert.equal(score.parts[0].notes[0].tick,2)
  assert.equal(score.parts[0].notes[1].tick,16)
  assert.equal(score.parts[1].notes[0].tick,16)
  assert.equal(score.parts[2].notes[0].tick,16)
  assert.equal(score.parts[2].notes[0].fret,0)
  assert.equal(score.parts[3].notes.map(n=>n.tick).join(),'16,16')
  assert.equal(score.parts[3].notes.map(n=>n.fret).join(),'42,36')
})

test('notation keeps simultaneous pitches and sustains with distinct slots',()=>{
  const {score}=buildScore([{instrument:'acoustic_piano',name:'Keys',notes:[
    [0,2,'C4'],[.25,1,'E4'],[.25,1.5,'G4'],[1,2,'E4']
  ]}],scoreTiming({overrides:{},result:{}}))
  const notes=score.parts[0].notes
  assert.equal(notes.length,4)
  assert.equal(new Set(notes.slice(0,3).map(n=>n.string)).size,3)
  assert.equal(notes[0].end,16)
  assert.equal(score.tempo,120)
})

test('automatic timing covers the audio tail and uses harmonica playback when selected',()=>{
  const timing=scoreTiming({overrides:{},result:{bpm:120,downbeats:[1,3,5],beats:[1,1.5,2,2.5,3,3.5,4,4.5,5]}})
  const input={instrument:'harmonica',name:'Other',notes:[[3,3.5,'G4']]}
  const {score}=buildScore([input],timing,9)
  assert.equal(score.barTimes.join(),'1,3,5,7,9')
  assert.equal(score.parts[0].program,22)
  assert.ok(score.parts[0].tuning.every(base=>base>=35))
  const note=score.parts[0].notes[0]
  assert.equal(score.parts[0].tuning[note.string-1]+note.fret,67)
  assert.equal(score.parts[0].notes[0].tick,16)
  assert.equal(buildScore([input],scoreTiming({overrides:{bpm:110},result:{}}),9).score.barTimes,undefined)
})

test('an assigned instrument overrides a single estimate and preserves mixed parts',()=>{
  const tracks=[{id:'a',name:'Other',instrument:'harmonica'}]
  const notes=[[0,1,'G4','distorted_electric_guitar']]
  const parts=()=>scoreSources(tracks,{a:{result:{notes}}})[0].parts
  assert.equal(parts()[0].instrument,'harmonica')
  notes.push([1,2,'D4','voice'])
  assert.equal(parts().map(p=>p.instrument).join(),'distorted_electric_guitar,voice')
  notes.pop()
  tracks[0].instrument=''
  assert.equal(parts()[0].instrument,'distorted_electric_guitar')
})

test('half-step-down bass presets preserve sounding pitches and low open strings',()=>{
  for(const [preset,expected] of [['Half step down',[42,37,32,27]],['5-string half step down',[42,37,32,27,22]]]){
    const tuning=bassTunings[preset],low=expected.at(-1)
    assert.deepEqual(Array.from(tuning),expected)
    for(const instrument of ['electric_bass','acoustic_bass']){
      const notes=[[0,.25,'','bass',low],[.5,.75,'','bass',low+1]]
      const {score,omitted}=buildScore([{instrument,name:'Bass',notes,tuning,capo:0}],scoreTiming({result:{bpm:120},overrides:{}}))
      assert.equal(omitted,0)
      assert.deepEqual(Array.from(score.parts[0].notes,n=>[n.string,n.fret,n.midi]),[[expected.length,0,low],[expected.length,1,low+1]])
    }
  }
})
