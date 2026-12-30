type SpecialistMap=Record<string,{label:string,instrument:string}>
type Overrides={bpm?:number,key?:string,tuning?:number,offset?:number,meter?:string}
type TimedLabel=[number,number,string,string?,number?]
const instrumentName=(id:string)=>id==='auto'?'Auto-detect':id.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase())
const drumNames:Record<number,string>={35:'Kick',36:'Kick',37:'Rim',38:'Snare',39:'Clap',40:'Snare',41:'Tom',42:'Hat',43:'Tom',44:'Pedal',45:'Tom',46:'Open hat',47:'Tom',48:'Tom',49:'Crash',50:'Tom',51:'Ride',52:'China',53:'Bell',55:'Splash',57:'Crash',59:'Ride'}
function noteName(n:TimedLabel){
  return n[3]==='drums'?drumNames[n[4]!]||'Hit '+n[4]:n[2]
}
type AnalysisMap=Record<string,{neural?:boolean,instrument?:string,variant?:string,tasks:string[],overrides:Overrides,reference:boolean,independent?:boolean,
  result:Overrides & {repaired?:boolean,notes?:TimedLabel[],chords?:TimedLabel[],beats?:number[],downbeats?:number[],spectralKey?:string,device?:string,noteDevice?:string}}>
let syncMusicTrack=()=>false
let updateMusicSelection=()=>{},drawMusic=()=>{},musicPosition=(_seconds:number)=>{}

// Beat boundaries use source seconds. Keep performed chord times for seeking.
function measureBeats(start:number,end:number,detected:number[]|undefined,step:number,count:number){
  if(detected)return [start,...detected.filter(t=>t>start+.001&&t<end-.001)]
  return Array.from({length:count},(_,i)=>start+i*step).filter(t=>t<end-.00001)
}

function beatIndex(starts:number[],time:number){
  const next=starts.findIndex(t=>t>time)
  return next<0?starts.length-1:Math.max(0,next-1)
}

function trackMusic(map:AnalysisMap,id:string){
  const entry=map[id]
  const reference=Object.keys(map).find(key=>map[key].reference)
  const timingId=entry&&!entry.independent&&reference?reference:id
  const timing=map[timingId], overrides=timing?.overrides||{}
  const music={...entry?.result,...entry?.overrides,
    bpm:overrides.bpm??timing?.result.bpm,offset:overrides.offset??timing?.result.offset,
    repaired:timing?.result.repaired,beats:timing?.result.beats,downbeats:timing?.result.downbeats,meter:overrides.meter||'4/4'}
  return {music,overrides,timingId,useSong:timingId!==id}
}

// Events use half-open intervals so an onset at a beat boundary appears once.
function latestEnds(notes:TimedLabel[]){
  let latest=0
  return notes.map(n=>latest=Math.max(latest,n[1]))
}

function notesByBeat(notes:TimedLabel[],starts:number[],end:number,ends=latestEnds(notes)){
  const slots=starts.map(()=>[] as {index:number,held:boolean}[])
  let lo=0,hi=notes.length
  while(lo<hi){
    const mid=(lo+hi)>>1
    if(ends[mid]<=starts[0])lo=mid+1
    else hi=mid
  }
  for(let i=lo;i<notes.length&&notes[i][0]<end;i++){
    const [a,b]=notes[i]
    for(let j=beatIndex(starts,a);j<starts.length&&starts[j]<b;j++)
      slots[j].push({index:i,held:a<starts[j]})
  }
  return slots
}

// A new attack takes focus even if earlier strings are still ringing.
function attackEnds(notes:TimedLabel[]){
  const ends=new Array<number>(notes.length)
  let next=Infinity
  for(let i=notes.length-1;i>=0;i--){
    const [start,end]=notes[i]
    if(i+1<notes.length&&notes[i+1][0]>start)next=notes[i+1][0]
    ends[i]=Math.min(end,next,start+.3)
  }
  return ends
}

type Attack={start:number,end:number,button:HTMLElement}
function playingAttacks(events:Attack[],t:number){
  let lo=0,hi=events.length
  while(lo<hi){
    const mid=(lo+hi)>>1
    if(events[mid].start<=t)lo=mid+1
    else hi=mid
  }
  const result:HTMLElement[]=[]
  for(let i=lo-1;i>=0&&events[i].start===events[lo-1].start;i--){
    if(t<events[i].end)result.push(events[i].button)
  }
  return result
}

type WorkspaceView='mixer'|'overview'|'sheet'
function hasSheet(chords:TimedLabel[],notes:TimedLabel[]){
  return !!(chords.length||notes.length)
}
function resolveView(view:WorkspaceView,sheetReady:boolean):WorkspaceView{
  return view==='sheet'&&!sheetReady?'overview':view
}

let cancelAnalysis:()=>Promise<void>
function bindAnalysis(){
  const controls=el('workControls')
  new ResizeObserver(()=>document.querySelector('main')!.style.setProperty('--controls-height',controls.offsetHeight+'px')).observe(controls)
  const dialog=el('analysisPanel') as HTMLDialogElement
  const source=el('musicSource') as HTMLSelectElement
  const chordMode=el('chordMode') as HTMLSelectElement
  let activeChords:TimedLabel[]=[]
  chordMode.onchange=draw
  const track=el('analysisTrack') as HTMLSelectElement
  const engine=el('engineChoice') as HTMLSelectElement
  let available=false
  api.analysis_available().then(ok=>{available=ok;engine.options[0].disabled=!ok}).catch(error)
  const input=(id:string)=>el(id) as HTMLInputElement
  const tasks={tempo:input('taskTempo'),harmony:input('taskHarmony'),notes:input('taskNotes')}
  const noteEngine=el('noteEngine') as HTMLSelectElement
  const instrument=el('noteInstrument') as HTMLSelectElement
  const filter=el('sheetInstrument') as HTMLSelectElement
  filter.onchange=draw
  const assigned=el('trackInstrument') as HTMLSelectElement
  assigned.add(new Option('Auto instrument',''))
  for(const id of Object.keys(scorePrograms))assigned.add(new Option(id==='voice'?'Vocals':instrumentName(id),id))
  assigned.onchange=async()=>{
    const target=session.tracks.find(t=>t.id===source.value)
    if(!target)return
    assigned.disabled=true
    await assignInstrument(target,assigned.value)
    assigned.disabled=false
  }
  syncMusicTrack=()=>{
    if(source.value===selectedId&&assigned.dataset.multi===String(selection.size>1))return false
    source.value=selectedId
    return true
  }
  let problems:Record<string,string>={}
  let specialists:SpecialistMap={}
  function noteControls(){
    el('noteSettings').hidden=!tasks.notes.checked
    const useModel=noteEngine.value!=='classic'
    const specialist=specialists[noteEngine.value]
    el('instrumentField').hidden=!useModel||!!specialist
    if(specialist){
      const hint=specialist.instrument==='voice'?'Use an isolated singing voice. SOME finds note boundaries and RMVPE checks pitch.':'Use an isolated drum stem. Detects kick, snare, toms, hi-hat and cymbals.'
      text('noteHint',problems[noteEngine.value]||hint)
      return
    }
    const choice=session.tracks.find(t=>t.id===track.value)?.instrument
    if(choice==='harmonica'&&useModel&&!problems[noteEngine.value]){
      text('noteHint','MuScriptor has no harmonica preset. Auto-detect estimates the notes. GP5 uses your harmonica assignment for a single part.')
      return
    }
    text('noteHint',useModel?problems[noteEngine.value]||'Choose one instrument for an isolated stem. Use Auto-detect for a mix.':'Tracks one pitch at a time.')
  }
  noteEngine.onchange=tasks.notes.onchange=noteControls
  const key=el('manualKey') as HTMLSelectElement
  for(const mode of ['major','minor'])for(const root of 'C C# D D# E F F# G G# A A# B'.split(' ')){
    const name=root+' '+mode
    key.add(new Option(name,name))
  }
  let previous:AnalysisMap, previousTracks:Session['tracks'], time=0
  const pitch=(name:string)=>12*Number(name.slice(-1))+'C C# D D# E F F# G G# A A# B'.split(' ').indexOf(name.slice(0,-1))
  const enabled=(id:string)=>el(id+'Toggle').getAttribute('aria-pressed')==='true'
  function describe(m:Overrides){
    return [m.bpm&&m.bpm+' BPM',m.key,m.meter,m.tuning&&'A4 '+m.tuning+' Hz'].filter(Boolean).join(' · ')
  }
  function at(events:TimedLabel[]|undefined,t:number){
    if(!events)return ''
    let lo=0,hi=events.length
    while(lo<hi){
      const mid=(lo+hi)>>1
      if(events[mid][0]<=t)lo=mid+1
      else hi=mid
    }
    return lo&&events[lo-1][1]>t?events[lo-1][2]:''
  }
  musicPosition=t=>{
    time=t
    if(!el("sheetPanel").hidden)highlightMeasure(t)
    const chord=enabled('chords')?at(activeChords,t):''
    const label=chord?'Chord '+chord:''
    if(el('liveHarmony').textContent!==label)text('liveHarmony',label)
  }
  updateMusicSelection=()=>{
    const map=session.analysis||{}
    el('musicBar').hidden=!session.length
    if(!session.length)el('chordRow').hidden=true
    input('mixerToggle').disabled=!session.project
    input('analysisToggle').disabled=!session.length
    if(!session.length||session.project!==workspaceProject){
      workspaceProject=session.project
      setView('mixer')
    }
    if(previous!==map||previousTracks!==session.tracks){
      previousTracks=session.tracks
      previous=map
      source.replaceChildren(...session.tracks.map(t=>new Option((map[t.id]?.reference?'Song - ':'')+t.name,t.id)))
      source.value=selectedId
    }
    el('scoreExport').hidden=!Object.values(map).some(entry=>entry.result.notes?.length)
    input('analyze').disabled=analyzing||separating||!session.tracks[selectedIndex()]?.frames
    musicPosition(time)
  }
  drawMusic=()=>{
    const map=session.analysis||{}, entry=map[source.value]
    const {music,overrides,timingId,useSong}=trackMusic(map,source.value)
    const duration=session.length/session.rate
    const width=el('ticks').clientWidth
    const [num,den]=music.meter.split('/').map(Number)
    const beat=60/(music.bpm||120)*4/den, bar=num*beat
    const offset=music.offset||0
    const detected=!!music.downbeats?.length && !overrides.bpm && overrides.offset===undefined && !overrides.meter
    const length=(session.tracks.find(t=>t.id===timingId)?.frames||session.length)/session.rate
    const bars=detected?music.downbeats!.filter(t=>t<length):Array.from({length:Math.max(0,Math.ceil((length-offset)/bar))},(_,i)=>offset+i*bar)
    const ending=detected?Math.min(length,(music.beats?.at(-1)??bars.at(-1)!)+beat):length
    const raw=music.chords||[]
    const evidence=music.bpm&&entry?harmonicNotes(map,session.tracks,source.value):[]
    chordMode.hidden=!evidence.length||!bars.length
    chordMode.title='Use saved instrument notes and the beat grid, or show original predictions.'
    const chords=hybridChords(raw,evidence,bars,ending,beat,chordMode.value)
    activeChords=chords
    const hasNotes=session.tracks.some(t=>map[t.id]?.result.notes?.length)
    source.hidden=!session.tracks.length
    source.title=source.selectedOptions[0]?.text||''
    const allNotes=music.notes||[]
    const parts=Array.from(new Set(allNotes.map(n=>n[3]).filter((s):s is string=>!!s)))
    const part=filter.dataset.source===source.value&&parts.includes(filter.value)?filter.value:''
    filter.dataset.source=source.value
    filter.replaceChildren(new Option('All instruments',''),...parts.map(p=>new Option(instrumentName(p),p)))
    filter.value=part
    filter.hidden=parts.length<2
    const notes=part?allNotes.filter(n=>n[3]===part):allNotes
    const sheetReady=!!entry&&hasSheet(chords,notes)
    const currentTrack=session.tracks.find(t=>t.id===source.value)
    assigned.dataset.multi=String(selection.size>1)
    assigned.hidden=parts.length>1||!currentTrack||selection.size>1
    assigned.value=currentTrack?.instrument||''
    assigned.title='Instrument for '+(currentTrack?.name||'track')+' - saved automatically'
    const sheetButton=el('sheetToggle') as HTMLButtonElement
    sheetButton.disabled=!sheetReady
    sheetButton.title=sheetReady?'View chords and notes':'Analyze chords or notes for this track first'
    const next=resolveView(currentView,sheetReady)
    if(next!==currentView)setView(next)
    if(currentView==='overview')chordMode.hidden=true
    input('analyze').disabled=analyzing||separating||!currentTrack?.frames
    const title=chords.length?'Chord sheet':'Note sheet'
    text('sheetToggle',sheetReady?title:'Sheet')
    text('analyze',entry?'Reanalyze':'Analyze track')

    text('sheetTitle',title)
    el('prevChord').hidden=el('nextChord').hidden=!chords.length
    const sheet=!el('sheetPanel').hidden
    el('beatsToggle').hidden=!music.bpm
    el('chordsToggle').hidden=sheet||!chords.length
    el('notesToggle').hidden=sheet?!notes.length||!chords.length:!hasNotes
    const summary=describe(music)
    text('musicSummary',enabled('mixer')&&entry?(summary==='4/4'&&!music.bpm?(music.notes?.length?music.notes.length+' notes':'No clear estimate'):summary):'')
    el('musicSummary').title=entry?'Estimates with manual settings applied. Meter is set manually.':''
    const grid=music.bpm&&enabled('beats')
    if(currentView==='overview'){
      showOverview(map, music, useSong?session.tracks.find(t=>t.id===timingId)?.name:undefined)
      return
    }
    if(sheet){
      renderSheet(chords,enabled('notes')||!chords.length?notes:[],bars,length,ending,
        (useSong?'Song · ':'')+(detected?music.repaired?'Repaired beat grid':'Detected downbeats':music.bpm?'Fixed grid':'Time ranges'),
        !!music.bpm,detected?music.beats:undefined,beat,num)
      musicPosition(time)
      return
    }
    const origin=viewStart/session.rate,px=width*session.rate/viewSpan()
    // Closely spaced grid lines should leave the waveform visible.
    const barColor=bar*px<9?'#82ebc022':'#82ebc044'
    const markers=grid&&detected?bars.map(t=>{
      const x=(t-origin)*px
      return 'transparent '+x+'px,'+barColor+' '+x+'px '+(x+1)+'px,transparent '+(x+1)+'px'
    }).join(','):''
    for(const lane of document.querySelectorAll<HTMLElement>('#desk .lane')){
      if(grid&&detected){
        lane.style.backgroundImage='linear-gradient(to right,'+markers+')'
        lane.style.backgroundSize='100% 100%'
        lane.style.backgroundPosition='0 0'
        continue
      }
      lane.style.backgroundImage=grid?'linear-gradient(to right,'+barColor+' 1px,transparent 1px)'+(beat*px>=8?',linear-gradient(to right,#82ebc019 1px,transparent 1px)':''):''
      lane.style.backgroundSize=grid?bar*px+'px 100%, '+beat*px+'px 100%':''
      lane.style.backgroundPosition=grid?(offset-origin)*px+'px 0':''
    }
    if(grid){
      const stride=Math.max(1,Math.ceil(50/(bar*px)))
      for(let n=0;n<bars.length;n+=stride){
        const label=document.createElement('span')
        label.style.left=(bars[n]-origin)*px+'px'
        label.className='barNumber'
        label.textContent=String(n+1)
        el('ticks').append(label)
      }
    }
    const lane=el('chordLane')
    lane.replaceChildren()
    el('chordRow').hidden=!chords.length||!enabled('chords')
    let lastLabel=-100
    if(!el('chordRow').hidden)for(const [start,end,name] of chords){
      const block=document.createElement('span')
      if(end<=origin||start>=origin+width/px)continue
      const left=(start-origin)*px
      block.style.left=left+'px'
      block.style.width=(end-start)*px+'px'
      block.title=name+' · '+clock(start,true)
      lane.append(block)
      if(Math.max(0,left)>=lastLabel+6){
        const label=document.createElement('small')
        label.style.left=(Math.max(0,left)+3)+'px'
        label.textContent=name
        lane.append(label)
        lastLabel=Math.max(0,left)+name.length*8+3
      }
    }
    document.querySelectorAll<HTMLCanvasElement>('.track canvas').forEach((canvas,i)=>{
      const notes=map[session.tracks[i].id]?.result.notes
      canvas.title=''
      canvas.onmousemove=null
      if(!notes?.length||!enabled('notes'))return
      canvas.onmousemove=e=>{
        const t=origin+e.offsetX/px
        canvas.title=[clock(t,true),notes.filter(n=>n[0]<=t&&n[1]>t).map(noteName).join(' ')].filter(Boolean).join(' · ')
      }
      const ctx=canvas.getContext('2d')!
      ctx.save()
      ctx.scale(devicePixelRatio,devicePixelRatio)
      ctx.font='11px Consolas'
      const low=notes.reduce((a,n)=>Math.min(a,pitch(n[2])),Infinity)
      const high=notes.reduce((a,n)=>Math.max(a,pitch(n[2])),-Infinity)
      for(const n of notes){
        const [start,end,name]=n
        const x=(start-origin)*px,w=(end-start)*px
        ctx.fillStyle='#91f1ce'
        const y=5+18*(high-pitch(name))/Math.max(1,high-low)
        ctx.fillRect(x,y,Math.max(1,w-1),3)
        if(w>name.length*7+2)ctx.fillText(noteName(n),x+1,y+14)
      }
      ctx.restore()
    })
    musicPosition(time)
  }
  let currentCell:HTMLElement|null=null
  let cells:{start:number,end:number,cell:HTMLElement,starts:number[]}[]=[]
  let activeBeat:HTMLElement|null=null
  let currentEvent=-1
  let activeNotes:HTMLElement[]=[]
  let noteAttacks:Attack[]=[]
  let workspaceProject:string|null=null
  let currentView:WorkspaceView='mixer'
  function setView(view:WorkspaceView){
    currentView=view
    const mixer=view==='mixer', open=view==='sheet'
    for(const name of ['mixer','overview','sheet'])el(name+'Toggle').setAttribute('aria-pressed',String(name===view))
    el('workspace').classList.toggle('analyzingView',!mixer)
    el('analysisToggle').setAttribute('aria-pressed',String(!mixer))
    el('views').hidden=el('analysisRow').hidden=mixer
    el('analysisOverview').hidden=view!=='overview'
    el('layers').hidden=view==='overview'
    el('sheetControls').hidden=!open
    el('sheetPanel').hidden=!open
    el('liveHarmony').hidden=!mixer
    el('desk').hidden=!mixer
    if(!open){
      el('sheetBars').replaceChildren()
      cells=[]
      activeNotes=[]
      noteAttacks=[]
      activeBeat=currentCell=null
    }
  }
  function seek(t:number){transport(null,Math.ceil(t*session.rate))}
  function jump(direction:number){
    const events=activeChords
    const target=direction>0?events.find(e=>e[0]>time+.04):events.findLast(e=>e[0]<time-.04)
    if(target)seek(target[0])
  }
  el('prevChord').onclick=()=>jump(-1)
  el('nextChord').onclick=()=>jump(1)
  el('analysisToggle').onclick=()=>el('overviewToggle').click()
  for(const name of ['mixer','overview','sheet'] as const){
    el(name+'Toggle').onclick=()=>{
      if(enabled(name))return
      setView(name)
      document.querySelector('main')!.scrollTop=0
      draw()
    }
  }
  function showOverview(map:AnalysisMap, music:Overrides, timingSource?:string){
    const target=session.tracks.find(t=>t.id===source.value)
    if(!target)return
    const entry=map[target.id]
    const dash='\u2014'
    text('reportName',target.name)
    text('reportLength',clock(target.frames/session.rate))
    const metrics=[
      ['Tempo',music.bpm?music.bpm+' BPM':dash],
      ['Key',music.key||dash],
      ['Meter',entry&&(music.bpm||entry.overrides.meter)?music.meter||dash:dash],
      ['Tuning',music.tuning?'A4 '+music.tuning+' Hz':dash]
    ]
    el('reportMetrics').replaceChildren(...metrics.map(([label,value])=>{
      const box=document.createElement('div'),caption=document.createElement('small'),number=document.createElement('b')
      caption.textContent=label
      number.textContent=value
      box.append(caption,number)
      return box
    }))
    const detail=!target.frames?'This track is offline.':!entry?
      'Choose Analyze track to detect tempo, key, chords or notes for this track.':
      [entry.reference?'Project timing reference':timingSource?'Timing from '+timingSource:'Independent timing',
       entry.result.beats?.length?entry.result.beats.length+' beats':'',
       entry.result.chords?.length?entry.result.chords.length+' chord regions':'',
       entry.result.notes?.length?entry.result.notes.length+' notes':'',
       Object.keys(entry.overrides).length?'Manual settings applied':''].filter(Boolean).join('  \u00b7  ')
    text('reportDetail',detail)
    text('reportCount',session.tracks.filter(t=>map[t.id]).length+' of '+session.tracks.length+' analyzed')
    const list=el('reportTracks')
    const focused=list.contains(document.activeElement)
    list.replaceChildren(...session.tracks.map((t,i)=>{
      const button=document.createElement('button'), result=map[t.id]?.result
      const summary=trackMusic(map,t.id).music
      button.className='reportRow'
      button.style.setProperty('--color',trackColor(i))
      button.setAttribute('aria-pressed',String(t.id===target.id))
      button.title=t.name
      const values=[t.name,summary.bpm?summary.bpm+' BPM':dash,summary.key||dash,
        result?.chords?.length??dash,result?.notes?.length??dash]
      values.forEach((value,j)=>{
        const cell=document.createElement('span')
        if(!j)cell.style.paddingLeft=Math.min(depths[i]||0,4)*10+'px'
        cell.textContent=String(value)
        button.append(cell)
      })
      button.onclick=()=>{
        source.value=t.id
        source.dispatchEvent(new Event('change'))
      }
      return button
    }))
    if(focused)list.querySelector<HTMLElement>('[aria-pressed=true]')?.focus({preventScroll:true})
  }
  function highlightMeasure(t:number){
    const measure=cells.find(c=>c.start<=t&&t<c.end)
    const active=measure?.cell||null
    const beat=measure?.starts.length?measure.cell.querySelector<HTMLElement>('[data-beat="'+beatIndex(measure.starts,t)+'"]'):null
    if(activeBeat!==beat){
      activeBeat?.classList.remove('playingBeat')
      activeBeat=beat
      activeBeat?.classList.add('playingBeat')
    }
    const playing=playingAttacks(noteAttacks,t)
    for(const n of activeNotes)if(!playing.includes(n))n.classList.remove('playingNote')
    for(const n of playing)if(!activeNotes.includes(n))n.classList.add('playingNote')
    activeNotes=playing
    if(active!==currentCell){
      currentEvent=-2
      currentCell?.classList.remove('playingBar')
      currentCell=active
      active?.classList.add('playingBar')
      if(active&&input('followChord').checked)active.scrollIntoView({block:'nearest'})
    }
    const chords=activeChords
    const index=chords.findIndex(([start,end])=>start<=t&&t<end)
    if(currentEvent!==index){
      currentEvent=index
      el('sheetBars').querySelectorAll('.playingChord').forEach(b=>b.classList.remove('playingChord'))
      if(index>=0)active?.querySelectorAll('[data-event="'+index+'"]').forEach(b=>b.classList.add('playingChord'))
    }
  }
  function renderSheet(events:TimedLabel[],notes:TimedLabel[],bars:number[],length:number,ending:number,mode:string,numbered:boolean,detected:number[]|undefined,step:number,count:number){
    const container=el('sheetBars')
    container.replaceChildren()
    text('sheetTiming',mode)
    currentCell=null
    currentEvent=-1
    cells=[]
    noteAttacks=[]
    activeNotes=[]
    // Keep beat continuations at performed times. Only the original attack
    // button follows playback, even when the playhead crosses a bar line.
    const labelOverride=assigned.hidden?'':assigned.value
    const ends=latestEnds(notes),attacks=attackEnds(notes)
    const add=(start:number,end:number,label:string,numberedBar=false)=>{
      if(end<=start)return
      const cell=document.createElement('div')
      cell.className='measure'
      const heading=document.createElement('button')
      heading.className='measureTime'
      heading.textContent=label+'  ·  '+clock(start,true)
      heading.onclick=()=>seek(start)
      cell.append(heading)
      const starts=numberedBar&&enabled('beats')?measureBeats(start,end,detected,step,count):[]
      const columns=starts.map((t,j)=>{
        const column=document.createElement('div')
        column.dataset.beat=String(j)
        const marker=document.createElement('button')
        marker.className='beatNumber'
        marker.textContent=String(j+1)
        marker.title='Beat '+(j+1)+' · '+clock(t,true)
        marker.setAttribute('aria-label','Measure '+label+', beat '+(j+1))
        marker.onclick=()=>seek(t)
        column.append(marker)
        return column
      })
      if(columns.length){
        const grid=document.createElement('div')
        grid.className='sheetGrid'
        grid.style.gridTemplateColumns='repeat('+columns.length+',minmax(0,1fr))'
        grid.append(...columns)
        cell.append(grid)
        if(columns.length>5)cell.classList.add('wideMeasure')
      }
      events.forEach(([a,b,name],i)=>{
        if(a>=end||b<=start)return
        const button=document.createElement('button')
        button.dataset.event=String(i)
        button.textContent=name
        button.title=(a<start?'Continues from ':'Starts at ')+clock(a,true)
        button.classList.toggle('continuation',a<start)
        button.onclick=()=>seek(Math.max(a,start))
        const slot=columns[beatIndex(starts,Math.max(start,a))]
        if(slot){
          let chordRow=slot.querySelector('.beatChords')
          if(!chordRow){
            chordRow=document.createElement('div')
            chordRow.className='beatChords'
            slot.append(chordRow)
          }
          chordRow.append(button)
        }
        else cell.append(button)
      })
      if(notes.length){
        const groups=notesByBeat(notes,starts.length?starts:[start],end,ends)
        groups.forEach((group,j)=>{
          const row=document.createElement('div')
          row.className='beatNotes'
          for(const {index,held} of group){
            const [a,,,part]=notes[index],name=noteName(notes[index])
            const button=document.createElement('button')
            button.dataset.note=String(index)
            if(!held)noteAttacks.push({start:a,end:attacks[index],button})
            button.textContent=held?'–'+name:name
            button.classList.toggle('heldNote',held)
            const label=labelOverride||part
            button.title=(label?instrumentName(label)+' · ':'')+(held?'Held from ':'Starts at ')+clock(a,true)+' · '+name
            button.setAttribute('aria-label',name+(held?', sustained':'')+', '+clock(a,true))
            button.onclick=()=>seek(a)
            row.append(button)
          }
          if(columns[j]||group.length)(columns[j]||cell).append(row)
        })
      }
      if(cell.children.length===1)cell.append('—')
      cells.push({start,end,cell,starts})
      container.append(cell)
    }
    if(!numbered||!bars.length){
      for(let t=0;t<length;t+=5)add(t,Math.min(t+5,length),'Time')
      return
    }
    add(0,bars[0],'Intro')
    bars.forEach((t,i)=>add(t,bars[i+1]??ending,String(i+1),true))
    add(ending,length,'Tail')
    noteAttacks.sort((a,b)=>a.start-b.start)
  }
  source.onchange=()=>{
    const i=session.tracks.findIndex(t=>t.id===source.value)
    if(i<0)return
    revealTrack(i)
    foldRows()
    selectTrack(i)
    draw()
  }
  for(const id of ['beats','chords','notes']){
    const button=el(id+'Toggle')
    button.onclick=()=>{button.setAttribute('aria-pressed',String(!enabled(id)));draw()}
  }
  const mode=el('timingMode') as HTMLSelectElement
  function timingControls(){
    const follow=mode.value==='inherit'
    const ref=session.tracks.find(t=>session.analysis[t.id]?.reference)
    tasks.tempo.checked=!follow
    tasks.tempo.disabled=ref?.id===track.value
    for(const id of ['manualBpm','manualOffset','manualMeter'])input(id).disabled=follow
    text('timingHint',tasks.tempo.disabled&&mode.value==='project'
      ?'Tempo is required for the current project timing source. You can set BPM below.'
      :follow
      ?ref?'Following '+ref.name+'. Select Tempo to analyze this track independently.':'Select Tempo for this track, or choose a project timing source above.'
      :mode.value==='project'?'This grid sets the beats and bars for tracks following the project.':'Only this track uses its own beat and bar estimates.')
  }
  mode.onchange=timingControls
  tasks.tempo.onchange=()=>{
    mode.value=tasks.tempo.checked?'independent':'inherit'
    timingControls()
  }
  function populate(){
    const saved=session.analysis[track.value], settings=saved?.overrides||{}
    const first=!Object.values(session.analysis).some(a=>a.reference)
    const original=session.tracks.find(t=>t.kind==='import'&&!t.group&&t.frames)
    const project=saved?.reference||(first&&original?.id===track.value)
    mode.options[0].disabled=!!saved?.reference
    mode.value=saved?.independent?'independent':project?'project':'inherit'
    const choice=session.tracks.find(t=>t.id===track.value)?.instrument
    const guitar=/guitar/i.test(choice||track.selectedOptions[0]?.text||'')
    for(const [task,box] of Object.entries(tasks)){
      box.checked=saved?saved.tasks.includes(task):project?task!=='notes':guitar?task==='harmony':task==='notes'
    }
    timingControls()
    noteEngine.value=saved?.variant||(!problems.large?'large':!problems.medium?'medium':'classic')
    if(choice&&!saved)tasks.notes.checked=true
    if(choice&&specialists[noteEngine.value]&&specialists[noteEngine.value].instrument!==choice)
      noteEngine.value=!problems.large?'large':!problems.medium?'medium':'classic'
    instrument.value=choice||saved?.instrument||'auto'
    if(!instrument.value)instrument.value='auto'
    noteControls()
    input('manualBpm').value=String(settings.bpm??'')
    input('manualOffset').value=String(settings.offset??'')
    input('manualTuning').value=String(settings.tuning??'')
    key.value=settings.key||''
    input('manualMeter').value=settings.meter||''
    engine.value=available&&saved?.neural!==false?'neural':'classic'
    const result=saved?.result
    const specialist=specialists[saved?.variant||'']
    const estimateLabel=specialist?.label||(saved?.instrument?
      'MuScriptor '+instrumentName(saved.variant||'medium')+' - '+instrumentName(saved.instrument):
      saved?.neural?'Neural':'Built-in')
    text('estimates',result?estimateLabel+' · Track estimate · '+[describe(result),(result.noteDevice||result.device)?.toUpperCase(),result.downbeats?.length&&result.downbeats.length+' downbeats',result.spectralKey&&result.spectralKey!==result.key&&'Spectral key '+result.spectralKey,result.chords&&result.chords.length+' chord regions',result.notes&&result.notes.length+' notes'].filter(Boolean).join(' · '):'')
    text('analysisRun',saved?'Reanalyze':'Analyze')
    text('analysisStatus',saved?'Run again without using the cache. Manual settings stay in effect.':'Only this track will be analyzed.')
  }
  track.onchange=populate
  el('analyze').onclick=async()=>{
    if(analyzing||busy||separating||dialog.open)return
    try{
      const status=await api.transcription_status()
      problems=status.problems
      specialists=status.specialists
      noteEngine.querySelectorAll('[data-specialist]').forEach(option=>option.remove())
      for(const [id,spec] of Object.entries(specialists)){
        const option=new Option(spec.label+' - '+instrumentName(spec.instrument),id)
        option.dataset.specialist=id
        noteEngine.add(option)
      }
      instrument.replaceChildren(...status.instruments.map(id=>new Option(instrumentName(id),id)))
    }catch(e){problems={large:String(e),medium:String(e)}}
    if(analyzing||busy||separating||dialog.open)return
    track.replaceChildren(...session.tracks.filter(t=>t.frames).map(t=>new Option(t.name,t.id)))
    if(session.tracks[selectedIndex()]?.frames)track.value=selectedId
    populate()
    dialog.showModal()
  }
  el('analysisClose').onclick=()=>dialog.close()
  const cancel=input('analysisCancel')
  let pending:Promise<unknown>|null=null
  cancelAnalysis=async()=>{
    const task=pending
    if(!task)return
    cancel.disabled=true
    text('analysisName','Cancelling analysis...')
    try{
      await api.analysis_cancel()
      await task.catch(()=>{})
    }catch(e){
      cancel.disabled=false
      text('analysisName','Could not cancel analysis')
      throw e
    }
  }
  cancel.onclick=()=>cancelAnalysis().catch(error)
  el('analysisForm').onsubmit=async e=>{
    e.preventDefault()
    if(analyzing||busy||separating||!dialog.open)return
    const force=!!session.analysis[track.value]
    const selected=Object.keys(tasks).filter(k=>tasks[k as keyof typeof tasks].checked)
    if(!selected.length)return text('analysisStatus','Choose at least one analysis.')
    const useModel=tasks.notes.checked&&noteEngine.value!=='classic'
    const noteInstrument=specialists[noteEngine.value]?.instrument||instrument.value
    const noteProblem=problems[noteEngine.value]
    if(useModel&&noteProblem)return text('analysisStatus',noteProblem)
    const overrides:Overrides={}
    if(!input('manualMeter').disabled&&input('manualMeter').value)overrides.meter=input('manualMeter').value
    if(key.value)overrides.key=key.value
    for(const k of ['bpm','offset','tuning'] as const){
      const field=input('manual'+k[0].toUpperCase()+k.slice(1))
      if(!field.disabled&&field.value)overrides[k]=Number(field.value)
    }
    const project=session.project!,id=track.value,name=track.selectedOptions[0].text
    const before={selected:selectedId,source:source.value,view:currentView}
    analyzing=true
    input('analyze').disabled=true
    cancel.disabled=false
    dialog.close()
    text('analysisName','Analyzing '+name)
    el('analysisName').title=name
    el('analysisJob').hidden=false
    const start=performance.now()
    const elapsed=()=>text('analysisElapsed',clock((performance.now()-start)/1000))
    elapsed()
    const timer=window.setInterval(elapsed,500)
    try{
      const task=api.analyze_track(project,id,selected,overrides,mode.value==='project',engine.value==='neural',force,mode.value==='independent',useModel?noteInstrument:null,noteEngine.value)
      pending=task
      const response=await task
      if(session.project===project&&session.tracks.some(t=>t.id===id)){
        const current=source.value
        const follow=before.selected===selectedId&&current===before.source&&before.view===currentView
        session.analysis=response.data
        updateMusicSelection()
        if(follow&&id!==selectedId){
          const index=session.tracks.findIndex(t=>t.id===id)
          revealTrack(index)
          foldRows()
          selectTrack(index)
        }else if(follow)source.value=id
        else if(response.data[current])source.value=current
        draw()
      }
      notifyUser((response.cached?'Loaded saved analysis for ':'Analysis complete for ')+name)
    }catch(e){
      if(cancel.disabled)notifyUser('Analysis cancelled')
      else error(e)
    }finally{
      clearInterval(timer)
      pending=null
      analyzing=false
      el('analysisJob').hidden=true
      input('analyze').disabled=separating||!session.tracks[selectedIndex()]?.frames
    }
  }
}
