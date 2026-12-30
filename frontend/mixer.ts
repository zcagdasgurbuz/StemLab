type Setting = { mute:boolean, solo:boolean, gain:number, pan:number }
type Project = {id:string,name:string,path:string,audioBytes?:number,hiddenRecent?:boolean}
type Lists = {home:string,customHome:boolean,exportHome:string,customExport:boolean,warning:string,projects:Project[],trash:Project[]}
type Session = Lists & { compact:boolean, masterDb:number, analysis:AnalysisMap, project:string|null, idle:number, buffer:number, offline:string[], rate:number, length:number, settings:Setting[], tracks:{id:string,name:string,height?:number|null,frames:number,instrument?:string|null,color?:string|null,kind?:string,parent?:string|null,group:string|null,source?:boolean,peaks:number[]}[] }
type CountIn = {bpm:number,meter:string,bars:number}
type State = {previewFrame?:number|null, countIn?:number, undo?:string, redo?:string, playing:boolean, frame:number, peak:number, underruns:number, latency?:number|null }
let separating=false,analyzing=false
let selectSource:(i:number)=>void
interface Bridge {
  set_instrument(key:string,track:string,instrument:string):Promise<void>
  transcription_status():Promise<{problems:Record<string,string>,instruments:string[],specialists:SpecialistMap}>
  analysis_available():Promise<boolean>
  analyze_track(key:string,track:string,tasks:string[],overrides:Overrides,reference:boolean,neural:boolean,force:boolean,independent:boolean,instrument:string|null,variant:string):Promise<{data:AnalysisMap,cached:boolean}>
  analysis_cancel():Promise<void>
  show_folder(key:string):Promise<void>
  set_export_folder(reset:boolean):Promise<Pick<Lists,"exportHome"|"customExport">|null>
  set_project_folder(reset:boolean):Promise<Pick<Lists,"home"|"customHome">|null>
  project_location():Promise<string|null>
  storage_report():Promise<StorageReport>
  merge_sections(key:string,sections:MergePart[],name:string,mode:string):Promise<{session:Session,selected:string}>
  move_sections(key:string,source:string,sections:SectionMove[]):Promise<{session:Session,selected:string}>
  track_edit(key:string,ids:string[],action:string,name:string,color:string|null,levels:boolean):Promise<{session:Session,selected:string|null}>
  export_tab(score:TabScore|MultiScore):Promise<string|null>
  export_audio(key:string,ids:string[],mode:string,fmt:string,subtype:string,levels:boolean,name:string,peakMode:string,targetDb:number,projectSubfolder:boolean):Promise<string[]|null>
  reorder(key:string,ids:string[],moved:string,group:string|null):Promise<void>
  split_start(id:string,names:string[],params:Record<string,number>,section:number[]|null):Promise<void>
  split_cancel():Promise<void>
  split_finish():Promise<Pick<Session,'tracks'|'settings'|'projects'>>
  model_folder(index:number|null):Promise<void>
  model_link(key:string):Promise<void>
  model_setup(device:string):Promise<string>
  model_catalog(refresh:boolean):Promise<Catalog>
  model_install(key:string):Promise<void>
  model_load(key:string, device:string):Promise<void>
  model_unload():Promise<void>
  model_status():Promise<ModelState>
  model_memory():Promise<{name:string,used:number,total:number}|null>
  pitch_shift(key:string,ids:string[],semitones:number,inPlace:boolean):Promise<{session:Session,outputs:string[]}|null>
  pitch_status():Promise<string>
  pitch_cancel():Promise<void>
  startup(): Promise<Session>
  project_folder():Promise<Session|null>
  project_folder(key:string):Promise<string|null>
  hide_recent(key:string):Promise<void>
  project(action:string,value:string|{source:string,name:string,custom:boolean}): Promise<Session|Lists>
  set_idle(minutes:number):Promise<void>
  save(key:string, ids:string[], settings:Setting[], masterDb:number): Promise<void>
  finish_close(): Promise<void>
  choose(): Promise<Session|null>
  mix(values:Setting[],gesture:number,masterDb:number): Promise<void>
  history_step(key:string,direction:string): Promise<{label:string,session:Session}|null>
  section_peaks(track:string,start:number,end:number):Promise<number[]>
  preview_section(track:string,start:number,end:number):Promise<State>
  transport(play:boolean|null, frame:number|null, countIn:CountIn|null): Promise<State>
  audio_outputs():Promise<{names:string[],default:string,selected:string}>
  set_output(name:string):Promise<void>
  set_track_height(key:string,tid:string,height:number|null):Promise<void>
  set_sidebar(compact:boolean):Promise<void>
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
const noticeTimers=new Map<Element,number>()
function stopNoticeTimer(row:Element){
  window.clearTimeout(noticeTimers.get(row))
  noticeTimers.delete(row)
}
function refreshNoticeTimer(row:Element){
  stopNoticeTimer(row)
  if(!row.isConnected||row.matches('.issue,:hover,:focus-within'))return
  noticeTimers.set(row,window.setTimeout(()=>{
    noticeTimers.delete(row)
    if(!row.matches(':hover,:focus-within'))row.remove()
  },10000))
}
function notifyUser(value:string,issue=false){
  const list=el('messages')
  const row=document.createElement('div')
  row.className=issue?'notice issue':'notice'
  const label=document.createElement('span')
  label.textContent=value
  const close=document.createElement('button')
  close.type='button'
  close.title='Dismiss message'
  close.setAttribute('aria-label','Dismiss message')
  close.textContent='×'
  close.onclick=()=>{
    const next=row.nextElementSibling||row.previousElementSibling
    stopNoticeTimer(row)
    row.remove()
    next?.querySelector('button')?.focus({preventScroll:true})
  }
  row.append(label,close)
  const first=list.firstElementChild
  if(first?.className===row.className&&first.firstElementChild?.textContent===value){
    refreshNoticeTimer(first)
    return
  }
  list.prepend(row)
  list.scrollTop=0
  if(!issue){
    row.onmouseenter=close.onfocus=()=>stopNoticeTimer(row)
    row.onmouseleave=close.onblur=()=>refreshNoticeTimer(row)
    refreshNoticeTimer(row)
  }
}
function feedback(e:unknown){
  return String(e).replace(/^(?:Error:\s*)?(?:\w+(?:Error|Exception):\s*)?/, '').trim() || 'Unexpected error. Try again.'
}
function error(e:unknown){notifyUser(feedback(e),true)}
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
      notifyUser((direction==='undo'?'Undid ':'Redid ')+result.label)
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
let playheadFrame=0
let zoom=1,viewStart=0
function viewSpan(){return Math.ceil(session.length/zoom)}
function positionCursor(){
  const ratio=(playheadFrame-viewStart)/viewSpan()
  el('cursor').hidden=ratio<0||ratio>1
  el('cursor').style.left='calc(var(--strip) + (100% - var(--strip)) * '+ratio+')'
}
function zoomTimeline(factor:number,ratio?:number){
  if(!session?.length)return
  const oldSpan=viewSpan()
  const relative=(playheadFrame-viewStart)/oldSpan
  const anchor=ratio??(relative>=0&&relative<=1?relative:.5)
  const next=Math.max(1,Math.min(16,factor))
  if(next===zoom)return
  zoom=next
  viewStart=anchoredStart(session.length,viewSpan(),viewStart+anchor*oldSpan,anchor)
  draw()
}
function bindZoom(){
  el('zoomIn').onclick=()=>zoomTimeline(zoom*2)
  el('zoomOut').onclick=()=>zoomTimeline(zoom/2)
  el('zoomFit').onclick=()=>zoomTimeline(1)
  const slider=el('panTimeline') as HTMLInputElement
  slider.oninput=()=>{viewStart=slider.valueAsNumber;draw()}
  el('desk').addEventListener('wheel',e=>{
    const lane=(e.target as Element).closest('.lane')
    if(!lane||!e.ctrlKey||!e.deltaY)return
    e.preventDefault()
    const r=lane.getBoundingClientRect()
    zoomTimeline(zoom*(e.deltaY<0?2:.5),(e.clientX-r.left)/r.width)
  },{passive:false})
}
function drawZoom(){
  positionCursor()
  const slider=el('panTimeline') as HTMLInputElement
  slider.max=String(session.length-viewSpan())
  slider.value=String(viewStart)
  const times=clock(viewStart/session.rate,true)+' - '+clock((viewStart+viewSpan())/session.rate,true)
  slider.setAttribute('aria-valuetext',times)
  text('visibleTime',times)
  text('zoomFit',zoom===1?'Fit':zoom+'\u00d7')
  const button=(id:string)=>el(id) as HTMLButtonElement
  button('zoomOut').disabled=button('zoomFit').disabled=zoom===1
  button('zoomIn').disabled=zoom===16
  el('panRow').hidden=zoom===1
}
let previewPosition:(frame:number|null)=>void=()=>{}
function state(s:State){
  previewPosition(s.previewFrame??null)
  const previous=playheadFrame
  playheadFrame=s.frame
  historyButtons(s)
  playing=s.playing
  if(remainingBeats!==(s.countIn||0)){
    remainingBeats=s.countIn||0
    showCount()
  }
  musicPosition(s.frame/session.rate)
  const play=el('play')
  const label=playing?'Pause':'Play'
  if(play.getAttribute('aria-label')!==label){
    play.setAttribute('aria-label',label)
    play.title=label+' (Space)'
  }
  text('now',clock(s.frame/session.rate,true))
  if(session.length){
    const span=viewSpan()
    if(playing&&zoom>1&&previous>=viewStart&&previous<=viewStart+span&&
       (s.frame>=viewStart+span||s.frame<viewStart)&&s.frame<session.length){
      viewStart=anchoredStart(session.length,span,s.frame,.05)
      draw()
    }
    positionCursor()
  }
  const meter=el('meter').firstElementChild as HTMLElement
  meter.style.width=Math.min(100,100*s.peak)+'%'
  meter.style.background=s.peak>1?'#ff8465':'var(--mint)'
  const buffer=el('buffer') as HTMLSelectElement
  buffer.disabled=playing
  const output=el('outputDevice') as HTMLSelectElement
  output.disabled=playing||output.dataset.ready!=='yes'
  text('hint',playing?'Pause playback to change audio settings.':'Start with 1024 frames. Try 2048 for pops or 512 for less delay.')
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
  if(el('desk').hidden){drawMusic();return}
  drawZoom()
  const seconds=viewSpan()/session.rate,origin=viewStart/session.rate
  const step=[.1,.2,.5,1,2,5,10,15,20,30,60,120,300,600].find(v=>seconds/v<=el('ticks').clientWidth/56) || Math.ceil(seconds/10)
  el('desk').style.setProperty('--grid',100*step/seconds+'%')
  el('ticks').replaceChildren()
  el('desk').style.setProperty('--grid-offset',-(origin%step)*el('ticks').clientWidth/seconds+'px')
  for(let t=Math.ceil(origin/step)*step;t<origin+seconds*(1-46/el('ticks').clientWidth);t+=step){
    const tick=document.createElement('span')
    tick.style.left=100*(t-origin)/seconds+'%'
    tick.textContent=clock(Math.round(t*10)/10,step<1)
    el('ticks').append(tick)
  }
  document.querySelectorAll<HTMLCanvasElement>('.track canvas').forEach(drawWaveform)
  drawMusic()
}
function drawWaveform(c:HTMLCanvasElement,i:number){
  if(!session.length)return
  c.width=Math.round(c.clientWidth*devicePixelRatio)
  c.height=Math.round(c.clientHeight*devicePixelRatio)
  paintPeaks(c.getContext('2d')!,session.tracks[i],viewStart,viewSpan(),trackColor(i))
}
function displayMaster(){
  const fader=el('masterGain') as HTMLInputElement
  const db=session.masterDb
  const value=db===-60?'-\u221e dB':(db>0?'+':'')+db.toFixed(1)+' dB'
  fader.value=String(taper(db,decibels,position))
  fader.setAttribute('aria-valuetext',value)
  text('masterValue',value)
}
function bindMaster(){
  const fader=el('masterGain') as HTMLInputElement
  let gesture:number|undefined
  fader.oninput=()=>{
    if(busy){displayMaster();return}
    gesture??=++nextGesture
    session.masterDb=taper(Number(fader.value),position,decibels)
    displayMaster()
    sendMix(gesture)
  }
  fader.onchange=fader.onblur=()=>{gesture=undefined}
  fader.ondblclick=()=>{
    if(busy||session.masterDb===0)return
    session.masterDb=0
    displayMaster()
    sendMix()
  }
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
  if(send)sendMix(gesture)
}
function sendMix(gesture?:number){
  const snapshot=structuredClone(mix),master=session.masterDb
  const token=gesture??++nextGesture
  command(()=>api.mix(snapshot,token,master))
  ;(el('undo') as HTMLButtonElement).disabled=separating
  ;(el('redo') as HTMLButtonElement).disabled=true
  dirty=true
  clearTimeout(timer)
  timer=window.setTimeout(()=>command(flush),300)
}
let previousSize='1024'
let inTrash=false
function nameProject(source?:Project,saveAs=false){
  text('projectParent',session.home)
  el('projectParent').dataset.custom=''
  const name=el('name') as HTMLInputElement
  name.dataset.source=source?.id||''
  text('nameHeading',saveAs?'Save as':source?'Duplicate project':'New project')
  text('confirm',saveAs?'Save and open':source?'Duplicate and open':'Create')
  text('nameStatus','')
  el('copyHint').hidden=!source
  name.value=''
  if(source){
    text('copyHint','Copies '+readableSize(source.audioBytes||0)+' of audio into independent files, along with the mix and saved analysis.')
    const names=new Set([...session.projects,...session.trash].map(p=>p.name.toLowerCase()))
    for(let n=1;;n++){
      const suffix=n===1?' copy':' copy '+n
      const candidate=source.name.slice(0,100-suffix.length).trimEnd()+suffix
      if(!names.has(candidate.toLowerCase())){name.value=candidate;break}
    }
  }
  ;(el('create') as HTMLDialogElement).showModal()
  name.select()
}
function showRecents(data:Session){
  const recent=data.projects.filter(project=>!project.hiddenRecent)
  projectList('recentList',recent.slice(0,8))
  projectList('quick',data.project?[]:recent.slice(0,4))
}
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
    name.textContent=project.name
    button.title=project.path
    button.append(name)
    if(project.id===session.project){
      button.classList.add('current')
      button.setAttribute('aria-current','page')
    }
    button.onclick=()=>{
      ;(el('library') as HTMLDialogElement).close()
      if(project.id!==session.project||project.hiddenRecent)openSession('open',project.id)
    }
    if(target!=='results'){
      const wrapper=document.createElement('div'),remove=document.createElement('button')
      wrapper.className='recentItem'
      remove.className='forgetRecent'
      remove.innerHTML='&times;'
      remove.title='Remove from recent projects'
      remove.setAttribute('aria-label','Remove '+project.name+' from recent projects')
      remove.onclick=()=>{
        const dialog=el('confirmRecent') as HTMLDialogElement
        text('recentName',project.name)
        el('keepRecent').onclick=()=>dialog.close()
        el('removeRecent').onclick=()=>{
          dialog.close()
          remove.disabled=true
          command(async()=>{
            try{
              await api.hide_recent(project.id)
              const item=session.projects.find(p=>p.id===project.id)
              if(item)item.hiddenRecent=true
              showRecents(session)
            }finally{remove.disabled=false}
          })
        }
        dialog.showModal()
      }
      wrapper.append(button,remove)
      container.append(wrapper)
      continue
    }
    const location=document.createElement('small')
    location.textContent=project.path
    name.append(location)
    const row=document.createElement('div')
    row.className='projectRow'
    const action=document.createElement('button')
    action.className='projectAction'
    action.textContent=inTrash?'Restore':'Duplicate'
    action.setAttribute('aria-label',action.textContent+' '+project.name)
    action.onclick=()=>inTrash?openSession('restore',project.id):nameProject(project)
    name.title=project.path
    row.append(inTrash?name:button,action)
    container.append(row)
  }
}
function sidebar(compact:boolean){
  el('sidebar').classList.toggle('compact',compact)
  const toggle=el('toggle')
  toggle.setAttribute('aria-expanded',String(!compact))
  toggle.title=compact?'Expand sidebar':'Collapse sidebar'
  toggle.setAttribute('aria-label',toggle.title)
}
async function firstOutput(){
  text('firstOutput','Checking playback devices...')
  try{
    const {selected,names,default:system}=await api.audio_outputs()
    text('firstOutput',selected?(names.includes(selected)?selected:'Saved output unavailable. Choose another device.'):
      system?'Windows default \u2014 '+system:names.length?'Choose a stereo output.':'No stereo output detected.')
  }catch{text('firstOutput','Unable to check devices. Open Audio settings to retry.')}
}
function navigation(data:Session){
  sidebar(data.compact)
  el('projectWarning').hidden=!data.warning
  text('projectWarning',data.warning)
  el('title').title=data.projects.find(p=>p.id===data.project)?.path||data.home
  ;(el('saveAs') as HTMLButtonElement).disabled=!data.project
  el('workspace').hidden=!data.project
  el('welcome').hidden=!!data.project
  el('open').hidden=!data.project
  ;(el('closeProject') as HTMLButtonElement).disabled=!data.project
  text('title',data.projects.find(p=>p.id===data.project)?.name||'Projects')
  const first=!data.project&&!data.projects.length&&!data.trash.length&&!data.warning
  el('firstRun').hidden=!first
  text('welcomeTitle',first?'Welcome to StemLab':'Open a project')
  text('intro',first?'Create a project and add a song, or open a folder of stems.':'Continue a recent mix or start a new one.')
  text('pick',first?'Open folder\u2026':'Open project')
  if(first){
    text('firstPath',data.home)
    firstOutput()
  }
  showRecents(data)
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
function bindHeight(row:HTMLElement,i:number){
  const grip=row.querySelector<HTMLElement>('.resizeTrack')!
  const canvas=row.querySelector('canvas')!
  const track=session.tracks[i], project=session.project!
  const min=row.classList.contains('grouped')?94:74, max=480
  const clamp=(value:number)=>Math.max(min,Math.min(max,Math.round(value)))
  let saved=typeof track.height==='number'?clamp(track.height):min
  let height=saved
  let drag:{id:number,y:number,start:number}|null=null
  grip.setAttribute('aria-label',track.name+' track height')
  grip.setAttribute('aria-valuemin',String(min))
  grip.setAttribute('aria-valuemax',String(max))
  function resize(value:number){
    height=clamp(value)
    row.style.height=height+'px'
    grip.setAttribute('aria-valuenow',String(height))
    grip.setAttribute('aria-valuetext',height===min?'Compact':height+' pixels')
  }
  function commit(){
    const value=height
    drawWaveform(canvas,i)
    command(async()=>{
      if(value===saved)return
      try{
        await api.set_track_height(project,track.id,value===min?null:value)
        saved=value
        track.height=value===min?null:value
      }catch(e){
        if(!drag&&height===value&&row.isConnected){
          resize(saved)
          drawWaveform(canvas,i)
        }
        error('Could not save track height. '+feedback(e))
      }
    })
  }
  resize(height)
  grip.onclick=e=>e.stopPropagation()
  grip.ondblclick=e=>{
    e.stopPropagation()
    resize(min)
    commit()
  }
  grip.onpointerdown=e=>{
    if(e.button!==0||drag)return
    grip.setPointerCapture(e.pointerId)
    drag={id:e.pointerId,y:e.clientY,start:height}
    grip.classList.add('resizing')
  }
  // The canvas stretches during the gesture. Redraw only this waveform on release.
  grip.onpointermove=e=>{
    if(drag?.id===e.pointerId)resize(drag.start+e.clientY-drag.y)
  }
  grip.onpointerup=e=>{
    if(drag?.id!==e.pointerId)return
    const start=drag.start
    drag=null
    grip.classList.remove('resizing')
    if(height!==start)commit()
  }
  grip.onlostpointercapture=grip.onpointercancel=e=>{
    if(drag?.id!==e.pointerId)return
    resize(drag.start)
    drag=null
    grip.classList.remove('resizing')
  }
  grip.onkeydown=e=>{
    if(drag||e.altKey||e.metaKey||e.ctrlKey)return
    const next=({ArrowUp:height+10,ArrowDown:height-10,Home:min,End:max} as Record<string,number>)[e.key]
    if(next===undefined)return
    e.preventDefault()
    e.stopPropagation()
    resize(next)
    commit()
  }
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
    el('menuMergeSections').hidden=!multi
    ;(el('menuMergeSections') as HTMLButtonElement).disabled=separating||analyzing
    el('menuMerge').hidden=!multi
    ;(el('menuPitch') as HTMLButtonElement).disabled=separating||analyzing||busy||
      session.tracks.some(t=>selection.has(t.id)&&!t.frames)
    el('menuSections').hidden=multi
    ;(el('menuSections') as HTMLButtonElement).disabled=separating||analyzing||!track.frames||
      !session.tracks.some(t=>t.id!==track.id&&t.frames>0)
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
  if(session?.project!==data.project||session?.length!==data.length){zoom=1;viewStart=0}
  session=data
  el('zoomTools').hidden=!data.length
  el('panRow').hidden=zoom===1
  displayMaster()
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
    bindHeight(row,i)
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
  if(session?.offline.length)notifyUser('Offline: '+session.offline.join(', '),true)
}
async function flush(){
  clearTimeout(timer)
  if(!dirty||!session?.project)return
  const snapshot=structuredClone(mix)
  const original=mix,master=session.masterDb
  const key=session.project
  try{
    await api.save(key,session.tracks.map(t=>t.id),snapshot,master)
    if(original===mix&&master===session.masterDb&&JSON.stringify(snapshot)===JSON.stringify(mix)){
      dirty=false
      if(!el('retry').hidden)notifyUser('Saved locally')
      el('retry').hidden=true
    }
  }catch(e){
    el('retry').hidden=false
    throw e
  }
}
async function openSession(action:string,value:string|{source:string,name:string,custom:boolean}=''){
  if(busy)return
  const managing=action==='trash'||action==='restore'||action==='folder'
  if(separating){
    const reason='Finish or cancel processing first.'
    if(action==='duplicate'||action==='new')return text('nameStatus',reason)
    if(managing)return text('libraryNote',reason)
    return notifyUser(reason,true)
  }
  if(managing)el('library').inert=true
  busy=true
  el('sidebar').inert=el('welcome').inert=true
  document.querySelector('header')!.inert=true
  el('desk').inert=true
  el('tools').inert=true
  try{
    await queue
    await flush()
    if(action==='startup')text('operationStatus','Checking project folders...')
    else text('operationStatus','Opening…')
    if(action==='export-folder'){
      text('operationStatus','Saving project folder...')
      const path=await api.project_folder(session.project!)
      notifyUser(path?'Saved project folder to '+path:'Export cancelled')
      return true
    }
    if(action==='folder')text('libraryNote','Opening folder...')
    const data=await (action==='startup'?api.startup():action==='add'?api.choose():
      action==='folder'?api.project_folder():api.project(action,value))
    if(data&&'project' in data)load(data)
    else if(data){
      session={...session,...data}
      navigation(session)
    }
    if(action==='folder'){
      if(data)(el('library') as HTMLDialogElement).close()
      text('libraryNote','')
    }else if(managing){
      el('search').dispatchEvent(new Event('input'))
      text('libraryNote',action==='trash'?'Project archived.':'Restored to Projects.')
    }
    savedStatus()
    return true
  }catch(e){
    if(action==='duplicate'||action==='new'){text('nameStatus',String(e));savedStatus()}
    else if(managing&&(el('library') as HTMLDialogElement).open){savedStatus();text('libraryNote',String(e))}
    else error(e)
  }
  finally{
    text('operationStatus','')
    el('library').inert=false
    el('sidebar').inert=el('welcome').inert=false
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
  bindMaster()
  bindZoom()
  bindActions()
  bindPitchShift()
  bindSections()
  bindMergeParts()
  const buffer=el('buffer') as HTMLSelectElement
  const prefs=el('preferences') as HTMLDialogElement
  const idle=el('idle') as HTMLSelectElement
  const output=el('outputDevice') as HTMLSelectElement
  let savedOutput=''
  function outputNote(){
    const missing=output.selectedOptions[0]?.disabled
    el('outputNote').classList.toggle('warning',!!missing)
    text('outputNote',missing?'Saved device unavailable. Choose another output or reconnect and restart StemLab.':
      'Playback only. Restart StemLab to detect newly connected devices.')
  }
  const chooseHome=el('chooseHome') as HTMLButtonElement
  const resetHome=el('resetHome') as HTMLButtonElement
  const chooseExport=el('chooseExport') as HTMLButtonElement
  const resetExport=el('resetExport') as HTMLButtonElement
  function displayHome(){
    text('defaultExport',session.exportHome)
    resetExport.disabled=!session.customExport
    text('defaultHome',session.home)
    resetHome.disabled=!session.customHome
  }
  async function changeExport(reset:boolean){
    chooseExport.disabled=resetExport.disabled=true
    text('prefError','')
    try{
      const result=await api.set_export_folder(reset)
      if(result)Object.assign(session,result)
    }catch(e){text('prefError','Could not change the export folder. '+feedback(e))}
    finally{chooseExport.disabled=false;displayHome()}
  }
  chooseExport.onclick=()=>changeExport(false)
  resetExport.onclick=()=>changeExport(true)
  async function changeHome(reset:boolean){
    chooseHome.disabled=resetHome.disabled=true
    text('prefError','')
    try{
      const result=await api.set_project_folder(reset)
      if(result)Object.assign(session,result)
    }catch(e){text('prefError','Could not change the project folder. '+feedback(e))}
    finally{chooseHome.disabled=false;displayHome()}
  }
  chooseHome.onclick=()=>changeHome(false)
  resetHome.onclick=()=>changeHome(true)
  const prefTabs=document.querySelectorAll<HTMLButtonElement>('#settingsTabs button')
  for(const group of ['settingsTabs','modelTabs','projectTabs']){
    const buttons=Array.from(el(group).querySelectorAll('button'))
    el(group).onkeydown=e=>{
      const i=buttons.indexOf(e.target as HTMLButtonElement)
      if(i<0||e.ctrlKey||e.altKey||e.metaKey)return
      const next=({ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:buttons.length-1} as Record<string,number>)[e.key]
      if(next===undefined)return
      e.preventDefault()
      const target=buttons[(next+buttons.length)%buttons.length]
      target.click()
      target.focus()
    }
  }
  for(const tab of prefTabs)tab.onclick=()=>{
    for(const button of prefTabs){
      button.setAttribute('aria-pressed',String(button===tab))
      el(button.getAttribute('aria-controls')!).hidden=button!==tab
    }
    prefs.scrollTop=0
  }
  el('settings').onclick=()=>{
    displayHome()
    text('prefError','')
    text('outputNote','')
    output.dataset.ready='no'
    output.disabled=true
    output.replaceChildren(new Option('Checking devices...',''))
    prefs.showModal()
    prefs.scrollTop=0
    command(async()=>{
      try{
        const devices=await api.audio_outputs()
        savedOutput=devices.selected
        output.replaceChildren(new Option('Windows default'+(devices.default?' \u2014 '+devices.default:''),''),
          ...devices.names.map(name=>new Option(name,name)))
        if(savedOutput&&!devices.names.includes(savedOutput)){
          const unavailable=new Option(savedOutput+' (unavailable)',savedOutput)
          unavailable.disabled=true
          output.add(unavailable)
        }
        output.value=savedOutput
        output.dataset.ready='yes'
        output.disabled=playing
        outputNote()
      }catch(e){
        output.replaceChildren(new Option('Devices unavailable',''))
        el('outputNote').classList.add('warning')
        text('outputNote','Could not list audio devices. '+feedback(e)+' Reopen Settings to retry.')
      }
    })
  }
  output.onchange=()=>{
    const selected=output.value
    output.dataset.ready='no'
    output.disabled=true
    command(async()=>{
      try{
        await api.set_output(selected)
        savedOutput=selected
        text('prefError','')
        text('latency','')
        text('drops','')
      }catch(e){output.value=savedOutput;text('prefError','Could not switch output. '+feedback(e))}
      finally{output.dataset.ready='yes';output.disabled=playing;outputNote()}
    })
  }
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
        text('prefError','Could not save the idle timer. '+feedback(e))
      }finally{idle.disabled=false}
    })
  }
  buffer.onchange=()=>{
    const selected=buffer.value
    text('prefError','')
    command(async()=>{
      try{
        await api.set_buffer(Number(selected))
        previousSize=selected
        session.buffer=Number(selected)
        text('latency','')
        text('drops','')
      }catch(e){buffer.value=previousSize;text('prefError','Could not change the buffer. '+feedback(e))}
    })
  }
  const dialog=el('create') as HTMLDialogElement
  const name=el('name') as HTMLInputElement
  el('new').onclick=()=>nameProject()
  el('saveAs').onclick=()=>nameProject(session.projects.find(p=>p.id===session.project),true)
  el('chooseParent').onclick=async()=>{
    try{
      const path=await api.project_location()
      if(path){text('projectParent',path);el('projectParent').dataset.custom='yes'}
    }catch(e){text('nameStatus',String(e))}
  }
  el('cancel').onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(dialog.inert)e.preventDefault()}
  el('nameForm').onsubmit=async e=>{
    e.preventDefault()
    const title=name.value.trim(),source=name.dataset.source
    if(!title)return text('nameStatus','Enter a project name.')
    if(busy||dialog.inert)return
    dialog.inert=true
    text('nameStatus',source?'Copying audio and project settings...':'Creating project...')
    try{
      const custom=!!el('projectParent').dataset.custom
      const opened=await openSession(source?'duplicate':'new',{source:source||'',name:title,custom})
      if(opened){dialog.close();if(source)library.close()}
    }finally{dialog.inert=false}
  }
  const library=el('library') as HTMLDialogElement
  const search=el('search') as HTMLInputElement
  document.querySelectorAll<HTMLElement>('#sidebar nav > button,#settings').forEach(button=>{
    button.title=button.textContent!.trim()
    button.setAttribute('aria-label',button.title)
  })
  el('toggle').onclick=()=>{
    const compact=!el('sidebar').classList.contains('compact')
    sidebar(compact)
    draw()
    command(async()=>{
      try{await api.set_sidebar(compact);session.compact=compact}
      catch(e){sidebar(session.compact);draw();error(e)}
    })
  }
  el('closeProject').onclick=()=>openSession('close')
  el('start').onclick=()=>el('new').click()
  el('pick').onclick=()=>{if(el('firstRun').hidden)el('browse').click();else openSession('folder')}
  el('firstAudio').onclick=()=>{prefTabs[0].click();el('settings').click()}
  el('firstProjects').onclick=()=>{prefTabs[1].click();el('settings').click()}
  prefs.onclose=()=>{
    if(!el('firstRun').hidden){
      text('firstPath',session.home)
      firstOutput()
    }
  }
  function filter(){
    const term=search.value.trim().toLowerCase()
    const list=inTrash?session.trash:session.projects
    projectList('results',list.filter(p=>p.name.toLowerCase().includes(term)))
    text('libraryNote',inTrash?'Archived folders stay on disk.':'')
  }
  function switchList(trash:boolean){
    inTrash=trash
    el('activeProjects').setAttribute('aria-pressed',String(!trash))
    el('openFolder').hidden=trash
    el('deletedProjects').setAttribute('aria-pressed',String(trash))
    search.value=''
    filter()
    search.focus()
  }
  el('keepProject').onclick=()=>(el('confirmTrash') as HTMLDialogElement).close()
  el('activeProjects').onclick=()=>switchList(false)
  el('deletedProjects').onclick=()=>switchList(true)
  el('openFolder').onclick=()=>openSession('folder')
  el('exportFolder').onclick=()=>openSession('export-folder')
  el('browse').onclick=()=>{library.showModal();switchList(false)}
  search.oninput=filter
  search.onkeydown=e=>{if(!inTrash&&e.key==='Enter')el('results').querySelector('button')?.click()}
  el('dismiss').onclick=()=>library.close()
  el('open').onclick=()=>openSession('add')
  el('clearMessages').onclick=()=>{
    noticeTimers.forEach((_,row)=>stopNoticeTimer(row))
    el('messages').replaceChildren()
  }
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
    transport(null,Math.round(viewStart+viewSpan()*(e.clientX-r.left)/r.width))
  }
  window.onresize=draw
  window.onkeydown=e=>{
    if((e.target as HTMLElement).closest('#countOptions,#masterGain,#sidebar button,#zoomTools,#panTimeline'))return
    const shortcut=e.key.toLowerCase()
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&['z','y'].includes(shortcut)&&!document.querySelector('dialog[open]')){
      e.preventDefault()
      if(!e.repeat)historyStep(shortcut==='y'||e.shiftKey?'redo':'undo')
      return
    }
    if(document.querySelector("dialog[open]")||e.target===buffer||e.ctrlKey||e.altKey||e.metaKey||busy||e.repeat)return
    if((e.target as HTMLElement).closest('#analysisOverview,#sheetControls,#musicBar,#sheetPanel,#trackMenu,#separate,#merge,#exportMenuButton,#exportMenu,#history'))return
    const action:Record<string,string>={' ':'play',home:'home'}
    const key=action[e.key.toLowerCase()]
    if(key&&session?.length){e.preventDefault();el(key).click()}
  }
  openSession('startup')
  poll()
},{once:true})
