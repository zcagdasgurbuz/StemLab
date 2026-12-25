type Overrides={bpm?:number,key?:string,tuning?:number,offset?:number,meter?:string}
type TimedLabel=[number,number,string]
type AnalysisMap=Record<string,{tasks:string[],overrides:Overrides,reference:boolean,
  result:Overrides & {notes?:TimedLabel[],chords?:TimedLabel[]}}>
let updateMusicSelection=()=>{},drawMusic=()=>{},musicPosition=(_seconds:number)=>{}

function bindAnalysis(){
  const dialog=el('analysisPanel') as HTMLDialogElement
  const source=el('musicSource') as HTMLSelectElement
  const track=el('analysisTrack') as HTMLSelectElement
  const fields=el('analysisFields') as HTMLFieldSetElement
  const input=(id:string)=>el(id) as HTMLInputElement
  const tasks={tempo:input('taskTempo'),harmony:input('taskHarmony'),notes:input('taskNotes')}
  const key=el('manualKey') as HTMLSelectElement
  for(const mode of ['major','minor'])for(const root of 'C C# D D# E F F# G G# A A# B'.split(' ')){
    const name=root+' '+mode
    key.add(new Option(name,name))
  }
  let previous:AnalysisMap, time=0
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
    const current=session.analysis?.[source.value]?.result
    const chord=enabled('chords')?at(current?.chords,t):''
    const selectedNotes=session.analysis?.[selectedId]?.result.notes
    const note=enabled('notes')?at(selectedNotes,t):''
    const label=[chord&&'Chord '+chord,note&&'Note '+note].filter(Boolean).join(' · ')
    if(el('liveHarmony').textContent!==label)text('liveHarmony',label)
  }
  updateMusicSelection=()=>{
    const map=session.analysis||{}
    el('musicBar').hidden=!session.length
    if(!session.length)el('chordRow').hidden=true
    if(previous!==map){
      previous=map
      const old=source.value
      const analyzed=session.tracks.filter(t=>map[t.id])
      source.replaceChildren(...analyzed.map(t=>new Option((map[t.id].reference?'Song · ':'')+t.name,t.id)))
      source.value=analyzed.find(t=>map[t.id].reference)?.id||analyzed.find(t=>t.id===old)?.id||analyzed[0]?.id||''
    }
    input('analyze').disabled=separating||!session.length
    musicPosition(time)
  }
  drawMusic=()=>{
    const map=session.analysis||{}, entry=map[source.value]
    const music={meter:'4/4',...entry?.result,...entry?.overrides}
    const duration=session.length/session.rate
    const width=el('ticks').clientWidth
    const chords=music.chords||[]
    const hasNotes=session.tracks.some(t=>map[t.id]?.result.notes?.length)
    source.hidden=!entry
    source.title=source.selectedOptions[0]?.text||''
    el('beatsToggle').hidden=!music.bpm
    el('chordsToggle').hidden=!chords.length
    el('notesToggle').hidden=!hasNotes
    const summary=describe(music)
    text('musicSummary',entry?(summary==='4/4'&&!music.bpm?(music.notes?.length?music.notes.length+' notes':'No clear estimate'):summary):'Find tempo, key, chords or notes')
    el('musicSummary').title=entry?'Estimates with manual settings applied. Meter is set manually.':''
    const grid=music.bpm&&enabled('beats')
    const [num,den]=music.meter.split('/').map(Number)
    const beat=60/(music.bpm||120)*4/den, bar=num*beat
    const offset=music.offset||0
    const px=width/duration
    for(const lane of document.querySelectorAll<HTMLElement>('#desk .lane')){
      lane.style.backgroundImage=grid?'linear-gradient(to right,#82ebc044 1px,transparent 1px)'+(beat*px>=5?',linear-gradient(to right,#82ebc019 1px,transparent 1px)':''):''
      lane.style.backgroundSize=grid?bar*px+'px 100%, '+beat*px+'px 100%':''
      lane.style.backgroundPosition=grid?offset*px+'px 0':''
    }
    if(grid){
      const stride=Math.max(1,Math.ceil(50/(bar*px)))
      for(let n=0;offset+n*bar<duration;n+=stride){
        const label=document.createElement('span')
        label.style.left=(offset+n*bar)*px+'px'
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
      block.style.left=start*px+'px'
      block.style.width=(end-start)*px+'px'
      block.title=name+' · '+clock(start,true)
      lane.append(block)
      if(start*px>=lastLabel+6){
        const label=document.createElement('small')
        label.style.left=(start*px+3)+'px'
        label.textContent=name
        lane.append(label)
        lastLabel=start*px+name.length*8+3
      }
    }
    document.querySelectorAll<HTMLCanvasElement>('.track canvas').forEach((canvas,i)=>{
      const notes=map[session.tracks[i].id]?.result.notes
      canvas.title=''
      canvas.onmousemove=null
      if(!notes?.length||!enabled('notes'))return
      canvas.onmousemove=e=>{
        const t=e.offsetX/px
        canvas.title=[clock(t,true),at(notes,t)].filter(Boolean).join(' · ')
      }
      const ctx=canvas.getContext('2d')!
      ctx.save()
      ctx.scale(devicePixelRatio,devicePixelRatio)
      ctx.font='11px Consolas'
      const low=notes.reduce((a,n)=>Math.min(a,pitch(n[2])),Infinity)
      const high=notes.reduce((a,n)=>Math.max(a,pitch(n[2])),-Infinity)
      for(const [start,end,name] of notes){
        const x=start*px,w=(end-start)*px
        ctx.fillStyle='#91f1ce'
        const y=5+18*(high-pitch(name))/Math.max(1,high-low)
        ctx.fillRect(x,y,Math.max(1,w-1),3)
        if(w>name.length*7+2)ctx.fillText(name,x+1,y+14)
      }
      ctx.restore()
    })
    musicPosition(time)
  }
  source.onchange=draw
  for(const id of ['beats','chords','notes']){
    const button=el(id+'Toggle')
    button.onclick=()=>{button.setAttribute('aria-pressed',String(!enabled(id)));draw()}
  }
  function populate(){
    const saved=session.analysis[track.value], settings=saved?.overrides||{}
    const first=!Object.values(session.analysis).some(a=>a.reference)
    input('songReference').checked=saved?.reference??first
    for(const [task,box] of Object.entries(tasks))box.checked=saved?saved.tasks.includes(task):(task==='notes'?!first:first)
    input('manualBpm').value=String(settings.bpm??'')
    input('manualOffset').value=String(settings.offset??'')
    input('manualTuning').value=String(settings.tuning??'')
    key.value=settings.key||''
    input('manualMeter').value=settings.meter||'4/4'
    const result=saved?.result
    text('estimates',result?'Detected · '+[describe(result),result.chords&&result.chords.length+' chord regions',result.notes&&result.notes.length+' notes'].filter(Boolean).join(' · '):'')
    text('analysisStatus','Runs locally on the original audio.')
  }
  track.onchange=populate
  el('analyze').onclick=()=>{
    if(busy||separating)return
    track.replaceChildren(...session.tracks.filter(t=>t.frames).map(t=>new Option(t.name,t.id)))
    if(session.tracks[selectedIndex()]?.frames)track.value=selectedId
    populate()
    dialog.showModal()
  }
  dialog.oncancel=e=>{if(fields.disabled)e.preventDefault()}
  el('analysisClose').onclick=()=>dialog.close()
  el('analysisCancel').onclick=()=>api.analysis_cancel().catch(error)
  el('analysisForm').onsubmit=async e=>{
    e.preventDefault()
    const selected=Object.keys(tasks).filter(k=>tasks[k as keyof typeof tasks].checked)
    if(!selected.length)return text('analysisStatus','Choose at least one analysis.')
    const overrides:Overrides={meter:input('manualMeter').value}
    if(key.value)overrides.key=key.value
    for(const k of ['bpm','offset','tuning'] as const){
      const field=input('manual'+k[0].toUpperCase()+k.slice(1))
      if(field.value)overrides[k]=Number(field.value)
    }
    fields.disabled=input('analysisClose').disabled=true
    el('analysisCancel').hidden=false
    el('analysisRun').hidden=true
    text('analysisStatus','Analyzing locally…')
    const current=session
    try{
      const response=await api.analyze_track(session.project!,track.value,selected,overrides,input('songReference').checked)
      if(session!==current){text('analysisStatus','Project changed. Reopen Analyze.');return}
      session.analysis=response.data
      updateMusicSelection()
      source.value=response.data[track.value].reference?track.value:
        session.tracks.find(t=>response.data[t.id]?.reference)?.id||track.value
      const index=session.tracks.findIndex(t=>t.id===track.value)
      revealTrack(index)
      foldRows()
      selectTrack(index)
      draw()
      dialog.close()
      text('message',response.cached?'Loaded saved analysis':'Analysis saved locally')
    }catch(e){text('analysisStatus',String(e))}
    finally{
      fields.disabled=input('analysisClose').disabled=false
      el('analysisCancel').hidden=true
      el('analysisRun').hidden=false
    }
  }
}
