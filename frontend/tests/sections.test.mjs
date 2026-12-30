import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {runInNewContext} from 'node:vm'
import {test} from 'node:test'
import assert from 'node:assert/strict'

const code=stripTypeScriptTypes(readFileSync(new URL('../sections.ts',import.meta.url),'utf8'))
const {sectionFrame,sectionTime,sectionProblem,partsForTrack,linkMatching}=runInNewContext(code+'\n;({sectionFrame,sectionTime,sectionProblem,partsForTrack,linkMatching})')

test('time entries support seconds and minutes and preserve the exact track end',()=>{
  const rate=44100,limit=rate*289-3
  assert.equal(sectionFrame('4:31.125',rate,limit),Math.round(rate*271.125))
  assert.equal(sectionFrame('271.125',rate,limit),Math.round(rate*271.125))
  assert.equal(sectionFrame(sectionTime(limit,rate),rate,limit),limit)
  for(const value of ['','-2','2:61','1:','1.2.3'])assert.ok(Number.isNaN(sectionFrame(value,rate,limit)))
})

test('allow adjacent sections in either order but reject duplicate audio',()=>{
  const a={start:0,end:40},b={start:40,end:100}
  assert.equal(sectionProblem([b,a],100),'')
  assert.match(sectionProblem([b,{...a,end:41}],100),/overlap/)
  for(const end of [NaN,0,101])assert.ok(sectionProblem([{start:0,end}],100))
})

test('locked ranges keep exact frames, clip at the audio end and skip unavailable audio',()=>{
  const ranges=[{start:10,end:75,source:null},{start:80,end:100,source:null}]
  const lane=(id,frames)=>Array.from(partsForTrack(ranges,{id,frames}),p=>({...p}))
  assert.deepEqual(lane('a',50),[{start:10,end:50,source:'a'}])
  assert.deepEqual(lane('b',100),ranges.map(r=>({...r,source:'b'})))
  assert.deepEqual(lane('offline',0),[])
  assert.deepEqual(lane('short',10),[])
})

test('unlocking detaches ranges and relocking preserves different edits',()=>{
  const tracks=[{id:'a',frames:100},{id:'b',frames:100},{id:'offline',frames:0}]
  const shared=[{start:10,end:30,source:null},{start:40,end:60,source:null}]
  const parts=tracks.flatMap(t=>partsForTrack(shared,t))
  parts[0].start=15
  assert.equal(parts[2].start,10)
  const relinked=linkMatching(parts,tracks)
  assert.equal(relinked.length,3)
  assert.equal(relinked.filter(p=>p.source===null).length,1)
  for(const t of tracks){
    const spans=list=>Array.from(list,p=>[p.start,p.end]).sort((a,b)=>a[0]-b[0])
    assert.deepEqual(spans(partsForTrack(relinked,t)),spans(parts.filter(p=>p.source===t.id)))
  }
})

const {anchoredStart,paintPeaks}=runInNewContext(code+'\n;({anchoredStart,paintPeaks})')

test('zoom preserves the pointer anchor and clamps the view at both ends',()=>{
  assert.equal(anchoredStart(1000,200,350,.25),300)
  assert.equal(anchoredStart(1000,200,20,.5),0)
  assert.equal(anchoredStart(1000,200,990,.5),800)
  assert.equal(anchoredStart(1000,1000,990,.5),0)
})

test('zoom draws only visible audio and leaves the end of a shorter track empty',()=>{
  const bars=[]
  const ctx={canvas:{width:4,height:100},fillRect:(x,y,w,h)=>bars.push([x,h])}
  paintPeaks(ctx,{frames:8,peaks:[1,1,1,1,1,1,.5,1]},6,4,'blue')
  assert.deepEqual(bars,[[0,41],[1,82]])
})

test('nested selection zoom can go past 16x and stays within its parent',()=>{
  const next=runInNewContext(code+'\n;nextSectionView')
  const view=next({start:1000,end:3000},{start:0,span:10000})
  assert.equal(view.start,700)
  const detail=next({start:700,end:800},view)
  assert.equal(detail.start,700)
  assert.equal(detail.span,130)
  const exact=next({start:700,end:800},detail)
  assert.equal(exact.span,100)
  assert.equal(next({start:700,end:800},exact),null)
  assert.equal(next({start:699,end:710},exact),null)
  assert.equal(next({start:701,end:701},exact),null)
})
