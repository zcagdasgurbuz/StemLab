// Derived display only. All input events stay in their original recording time.
const chordRoots='C C# D D# E F F# G G# A A# B'.split(' ')
const chordShapes:Record<string,number[]>={
  '':[0,4,7],m:[0,3,7],dim:[0,3,6],aug:[0,4,8],sus2:[0,2,7],sus4:[0,5,7],
  '6':[0,4,7,9],m6:[0,3,7,9],'7':[0,4,7,10],maj7:[0,4,7,11],m7:[0,3,7,10],
  m7b5:[0,3,6,10],dim7:[0,3,6,9],mMaj7:[0,3,7,11],
  add9:[0,2,4,7],madd9:[0,2,3,7],'9':[0,2,4,7,10],maj9:[0,2,4,7,11],m9:[0,2,3,7,10]
}
const chordTemplates=chordRoots.flatMap((name,root)=>Object.entries(chordShapes).map(([quality,steps])=>
  ({name,root,quality,tones:steps.map(step=>(step+root)%12)})))

function harmonicNotes(map:AnalysisMap,tracks:{id:string,group:string|null}[],id:string){
  // Prefer the most specific analyzed descendants over duplicate parent transcriptions.
  const children=new Map<string,string[]>()
  for(const t of tracks)if(t.group){
    if(!children.has(t.group))children.set(t.group,[])
    children.get(t.group)!.push(t.id)
  }
  function collect(key:string):TimedLabel[]{
    const nested=(children.get(key)||[]).flatMap(collect)
    if(nested.length)return nested
    return (map[key]?.result.notes||[]).filter(n=>n[4]!==undefined&&!!n[3]&&
      !['voice','drums','timpani','chromatic_percussion'].includes(n[3]))
  }
  return collect(id).sort((a,b)=>a[0]-b[0])
}

function parseHarmony(label:string){
  const match=/^([A-G][#b]?)([^/]*)(.*)$/.exec(label)
  if(!match)return null
  const [,name,quality,bass]=match
  const root=chordRoots.indexOf(name[0])+(name[1]==='b'?-1:name[1]==='#'?1:0)
  return {root:(root+12)%12,name,quality,bass}
}

function simplifyHarmony(label:string,level:string){
  const parsed=parseHarmony(label)
  if(!parsed||level==='detailed')return label
  const {name,quality,bass}=parsed
  const standard:Record<string,string>={add9:'',madd9:'m','9':'7',maj9:'maj7',m9:'m7'}
  if(level==='standard')return name+(standard[quality]??quality)+bass
  if(/^(sus|dim|aug|hdim|m7b5)/.test(quality))return name+quality
  return name+(/^m(?!aj)/.test(quality)?'m':'')
}

function inferHarmony(notes:TimedLabel[],start:number,end:number,beat:number,prior:string){
  const weights=Array(12).fill(0)
  const threshold=Math.min(.1,beat*.2,(end-start)*.2)
  let low=Infinity,bass=Infinity
  for(const [a,b,,part,pitch] of notes){
    const overlap=Math.min(end,b)-Math.max(start,a)
    if(pitch===undefined||overlap<threshold)continue
    const pc=pitch%12
    // Cap the influence of a ringing string. Prefer notes attacked on a beat.
    const phase=(a-start)/beat
    const accent=Math.abs(phase-Math.round(phase))<.13?1.2:1
    weights[pc]+=Math.min(beat,overlap)*accent
    low=Math.min(low,pitch)
    if(part?.endsWith('_bass')||part==='contrabass')bass=Math.min(bass,pitch)
  }
  const total=weights.reduce((a,b)=>a+b,0)
  if(weights.filter(Boolean).length<3)return ''
  const bottom=(Number.isFinite(bass)?bass:low)%12
  const hint=parseHarmony(prior)
  let best='',score=-Infinity
  for(const {root,quality,tones} of chordTemplates){
    if(!tones.every(pc=>weights[pc]>0))continue
    const coverage=tones.reduce((s,pc)=>s+weights[pc],0)/total
    if(coverage<.78)continue
    const same=hint?.root===root
    if(hint&&!same&&root!==bottom)continue
    const rank=coverage+(same ? .16 : 0)+(root===bottom ? .12 : 0)+(same&&hint?.quality===quality ? .02 : 0)
    if(rank>score){
      const slash=root!==bottom&&(tones.includes(bottom)||Number.isFinite(bass))
      best=(same?hint.name:chordRoots[root])+quality+(slash?'/'+chordRoots[bottom]:'')
      score=rank
    }
  }
  return best
}

function hybridChords(raw:TimedLabel[],notes:TimedLabel[],bars:number[],ending:number,step:number,level:string):TimedLabel[]{
  if(!bars.length||!notes.length||level==='original')return raw
  const result:TimedLabel[]=[]
  function add(a:number,b:number,label:string){
    if(!label||b<=a)return
    const name=simplifyHarmony(label,level)
    const last=result.at(-1)
    if(last&&last[2]===name&&Math.abs(last[1]-a)<.00001)last[1]=b
    else result.push([a,b,name])
  }
  for(const [a,b,name] of raw)if(a<bars[0])add(a,Math.min(b,bars[0]),name)
  let ni=0,ci=0
  for(let i=0;i<bars.length;i++){
    const start=bars[i],end=bars[i+1]??ending
    if(end<=start)continue
    while(ni<notes.length&&notes[ni][1]<=start)ni++
    while(ci<raw.length&&raw[ci][1]<=start)ci++
    const local:TimedLabel[]=[],labels:TimedLabel[]=[]
    for(let j=ni;j<notes.length&&notes[j][0]<end;j++)if(notes[j][1]>start)local.push(notes[j])
    for(let j=ci;j<raw.length&&raw[j][0]<end;j++){
      const [a,b,name]=raw[j]
      labels.push([Math.max(start,a),Math.min(end,b),name])
    }
    const duration=(event:TimedLabel)=>event[1]-event[0]
    const strong=labels.filter(c=>duration(c)>=step*.9)
    const roots=new Set(strong.map(c=>parseHarmony(c[2])?.root))
    // A chord model can waver between major/minor during an arpeggio.
    // Keep that split when each section actually contains its own third.
    const thirds=new Set<number>()
    for(const [a,b,name] of strong){
      const hint=parseHarmony(name)
      if(!hint||/^(sus|dim|aug)/.test(hint.quality))continue
      const third=/^m(?!aj)/.test(hint.quality)?3:4
      if(local.some(([on,off,,,m])=>m!==undefined&&(m-hint.root+12)%12===third&&
          Math.min(off,b)-Math.max(on,a)>=step*.2))thirds.add(third)
    }
    const different=roots.size>1||thirds.size>1
    const dominant=labels.reduce<TimedLabel|undefined>((best,c)=>!best||duration(c)>duration(best)?c:best,undefined)
    const label=!different&&inferHarmony(local,start,end,step,dominant?.[2]||'')
    if(label){
      add(start,end,label)
    }else{
      // Preserve real within-bar changes and leave unrecognized passages alone.
      for(const [a,b,name] of labels){
        const refined=different&&b-a>=step*.9?inferHarmony(local,a,b,step,name):''
        add(a,b,refined||name)
      }
    }
  }
  for(const [a,b,name] of raw)if(b>ending)add(Math.max(ending,a),b,name)
  return result
}
