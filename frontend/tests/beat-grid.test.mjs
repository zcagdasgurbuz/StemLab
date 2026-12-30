import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../analysis.ts',import.meta.url),'utf8'))
const {measureBeats,beatIndex,trackMusic,notesByBeat,attackEnds,playingAttacks,hasSheet,resolveView}=runInNewContext(code+'\n;({measureBeats,beatIndex,trackMusic,notesByBeat,attackEnds,playingAttacks,hasSheet,resolveView})')

test('notes stay ordered within beats, including sustains, rests and exact boundaries',()=>{
  const notes=[[0,.2,'E4'],[.25,1,'G4'],[1,1.25,'G4'],[2,3,'A4']]
  const slots=notesByBeat(notes,[0,.5,1,1.5],2)
  assert.deepEqual(JSON.parse(JSON.stringify(slots)),[
    [{index:0,held:false},{index:1,held:false}],
    [{index:1,held:true}],
    [{index:2,held:false}],
    []
  ])
})

test('a sustained bass survives several shorter overlapping notes',()=>{
  const notes=[[0,3,'E2'],[.1,.25,'A3'],[.2,.45,'D4'],[2,2.5,'B4']]
  const slots=notesByBeat(notes,[2,2.5],3)
  assert.deepEqual(JSON.parse(JSON.stringify(slots)),[
    [{index:0,held:true},{index:3,held:false}],
    [{index:0,held:true}]
  ])
})

test('a note can carry across a bar into irregular detected beats',()=>{
  const slots=notesByBeat([[1.9,2.53,'C4'],[2.53,2.6,'D4']],[2,2.51,3.04],3.5)
  assert.deepEqual(JSON.parse(JSON.stringify(slots)),[
    [{index:0,held:true}],
    [{index:0,held:true},{index:1,held:false}],
    []
  ])
})

test('project grid replaces stem timing while preserving local musical events',()=>{
  const mix={reference:true,overrides:{meter:'4/4'},result:{bpm:120,offset:.1,beats:[.1,.6],downbeats:[.1,2.1]}}
  const vocal={overrides:{bpm:115,meter:'3/4',offset:.7,key:'E minor'},
    result:{bpm:115.4,beats:[.7],downbeats:[.7],notes:[[.7,1,'E4']],chords:[[1,2,'Em']]}}
  const shared=trackMusic({mix,vocal},'vocal')
  assert.equal(shared.timingId,'mix')
  assert.equal(shared.music.bpm,120)
  assert.equal(shared.music.offset,.1)
  assert.equal(shared.music.meter,'4/4')
  assert.equal(shared.music.beats,mix.result.beats)
  assert.equal(shared.music.downbeats,mix.result.downbeats)
  assert.equal(shared.music.notes,vocal.result.notes)
  assert.equal(shared.music.chords,vocal.result.chords)
  assert.equal(shared.music.key,'E minor')
  for(const map of [{vocal},{mix,vocal:{...vocal,independent:true}}]){
    const local=trackMusic(map,'vocal')
    assert.equal(local.timingId,'vocal')
    assert.equal(local.music.bpm,115)
    assert.equal(local.music.meter,'3/4')
    assert.equal(local.music.downbeats,vocal.result.downbeats)
  }
})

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

test('only new attacks light up, including simultaneous notes and quick repeats',()=>{
  const notes=[[0,2,'E2'],[0,1,'B3'],[.1,.16,'E4'],[.2,1,'E4']]
  const ends=attackEnds(notes)
  const lit=t=>notes.filter(([start],i)=>start<=t&&t<ends[i]).map(n=>n[2])
  assert.deepEqual(lit(.05),['E2','B3'])
  assert.deepEqual(lit(.1),['E4'])
  assert.deepEqual(lit(.17),[])
  assert.deepEqual(lit(.21),['E4'])
  assert.deepEqual(lit(.4),['E4'])
  assert.deepEqual(lit(.51),[])
})

test('early attacks cross a bar without blinking or lighting a held copy',()=>{
  const notes=[[1.72,1.97,'A3'],[1.97,2.22,'C4'],[2.22,2.47,'G3']]
  const before=notesByBeat(notes,[1.5],2)[0]
  const after=notesByBeat(notes,[2],2.5)[0]
  assert.deepEqual(Array.from(before,n=>[n.index,n.held]),[[0,false],[1,false]])
  assert.deepEqual(Array.from(after,n=>[n.index,n.held]),[[1,true],[2,false]])
  const ends=attackEnds(notes)
  const events=notes.map(([start],i)=>({start,end:ends[i],button:i}))
  for(const t of [1.97,2,2.15,2.219])assert.deepEqual(Array.from(playingAttacks(events,t)),[1])
  assert.deepEqual(Array.from(playingAttacks(events,2.22)),[2])
  assert.equal(playingAttacks(events,2.48).length,0)
  assert.equal(playingAttacks(events,0).length,0)
})

test('very short notes stay before the boundary and chords light together',()=>{
  const notes=[[.46,.49,'G3'],[.49,.8,'C4'],[.49,.9,'E4']]
  const slots=notesByBeat(notes,[0,.5],1)
  assert.equal(slots[0].length,3)
  assert.deepEqual(Array.from(slots[1],n=>[n.index,n.held]),[[1,true],[2,true]])
  const ends=attackEnds(notes)
  const events=notes.map(([start],i)=>({start,end:ends[i],button:i}))
  assert.equal(playingAttacks(events,.7).length,2)
  assert.equal(playingAttacks(events,.91).length,0)
})

test('sheets support chords, drums and pitched notes',()=>{
  assert.equal(hasSheet([],[]),false)
  assert.equal(hasSheet([[0,2,'Em']],[]),true)
  assert.equal(hasSheet([],[[0,1,'C2','drums']]),true)
  assert.equal(hasSheet([],[[0,1,'E3']]),true)
})

test('only a sheet without events falls back to overview on track change',()=>{
  assert.equal(resolveView('sheet',true),'sheet')
  assert.equal(resolveView('sheet',false),'overview')
  assert.equal(resolveView('overview',true),'overview')
  assert.equal(resolveView('mixer',false),'mixer')
})

test('tempo switches a stem between independent and project timing',()=>{
  const track={value:'stem'},mode={value:'inherit'},tempo={},fields={}
  const session={tracks:[{id:'mix',name:'Mix'}],analysis:{mix:{reference:true}}}
  const source=code.slice(code.indexOf('function timingControls('),code.indexOf('function populate()',code.indexOf('function timingControls(')))
  runInNewContext(source,{session,track,mode,tasks:{tempo},input:id=>fields[id]??={},text:()=>{}})
  mode.onchange()
  assert.equal(tempo.disabled,false)
  assert.equal(tempo.checked,false)
  assert.equal(fields.manualBpm.disabled,true)
  tempo.checked=true
  tempo.onchange()
  assert.equal(mode.value,'independent')
  assert.equal(fields.manualBpm.disabled,false)
  tempo.checked=false
  tempo.onchange()
  assert.equal(mode.value,'inherit')
  assert.equal(fields.manualMeter.disabled,true)
  track.value='mix'
  mode.value='project'
  mode.onchange()
  assert.equal(tempo.checked,true)
  assert.equal(tempo.disabled,true)
  assert.equal(fields.manualBpm.disabled,false)
})
