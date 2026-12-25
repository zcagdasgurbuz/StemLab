// High string first, like GP. Ticks count sixteenths, times stay in source seconds.
const tunings:Record<string,number[]>={
  Standard:[64,59,55,50,45,40], 'Drop D':[64,59,55,50,45,38],
  'Half step down':[63,58,54,49,44,39], 'D standard':[62,57,53,48,43,38],
  DADGAD:[62,57,55,50,45,38]
}
type PickedNote={tick:number,end:number,time:number,release:number,midi:number,string:number,fret:number}
type TabScore={barTimes?:number[],tempo:number,num:number,den:number,capo:number,tuning:number[],notes:PickedNote[]}
type PathStep={cost:number,position:number,last:number,held:PickedNote[],picks:PickedNote[],prev?:PathStep}

function tabPitch(n:TimedLabel){
  if(n[4]!==undefined)return n[4]
  const m=/^([A-G])([#b]?)(-?\d+)$/.exec(n[2])
  if(!m)return NaN
  return 12*(1+Number(m[3]))+'C D EF G A B'.indexOf(m[1])+(m[2]==='#'?1:m[2]==='b'?-1:0)
}

function finger(groups:Map<number,PickedNote[]>,tuning:number[],capo:number){
  // A bounded search keeps alternate positions alive for upcoming notes.
  let paths:PathStep[]=[{cost:0,position:0,last:0,held:[],picks:[]}]
  for(const [tick,group] of groups){
    paths=paths.map(prev=>({...prev,prev,picks:[],held:prev.held.filter(n=>n.end>tick)}))
    for(const note of group.sort((a,b)=>b.midi-a.midi)){
      const candidates:PathStep[]=[]
      for(const p of paths){
        for(const [i,open] of tuning.entries()){
          const fret=note.midi-open-capo,string=i+1
          if(fret<0||fret+capo>24||p.picks.some(n=>n.string===string))continue
          const held=p.held.filter(n=>n.string!==string&&n.midi!==note.midi)
          const frets=held.concat(p.picks).map(n=>n.fret).filter(Boolean)
          if(fret)frets.push(fret)
          const span=frets.length?Math.max(...frets)-Math.min(...frets):0
          const position=fret||p.position
          const cost=p.cost+fret*.12+(fret ? .55 : 0)+Math.max(0,span-3)*3+
            (p.position?Math.abs(position-p.position)*.42:0)+(p.last?Math.abs(string-p.last)*.32:0)+
            (p.held.length-held.length)*2
          candidates.push({cost,position,last:string,held,picks:[...p.picks,{...note,fret,string}],prev:p.prev})
        }
        candidates.push({...p,cost:p.cost+100})
      }
      const seen=new Set<string>()
      paths=[]
      for(const p of candidates.sort((a,b)=>a.cost-b.cost)){
        const key=[p.position,p.last,...p.picks.map(n=>n.string),0,...p.held.map(n=>n.string)].join(',')
        if(seen.has(key))continue
        seen.add(key)
        paths.push(p)
        if(paths.length===16)break
      }
    }
    for(const p of paths)p.held=p.held.concat(p.picks)
  }
  const notes:PickedNote[]=[]
  for(let p:PathStep|undefined=paths[0];p;p=p.prev)notes.push(...p.picks)
  notes.reverse()
  const ringing=new Map<number,PickedNote>()
  for(const n of notes){
    for(const old of ringing.values())if(old.string===n.string||old.midi===n.midi)old.end=Math.min(old.end,n.tick)
    ringing.set(n.string,n)
  }
  return notes
}

function scoreGrid(input:TimedLabel[],bars:number[],bpm:number,num:number,den:number,beats?:number[],duration=0){
  const first=input.reduce((start,n)=>Math.min(start,n[0]),Infinity)
  const step=60/bpm*4/den,bar=step*num,size=num*16/den
  const starts=beats&&bars.length?[...bars]:[bars[0]??0]
  while(starts[0]-first>7.5/bpm)starts.unshift(starts[0]-bar)
  if(beats&&duration>0&&starts[0]<0){
    // Redistribute the pre-roll over whole bars rather than create a tiny first bar.
    const anchor=bars[0],extra=starts.length-bars.length
    const count=Math.max(1,Math.round(anchor/bar))
    starts.splice(0,extra,...Array.from({length:count},(_,i)=>i*anchor/count))
  }
  const last=input.reduce((end,n)=>Math.max(end,n[1]),0)
  const finish=Math.max(duration,last)
  if(beats&&duration>0){
    // Fit the unmarked tail to whole measures, ending on the audio boundary.
    while(starts.length>1&&starts.at(-1)!>finish-.5*bar)starts.pop()
    const from=starts.at(-1)!,count=Math.max(1,Math.round((finish-from)/bar))
    if(finish>from)for(let i=1;i<=count;i++)starts.push(from+(finish-from)*i/count)
  }else while(starts.at(-1)!<last)starts.push(starts.at(-1)!+bar)
  const grid:number[]=[]
  let j=0
  for(let i=0;i<starts.length;i++){
    const a=starts[i],b=starts[i+1]??a+bar,inside:number[]=[]
    while(beats&&j<beats.length&&beats[j]<b-.001){
      if(beats[j]>a+.001)inside.push(beats[j])
      j++
    }
    const bounds=inside.length===num-1?[a,...inside,b]:Array.from({length:num+1},(_,k)=>a+(b-a)*k/num)
    for(let k=0;k<size;k++){
      const beat=Math.floor(k*den/16)
      grid.push(bounds[beat]+(bounds[beat+1]-bounds[beat])*(k*den/16-beat))
    }
  }
  function tick(t:number){
    let lo=0,hi=grid.length-1
    while(lo<hi){
      const mid=(lo+hi)>>1
      if(grid[mid]<t)lo=mid+1
      else hi=mid
    }
    return lo&&t-grid[lo-1]<grid[lo]-t?lo-1:lo
  }
  const barTimes=beats?starts.slice():undefined
  if(barTimes&&barTimes[0]<0)barTimes[0]=0
  return {grid,tick,size,barTimes}
}

function scoreGroups(pitched:TimedLabel[],tick:(t:number)=>number){
  const groups=new Map<number,PickedNote[]>()
  for(const n of pitched){
    const midi=tabPitch(n),at=tick(n[0]),end=Math.max(at+1,tick(n[1]))
    if(!Number.isInteger(midi))continue
    const group=groups.get(at)||[],same=group.find(p=>p.midi===midi)
    if(same){same.end=Math.max(same.end,end);continue}
    group.push({tick:at,end,time:n[0],release:n[1],midi,string:0,fret:0})
    groups.set(at,group)
  }
  return groups
}

function arrangeTab(input:TimedLabel[],bars:number[],bpm:number,num:number,den:number,tuning:number[],capo:number,beats?:number[],duration=0){
  const pitched=input.filter(n=>n[3]!=='drums').sort((a,b)=>a[0]-b[0])
  const {grid,tick,size,barTimes}=scoreGrid(pitched,bars,bpm,num,den,beats,duration)
  const groups=scoreGroups(pitched,tick)
  const notes=finger(groups,tuning,capo)
  const score:TabScore={notes,tuning,capo,num,den,tempo:Math.round(bpm),barTimes}
  const count=Math.ceil(notes.reduce((end,n)=>Math.max(end,n.end),0)/size)
  return {score,grid,count,size,omitted:pitched.length-notes.length}
}

function renderTab(plan:ReturnType<typeof arrangeTab>,seek:(time:number)=>void){
  const {score,grid,size,count}=plan,container=el('sheetBars')
  const cells:{start:number,end:number,cell:HTMLElement,starts:number[]}[]=[],attacks:Attack[]=[]
  const names='C C# D D# E F F# G G# A A# B'.split(' ')
  container.replaceChildren()
  container.style.setProperty('--tabWidth',size*21+54+'px')
  if(!count)container.textContent="No playable pitches. Try a different tuning, lower the capo or select another instrument."
  let cursor=0
  for(let i=0;i<count;i++){
    const base=i*size,start=Math.max(0,grid[base]),end=grid[base+size]??grid.at(-1)!+15/score.tempo
    const cell=document.createElement('div'),head=document.createElement('button')
    cell.className='measure'
    head.className='measureTime'
    head.textContent=(i+1)+' | '+clock(start,true)
    head.onclick=()=>seek(start)
    const staff=document.createElement('div')
    staff.className='tabStaff'
    staff.style.gridTemplateColumns='24px repeat('+size+', minmax(20px,1fr))'
    const starts:number[]=[]
    for(let k=0;k<score.num;k++){
      const beat=document.createElement('span')
      const width=16/score.den
      beat.dataset.beat=String(k)
      beat.style.gridColumn=(2+k*width)+' / span '+width
      beat.textContent=String(k+1)
      starts.push(grid[base+k*width])
      staff.append(beat)
    }
    score.tuning.forEach((midi,j)=>{
      const line=document.createElement('span')
      line.className='tabString'
      line.style.gridRow=String(j+2)
      line.textContent=names[midi%12]
      staff.append(line)
    })
    while(cursor<score.notes.length&&score.notes[cursor].tick<base+size){
      const n=score.notes[cursor++],button=document.createElement('button')
      button.style.gridRow=String(n.string+1)
      button.style.gridColumn=String(2+n.tick-base)
      button.textContent=String(n.fret)
      button.title=names[n.midi%12]+(Math.floor(n.midi/12)-1)+' | String '+n.string+', fret '+n.fret+' | '+clock(n.time,true)
      button.setAttribute('aria-label',button.title)
      button.onclick=()=>seek(n.time)
      attacks.push({start:n.time,end:Math.min(n.release,n.time+.3),button})
      staff.append(button)
    }
    cell.append(head,staff)
    container.append(cell)
    cells.push({cell,start:i===0?Math.min(start,attacks[0]?.start??start):start,end,starts})
  }
  attacks.sort((a,b)=>a.start-b.start)
  return {cells,attacks}
}
