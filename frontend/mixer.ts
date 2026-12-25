type Setting = { mute:boolean, solo:boolean, gain:number, pan:number }
type Project = {id:string,name:string,legacy?:boolean}
type Lists = {projects:Project[],trash:Project[]}
type Session = Lists & { analysis:AnalysisMap, project:string|null, idle:number, buffer:number, offline:string[], rate:number, length:number, settings:Setting[], tracks:{id:string,name:string,frames:number,instrument?:string|null,color?:string|null,kind?:string,parent?:string|null,group:string|null,source?:boolean,peaks:number[]}[] }
type CountIn = {bpm:number,meter:string,bars:number}
type State = { countIn?:number, undo?:string, redo?:string, playing:boolean, frame:number, peak:number, underruns:number, latency?:number|null }
let separating=false,analyzing=false
let selectSource:(i:number)=>void
interface Bridge {
  set_instrument(key:string,track:string,instrument:string):Promise<void>
  transcription_status():Promise<{problems:Record<string,string>,instruments:string[],specialists:SpecialistMap}>
  analysis_available():Promise<boolean>
  analyze_track(key:string,track:string,tasks:string[],overrides:Overrides,reference:boolean,neural:boolean,force:boolean,independent:boolean,instrument:string|null,variant:string):Promise<{data:AnalysisMap,cached:boolean}>
  analysis_cancel():Promise<void>
  trash_preview(key:string|null):Promise<TrashPlan>
  trash_delete(key:string|null,preview:TrashPlan):Promise<{removed:number,failed:number,lists:Lists}>
  storage_report():Promise<StorageReport>
  storage_cleanup(preview:Record<string,string>):Promise<{removed:number,failed:number}>
  track_edit(key:string,ids:string[],action:string,name:string,color:string|null,levels:boolean):Promise<{session:Session,selected:string|null}>
  export_tab(score:TabScore|MultiScore):Promise<string|null>
  export_audio(key:string,ids:string[],mode:string,fmt:string,subtype:string,levels:boolean,name:string,peakMode:string,targetDb:number):Promise<string[]|null>
  reorder(key:string,ids:string[],moved:string,group:string|null):Promise<void>
  split_start(id:string,names:string[],params:Record<string,number>):Promise<void>
  split_cancel():Promise<void>
  split_finish():Promise<Pick<Session,'tracks'|'settings'>>
  model_folder(index:number|null):Promise<void>
  model_link(key:string):Promise<void>
  model_catalog():Promise<Catalog>
  model_install(key:string):Promise<void>
  model_load(key:string, device:string):Promise<void>
  model_unload():Promise<void>
  model_status():Promise<ModelState>
  model_memory():Promise<{name:string,used:number,total:number}|null>
  startup(): Promise<Session>
  project(action:string,value:string): Promise<Session|Lists>
  set_idle(minutes:number):Promise<void>
  save(key:string, ids:string[], settings:Setting[]): Promise<void>
  finish_close(): Promise<void>
  choose(): Promise<Session|null>
  mix(values:Setting[],gesture:number): Promise<void>
  history_step(key:string,direction:string): Promise<{label:string,session:Session}|null>
  transport(play:boolean|null, frame:number|null, countIn:CountIn|null): Promise<State>
  set_buffer(frames:number): Promise<void>
  status(): Promise<State>
}
// Piecewise fader taper. Unity is at 75% and the bottom detent is silence.
const position = [0, 10, 30, 75, 100]
const decibels = [-60, -30, -15, 0, 6]
function taper(value:number, from:number[], to:number[]){
  let i=1
  while(i<from.length-1 && value>from[i])i++
  const fraction=(value-from[i-1])/(from[i]-from[i-1])
  return to[i-1]+fraction*(to[i]-to[i-1])
}
const el = (id:string) => document.getElementById(id)!
const colors = ['#a4adc1','#71e1bb','#ba9cfb','#f1b476','#83c9ff','#f58ea7']
let api:Bridge, session:Session, mix:Setting[], playing=false, busy=false
let queue = Promise.resolve(), revision=0
const text = (id:string, value:string) => {el(id).textContent=value}
function error(e:unknown){text('message',String(e).slice(0,160))}
function command(action:()=>Promise<void>){
  queue=queue.then(action).catch(error)
}
function clock(s:number, decimal=false){
  const tenths=Math.floor(s*10)
  return Math.floor(tenths/600)+':'+String(Math.floor(tenths/10)%60).padStart(2,'0')+(decimal?'.'+tenths%10:'')
}
function historyButtons(s:State){
  el('history').hidden=!session?.project
  for(const id of ['undo','redo'] as const){
    const button=el(id) as HTMLButtonElement
    const label=s[id]
    button.disabled=separating||(!label&&!(id==='undo'&&dirty))
    button.title=(id==='undo'?'Undo ':'Redo ')+(label||'')+(id==='undo'?' (Ctrl+Z)':' (Ctrl+Y)')
  }
}
async function historyStep(direction:string){
  if(busy||!session?.project||separating||document.querySelector('dialog[open]'))return
  busy=true
  el('desk').inert=true
  el('history').inert=true
  try{
    await queue
    await flush()
    const result=await api.history_step(session.project,direction)
    if(result){
      const main=document.querySelector('main')!,scroll=main.scrollTop
      load(result.session,structuredClone(result.session.settings))
      main.scrollTop=scroll
      text('message',(direction==='undo'?'Undid ':'Redid ')+result.label)
    }
    state(await api.status())
  }catch(e){error(e)}
  finally{
    el('desk').inert=false
    el('history').inert=false
    busy=false
    if(closing)requestClose()
  }
}
let countBars=0, remainingBeats=0
const manualCount={bpm:120,meter:'4/4'}
function countTiming(map:AnalysisMap,id:string){
  const source=map[id]?id:Object.keys(map).find(key=>map[key].reference)||''
  const {music}=trackMusic(map,source)
  if(!music.bpm||music.bpm<20||music.bpm>400)return null
  return {bpm:music.bpm,meter:music.meter}
}
function showCount(){
  const button=el('countButton')
  button.classList.toggle('on',!!countBars||!!remainingBeats)
  button.classList.toggle('counting',!!remainingBeats)
  button.textContent=remainingBeats?String(remainingBeats):countBars?countBars===1?'1 bar':'2 bars':'Count-in'
  button.setAttribute('aria-label','Count-in settings, '+(remainingBeats?remainingBeats+' beats left':countBars?button.textContent:'off'))
}
function countSettings():CountIn|null{
  const timing=countTiming(session.analysis||{},selectedId)
  const auto=el('countAuto') as HTMLInputElement
  return countBars?{bars:countBars,...(auto.checked&&timing?timing:manualCount)}:null
}
function bindCountIn(){
  const auto=el('countAuto') as HTMLInputElement
  const bpm=el('countBpm') as HTMLInputElement
  const meter=el('countMeter') as HTMLSelectElement
  const panel=el('countOptions')
  for(const option of (el('manualMeter') as HTMLSelectElement).options){
    if(option.value)meter.add(new Option(option.value,option.value))
  }
  function update(){
    const timing=countTiming(session.analysis||{},selectedId)
    el('countAutoLabel').hidden=!timing
    const follow=!!timing&&auto.checked
    bpm.disabled=meter.disabled=follow
    const value=follow?timing:manualCount
    bpm.value=String(value.bpm)
    meter.value=value.meter
    text('countHint',follow?'Using the analysis grid. Uncheck to set your own tempo.':
      timing?'Manual timing for the count-in only.':'No analyzed tempo. Set BPM and meter here or run Analyze.')
    for(const button of panel.querySelectorAll<HTMLButtonElement>('button[data-bars]'))
      button.setAttribute('aria-pressed',String(Number(button.dataset.bars)===countBars))
    showCount()
  }
  auto.onchange=update
  bpm.onchange=()=>{
    if(bpm.checkValidity()&&bpm.value)manualCount.bpm=bpm.valueAsNumber
    bpm.value=String(manualCount.bpm)
  }
  meter.onchange=()=>{manualCount.meter=meter.value}
  panel.addEventListener('beforetoggle',e=>{if((e as ToggleEvent).newState==='open')update()})
  for(const button of panel.querySelectorAll<HTMLButtonElement>('button[data-bars]')){
    button.onclick=()=>{
      countBars=Number(button.dataset.bars)
      update()
      panel.hidePopover()
      el('play').focus()
    }
  }
}
function state(s:State){
  historyButtons(s)
  playing=s.playing
  if(remainingBeats!==(s.countIn||0)){
    remainingBeats=s.countIn||0
    showCount()
  }
  musicPosition(s.frame/session.rate)
  text('play',playing?'Ⅱ':'▶')
  text('now',clock(s.frame/session.rate,true))
  if(session.length)el('cursor').style.left='calc(var(--strip) + (100% - var(--strip)) * '+s.frame/session.length+')'
  const meter=el('meter').firstElementChild as HTMLElement
  meter.style.width=Math.min(100,100*s.peak)+'%'
  meter.style.background=s.peak>1?'#ff8465':'var(--mint)'
  const buffer=el('buffer') as HTMLSelectElement
  buffer.disabled=playing
  text('hint',playing?'Pause to change buffer size.':'Larger buffers can reduce pops.')
  text('latency',s.latency?'Output latency · '+s.latency+' ms':'')
  text('drops',s.underruns?'Underruns '+s.underruns:'')
}
function transport(play:boolean|null, frame:number|null=null){
  if(!session?.length||busy)return
  revision++
  const lead=play?countSettings():null
  command(async()=>{state(await api.transport(play,frame,lead)); revision++})
}
function draw(){
  if(!session?.length)return
  if(!el("sheetPanel").hidden){drawMusic();return}
  const seconds=session.length/session.rate
  const step=[.1,.2,.5,1,2,5,10,15,20,30,60,120,300,600].find(v=>seconds/v<=el('ticks').clientWidth/56) || Math.ceil(seconds/10)
  el('desk').style.setProperty('--grid',100*step/seconds+'%')
  el('ticks').replaceChildren()
  for(let t=0;t<seconds*(1-46/el('ticks').clientWidth);t+=step){
    const tick=document.createElement('span')
    tick.style.left=100*t/seconds+'%'
    tick.textContent=clock(t,step<1)
    el('ticks').append(tick)
  }
  document.querySelectorAll<HTMLCanvasElement>('.track canvas').forEach((c,i)=>{
    c.width=Math.round(c.clientWidth*devicePixelRatio)
    const w=Math.round(c.width*session.tracks[i].frames/session.length)
    const h=c.height=Math.round(c.clientHeight*devicePixelRatio)
    const ctx=c.getContext('2d')!, peaks=session.tracks[i].peaks
    ctx.fillStyle=trackColor(i)
    const max=Math.max(.001,...peaks)
    for(let x=0;x<w;x++){
      const start=Math.floor(x*peaks.length/w), end=Math.ceil((x+1)*peaks.length/w)
      let peak=0
      for(let j=start;j<end;j++)peak=Math.max(peak,peaks[j])
      const height=Math.max(1,h*.82*peak/max)
      ctx.fillRect(x,(h-height)/2,1,height)
    }
  })
  drawMusic()
}
let nextGesture=0
function refresh(send=true,gesture?:number){
  const solo=mix.some(s=>s.solo)
  document.querySelectorAll('.track').forEach((row,i)=>{
    const s=mix[i]
    row.classList.toggle('quiet',s.mute||(solo&&!s.solo))
    for(const key of ['mute','solo'] as const){
      const btn=row.querySelector('.'+key)!
      btn.classList.toggle('on',s[key])
      btn.setAttribute('aria-pressed',String(s[key]))
    }
    const [gain,pan]=row.querySelectorAll('input')
    const [g,p]=row.querySelectorAll('output')
    gain.value=String(taper(s.gain,decibels,position))
    pan.value=String(Math.round(s.pan*100))
    g.value=s.gain===-60?'−∞ dB':s.gain.toFixed(1)+' dB'
    gain.setAttribute('aria-valuetext',g.value)
    p.value=s.pan===0?'C':Math.abs(Number(pan.value))+(s.pan<0?'L':'R')
  })
  if(send){
    const snapshot=structuredClone(mix)
    const token=gesture??++nextGesture
    command(()=>api.mix(snapshot,token))
    ;(el('undo') as HTMLButtonElement).disabled=separating
    ;(el('redo') as HTMLButtonElement).disabled=true
    dirty=true
    text('message','Saving…')
    clearTimeout(timer)
    timer=window.setTimeout(()=>command(flush),300)
  }
}
let previousSize='1024'
let inTrash=false
function projectList(target:string, projects:Project[]){
  const container=el(target)
  container.replaceChildren()
  if(!projects.length && target!=='quick'){
    const empty=document.createElement('small')
    empty.textContent=target==='results'?'No matching projects':'No recent projects'
    container.append(empty)
  }
  for(const project of projects){
    const button=document.createElement('button')
    button.innerHTML='<svg viewBox="0 0 24 24"><path d="M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4"/></svg>'
    const name=document.createElement('span')
    name.className='projectName'
    button.title=name.textContent=project.name
    button.append(name)
    if(project.id===session.project){
      button.classList.add('current')
      button.setAttribute('aria-current','page')
    }
    button.onclick=()=>{
      ;(el('library') as HTMLDialogElement).close()
      if(project.id!==session.project)openSession('open',project.id)
    }
    if(target!=='results'||!inTrash){
      container.append(button)
      continue
    }
    const row=document.createElement('div')
    row.className='projectRow'
    const action=document.createElement('button')
    action.className='projectAction'
    action.textContent='Restore'
    action.setAttribute('aria-label','Restore '+project.name)
    action.onclick=()=>openSession('restore',project.id)
    name.title=project.name
    row.append(name,action)
    container.append(row)
  }
}
function navigation(data:Session){
  el('workspace').hidden=!data.project
  el('welcome').hidden=!!data.project
  el('open').hidden=!data.project
  ;(el('closeProject') as HTMLButtonElement).disabled=!data.project
  text('title',data.projects.find(p=>p.id===data.project)?.name||'Projects')
  text('welcomeTitle',data.projects.length?'Open a project':'Create your first project')
  text('intro',data.projects.length?'Continue a recent mix or start a new one.':'Bring your stems together on one timeline.')
  el('pick').hidden=!data.projects.length&&!data.trash.length
  projectList('recentList',data.projects.slice(0,8))
  projectList('quick',data.project?[]:data.projects.slice(0,4))
  ;(el('idle') as HTMLSelectElement).value=String(data.idle)
  previousSize=String(data.buffer)
  ;(el('buffer') as HTMLSelectElement).value=previousSize
  document.querySelector('main')!.scrollTop=0
}
let selectedId='', dragging=-1, anchor=-1
const selection=new Set<string>()
function trackColor(i:number){return session.tracks[i].color||colors[i%colors.length]}
function selectedIndex(){
  return session.tracks.findIndex(t=>t.id===selectedId)
}
function updateSelection(){
  const track=session.tracks[selectedIndex()]
  const multi=selection.size>1
  text('selection',multi?selection.size+' selected':track?.name||'')
  el('merge').hidden=!multi
  el('separate').hidden=multi
  ;(el('merge') as HTMLButtonElement).disabled=separating
  ;(el('exportMenuButton') as HTMLButtonElement).disabled=separating||!session.length
  el('selection').title=track?.name||''
  updateMusicSelection()
  ;(el('separate') as HTMLButtonElement).disabled=!track?.frames||separating
}
function selectTrack(index:number,e?:MouseEvent|KeyboardEvent){
  selectedId=session.tracks[index]?.id||''
  if(e?.shiftKey&&anchor>=0){
    selection.clear()
    for(let j=Math.min(anchor,index);j<=Math.max(anchor,index);j++){
      if(!(el('rows').children[j] as HTMLElement).hidden)selection.add(session.tracks[j].id)
    }
  }else{
    anchor=index
    if(!e?.ctrlKey&&!e?.metaKey)selection.clear()
    if(selection.has(selectedId)&&selection.size>1){
      selection.delete(selectedId)
      selectedId=Array.from(selection).at(-1)!
      anchor=selectedIndex()
    }else if(selectedId)selection.add(selectedId)
  }
  document.querySelectorAll('.track').forEach((row,i)=>row.classList.toggle('selected',selection.has(session.tracks[i].id)))
  updateSelection()
  if(session.length&&syncMusicTrack())draw()
}
function resetLevels(index?:number){
  if(busy||!mix.length)return
  mix.forEach((s,i)=>{if(index===undefined||i===index){s.gain=0;s.pan=0}})
  refresh()
}
const collapsed=new Set<string>()
let depths:number[]=[], parents:number[]=[]
function layoutGroups(){
  const indices=new Map<string,number>()
  depths=[]
  parents=[]
  session.tracks.forEach((track,i)=>{
    const parent=indices.get(track.group??'')??-1
    parents.push(parent)
    depths.push(parent<0?0:depths[parent]+1)
    indices.set(track.id,i)
  })
}
function afterGroup(i:number){
  let end=i+1
  while(end<depths.length&&depths[end]>depths[i])end++
  return end
}
function sibling(i:number,step:number){
  let j=i+step
  while(j>=0&&j<depths.length&&depths[j]>depths[i])j+=step
  return depths[j]===depths[i]?j:-1
}
function foldRows(){
  const rows=el('rows').children
  session.tracks.forEach((track,i)=>{
    const p=parents[i], row=rows[i] as HTMLElement
    row.hidden=p>=0&&((rows[p] as HTMLElement).hidden||collapsed.has(session.tracks[p].id))
    const button=row.querySelector<HTMLButtonElement>('.fold')!
    if(button.hidden)return
    const open=!collapsed.has(track.id)
    button.setAttribute('aria-expanded',String(open))
    const count=afterGroup(i)-i-1
    button.textContent=(open?'▾ ':'▸ ')+count+(count===1?' track':' tracks')
    button.title=(open?'Collapse ':'Expand ')+track.name
  })
}
function revealTrack(index:number){
  for(let p=parents[index];p>=0;p=parents[p])collapsed.delete(session.tracks[p].id)
}
function moveSelected(action:string){
  const i=selectedIndex()
  const prev=sibling(i,-1), next=sibling(i,1)
  const group=session.tracks[i].group
  if(action==='moveUp'&&prev>=0)return moveTrack(i,prev,group)
  if(action==='moveDown'&&next>=0)return moveTrack(i,afterGroup(next),group)
  if(action==='nest'&&prev>=0)return moveTrack(i,i,session.tracks[prev].id)
  if(action==='outdent'&&parents[i]>=0)return moveTrack(i,afterGroup(parents[i]),session.tracks[parents[i]].group)
}
async function moveTrack(from:number,slot:number,group:string|null){
  if(busy||from<0||from>=mix.length)return
  const end=afterGroup(from)
  if(slot<0||slot>mix.length||(slot>from&&slot<end))return
  if((slot===from||slot===end)&&group===session.tracks[from].group)return
  busy=true
  el('desk').inert=true
  try{
    await queue
    await flush()
    const order=mix.map((_,i)=>i)
    const block=order.splice(from,end-from)
    const to=slot>from?slot-block.length:slot
    order.splice(to,0,...block)
    const tracks=order.map(i=>session.tracks[i])
    tracks[to]={...tracks[to],group}
    const settings=order.map(i=>mix[i])
    await api.reorder(session.project!,tracks.map(t=>t.id),tracks[to].id,group)
    selectedId=tracks[to].id
    const main=document.querySelector('main')!, scroll=main.scrollTop
    load({...session,tracks,settings},structuredClone(settings))
    main.scrollTop=scroll
    el('rows').children[to].scrollIntoView({block:'nearest'})
    savedStatus()
  }catch(e){error(e)}
  finally{
    el('desk').inert=false
    busy=false
    if(closing)requestClose()
  }
}
function clearDrop(){
  document.querySelectorAll('.before,.after').forEach(row=>row.classList.remove('before','after'))
}
function bindTrack(row:HTMLElement,i:number){
  const track=session.tracks[i]
  const parent=parents[i]
  const hasChildren=afterGroup(i)>i+1
  const grouped=parent>=0||hasChildren
  row.classList.toggle('grouped',grouped)
  row.classList.toggle('nested',parent>=0)
  row.querySelector<HTMLElement>('.source')!.hidden=!track.source||grouped
  row.querySelector<HTMLElement>('.groupBar')!.hidden=!grouped
  const context=row.querySelector<HTMLElement>('.context')!
  if(parent>=0){
    row.style.setProperty('--indent',Math.min(5,depths[i]-1)*10+'px')
    row.style.setProperty('--group-color',trackColor(parent))
    context.textContent='From track '+String(parent+1).padStart(2,'0')
  }else context.textContent=track.source?'Source':'Group'
  context.title=parent>=0?session.tracks[parent].name:context.textContent||''
  const fold=row.querySelector<HTMLButtonElement>('.fold')!
  fold.hidden=!hasChildren
  fold.onclick=()=>{
    if(collapsed.has(track.id))collapsed.delete(track.id)
    else collapsed.add(track.id)
    foldRows()
    draw()
  }
  row.onclick=e=>{
    if(selection.has(track.id)&&selection.size>1&&(e.target as HTMLElement).closest('.controls,.mute,.solo'))return
    selectTrack(i,e)
  }
  row.querySelector('b')!.onkeydown=e=>{
    if(e.key==='Enter'){e.preventDefault();selectTrack(i,e)}
  }
  row.oncontextmenu=e=>{
    e.preventDefault()
    if(!selection.has(track.id))selectTrack(i)
    const multi=selection.size>1
    for(const id of ['moveUp','moveDown','nest','outdent','resetTrack','duplicate','editTrack','menuSeparate'])el(id).hidden=multi
    for(const id of ['editTrack','duplicate','menuMerge','menuExport','remove'])(el(id) as HTMLButtonElement).disabled=separating
    el('menuMerge').hidden=!multi
    text('remove',multi?'Remove '+selection.size+' tracks…':'Remove from project…')
    const menu=el('trackMenu')
    ;(el('menuSeparate') as HTMLButtonElement).disabled=separating||!track.frames
    const previous=sibling(i,-1)
    ;(el('moveUp') as HTMLButtonElement).disabled=previous<0
    ;(el('moveDown') as HTMLButtonElement).disabled=sibling(i,1)<0
    ;(el('nest') as HTMLButtonElement).disabled=previous<0
    el('nest').title=previous<0?'':session.tracks[previous].name
    ;(el('outdent') as HTMLButtonElement).disabled=parent<0
    menu.showPopover()
    menu.style.left=Math.max(0,Math.min(e.clientX,innerWidth-menu.offsetWidth-6))+'px'
    menu.style.top=Math.max(0,Math.min(e.clientY,innerHeight-menu.offsetHeight-6))+'px'
    menu.querySelector<HTMLButtonElement>('button:enabled:not([hidden])')?.focus()
  }
  const handle=row.querySelector<HTMLElement>('.handle')!
  handle.ondragstart=e=>{
    dragging=i
    selectTrack(i)
    e.dataTransfer!.effectAllowed='move'
    e.dataTransfer!.setData('text/plain',track.name)
  }
  handle.ondragend=()=>{dragging=-1;clearDrop()}
  row.ondragover=e=>{
    if(dragging<0)return
    e.preventDefault()
    clearDrop()
    if(i>=dragging&&i<afterGroup(dragging))return
    if(i<dragging)row.classList.add('before')
    else{
      let last=afterGroup(i)-1
      const rows=el('rows').children
      while(last>i&&(rows[last] as HTMLElement).hidden)last--
      rows[last].classList.add('after')
    }
  }
  row.ondrop=e=>{
    if(dragging<0)return
    e.preventDefault()
    clearDrop()
    if(i<dragging||i>=afterGroup(dragging)){
      moveTrack(dragging,i<dragging?i:afterGroup(i),track.group)
    }
    dragging=-1
  }
}
function load(data:Session, current?:Setting[]){
  session=data
  layoutGroups()
  mix=current??structuredClone(data.settings)
  el('rows').replaceChildren()
  navigation(data)
  el('empty').hidden=!!data.tracks.length
  el('cursor').hidden=!data.length
  el('ticks').replaceChildren()
  el('tools').inert=!data.length
  text('empty','Add a track to start mixing.')
  text('count',String(data.tracks.length))
  text('info',data.project?'44.1 kHz · Stereo':'')
  text('end','/ '+clock(data.length/data.rate))
  data.tracks.forEach((track,i)=>{
    const row=(el('track') as HTMLTemplateElement).content.firstElementChild!.cloneNode(true) as HTMLElement
    row.style.setProperty('--color',trackColor(i))
    bindTrack(row,i)
    row.querySelector('b')!.textContent=track.name
    row.querySelector('b')!.title=track.name
    row.querySelector('.number')!.textContent=String(i+1).padStart(2,'0')
    for(const key of ['mute','solo'] as const){
      row.querySelector<HTMLButtonElement>('.'+key)!.onclick=()=>{
        const s=mix[i]
        s[key]=!s[key]
        if(key==='solo'&&s.solo)s.mute=false
        if(key==='mute'&&s.mute)s.solo=false
        refresh()
      }
    }
    const [gain,pan]=row.querySelectorAll('input')
    for(const input of [gain,pan]){
      let gesture:number|undefined
      input.oninput=()=>{
        gesture??=++nextGesture
        if(input===gain)mix[i].gain=taper(Number(gain.value),position,decibels)
        else mix[i].pan=Number(pan.value)/100
        refresh(true,gesture)
      }
      input.onchange=input.onblur=()=>{gesture=undefined}
      input.ondblclick=()=>{
        input.value=input===gain?'75':'0'
        input.dispatchEvent(new Event('input'))
        gesture=undefined
      }
    }
    el('rows').append(row)
  })
  if(el('trackMenu').matches(':popover-open'))el('trackMenu').hidePopover()
  selectTrack(current?Math.max(0,data.tracks.findIndex(t=>t.id===selectedId)):0)
  revealTrack(selectedIndex())
  foldRows()
  refresh(false)
  draw()
  if(!current)state({playing:false,frame:0,peak:0,underruns:0})
}
let timer=0, dirty=false, closing=false
function savedStatus(){
  text('message',session?.offline.length?'Offline: '+session.offline.join(', '):
       session?.project?'Saved locally':'Local library')
}
async function flush(){
  clearTimeout(timer)
  if(!dirty||!session?.project)return
  const snapshot=structuredClone(mix)
  const original=mix
  const key=session.project
  try{
    await api.save(key,session.tracks.map(t=>t.id),snapshot)
    if(original===mix&&JSON.stringify(snapshot)===JSON.stringify(mix)){
      dirty=false
      el('retry').hidden=true
      savedStatus()
    }
  }catch(e){
    el('retry').hidden=false
    throw e
  }
}
async function openSession(action:string,value=''){
  if(busy)return
  const managing=action==='trash'||action==='restore'
  if(separating)return text(managing?'libraryNote':'message','Finish or cancel processing first.')
  if(managing)el('library').inert=true
  busy=true
  el('sidebar').inert=true
  document.querySelector('header')!.inert=true
  el('desk').inert=true
  el('tools').inert=true
  try{
    await queue
    await flush()
    text('message','Opening…')
    const data=await (action==='startup'?api.startup():action==='add'?api.choose():api.project(action,value))
    if(data&&'project' in data)load(data)
    else if(data){
      session={...session,...data}
      navigation(session)
    }
    if(managing){
      el('search').dispatchEvent(new Event('input'))
      text('libraryNote',action==='trash'?'Moved to Trash.':'Restored to Projects.')
    }
    savedStatus()
    return true
  }catch(e){
    if(managing)text('libraryNote',String(e))
    else error(e)
  }
  finally{
    el('library').inert=false
    el('sidebar').inert=false
    document.querySelector('header')!.inert=false
    el('desk').inert=false
    el('tools').inert=!session?.length
    busy=false
    if(closing)requestClose()
  }
}
async function requestClose(){
  if(busy){closing=true;return}
  closing=false
  if((separating||analyzing)&&!confirm('Cancel active work and close StemLab?'))return
  busy=true
  document.body.inert=true
  try{
    await queue
    await flush()
    if(analyzing)await cancelAnalysis()
    if(separating)await api.split_cancel()
    await api.finish_close()
  }catch(e){
    error(e)
    document.body.inert=false
    busy=false
    closing=false
  }
}
;(window as any).requestClose=requestClose
async function poll(){
  try{
    if(session&&!busy){
      const id=revision, current=session, s=await api.status()
      if(!busy&&current===session&&id===revision)state(s)
    }
  }catch(e){error(e)}
  setTimeout(poll,playing?45:180)
}
window.addEventListener('pywebviewready',()=>{
  api=(window as any).pywebview.api
  bindCountIn()
  bindModels()
  bindAnalysis()
  bindScoreExport()
  bindStorage()
  bindActions()
  const buffer=el('buffer') as HTMLSelectElement
  const prefs=el('preferences') as HTMLDialogElement
  const idle=el('idle') as HTMLSelectElement
  el('settings').onclick=()=>{text('prefError','');prefs.showModal()}
  el('doneSettings').onclick=()=>prefs.close()
  idle.onchange=()=>{
    const minutes=Number(idle.value)
    idle.disabled=true
    command(async()=>{
      try{
        await api.set_idle(minutes)
        session.idle=minutes
        text('prefError','')
      }catch(e){
        idle.value=String(session.idle)
        text('prefError',String(e))
      }finally{idle.disabled=false}
    })
  }
  buffer.onchange=()=>{
    const selected=buffer.value
    buffer.blur()
    command(async()=>{
      try{
        await api.set_buffer(Number(selected))
        previousSize=selected
        session.buffer=Number(selected)
        text('latency','')
        text('drops','')
      }catch(e){buffer.value=previousSize;text('prefError',String(e))}
    })
  }
  const dialog=el('create') as HTMLDialogElement
  const name=el('name') as HTMLInputElement
  el('new').onclick=()=>{name.value='';dialog.showModal();name.focus()}
  el('cancel').onclick=()=>dialog.close()
  el('nameForm').onsubmit=e=>{
    e.preventDefault()
    if(name.value.trim()){dialog.close();openSession('new',name.value.trim())}
  }
  const library=el('library') as HTMLDialogElement
  const search=el('search') as HTMLInputElement
  el('toggle').onclick=()=>{
    el('sidebar').hidden=!el('sidebar').hidden
    el('toggle').setAttribute('aria-expanded',String(!el('sidebar').hidden))
    draw()
  }
  el('closeProject').onclick=()=>openSession('close')
  el('start').onclick=()=>el('new').click()
  el('pick').onclick=()=>el('browse').click()
  function filter(){
    const term=search.value.trim().toLowerCase()
    const list=inTrash?session.trash:session.projects
    projectList('results',list.filter(p=>p.name.toLowerCase().includes(term)))
    text('libraryNote',inTrash?'Trashed projects keep their audio and project names.':
      list.some(p=>p.legacy)?'Open older sessions once to manage them in Storage.':'')
  }
  function switchList(trash:boolean){
    inTrash=trash
    el('activeProjects').setAttribute('aria-pressed',String(!trash))
    el('deletedProjects').setAttribute('aria-pressed',String(trash))
    search.value=''
    filter()
    search.focus()
  }
  el('keepProject').onclick=()=>(el('confirmTrash') as HTMLDialogElement).close()
  el('activeProjects').onclick=()=>switchList(false)
  el('deletedProjects').onclick=()=>switchList(true)
  el('browse').onclick=()=>{library.showModal();switchList(false)}
  search.oninput=filter
  search.onkeydown=e=>{if(!inTrash&&e.key==='Enter')el('results').querySelector('button')?.click()}
  el('dismiss').onclick=()=>library.close()
  el('open').onclick=()=>openSession('add')
  el('retry').onclick=()=>command(flush)
  el('home').onclick=()=>transport(null,0)
  el('play').onclick=()=>transport(!playing)
  el('stop').onclick=()=>transport(false,0)
  el('undo').onclick=()=>historyStep('undo')
  el('redo').onclick=()=>historyStep('redo')
  el('reset').onclick=()=>resetLevels()
  el('exportMenu').addEventListener('click',()=>el('exportMenu').hidePopover())
  el('separate').onclick=()=>selectSource(selectedIndex())
  el('menuSeparate').onclick=()=>el('separate').click()
  for(const action of ['moveUp','moveDown','nest','outdent'])el(action).onclick=()=>moveSelected(action)
  el('resetTrack').onclick=()=>resetLevels(selectedIndex())
  el('trackMenu').addEventListener('click',()=>el('trackMenu').hidePopover())
  el('desk').onclick=e=>{
    const lane=(e.target as HTMLElement).closest('.lane')
    if(!lane||!session?.length||e.ctrlKey||e.metaKey||e.shiftKey)return
    const r=lane.getBoundingClientRect()
    transport(null,Math.round(session.length*(e.clientX-r.left)/r.width))
  }
  window.onresize=draw
  window.onkeydown=e=>{
    if((e.target as HTMLElement).closest('#countOptions'))return
    const shortcut=e.key.toLowerCase()
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&['z','y'].includes(shortcut)&&!document.querySelector('dialog[open]')){
      e.preventDefault()
      if(!e.repeat)historyStep(shortcut==='y'||e.shiftKey?'redo':'undo')
      return
    }
    if(document.querySelector("dialog[open]")||e.target===buffer||e.ctrlKey||e.altKey||e.metaKey||busy||e.repeat)return
    if((e.target as HTMLElement).closest('#sheetControls,#musicBar,#sheetPanel,#trackMenu,#separate,#merge,#exportMenuButton,#exportMenu,#history'))return
    const action:Record<string,string>={' ':'play',home:'home'}
    const key=action[e.key.toLowerCase()]
    if(key&&session?.length){e.preventDefault();el(key).click()}
  }
  openSession('startup')
  poll()
},{once:true})
