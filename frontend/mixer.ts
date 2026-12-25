type Setting = { mute:boolean, solo:boolean, gain:number, pan:number }
type Session = { project:string|null, projects:{id:string,name:string}[], legacy:boolean, offline:string[], rate:number, length:number, settings:Setting[], tracks:{id:string,name:string,frames:number,peaks:number[]}[] }
type State = { playing:boolean, frame:number, peak:number, underruns:number, latency?:number|null }
interface Bridge {
  startup(): Promise<Session>
  project(action:string,value:string): Promise<Session>
  save(key:string, ids:string[], settings:Setting[]): Promise<void>
  finish_close(): Promise<void>
  choose(): Promise<Session|null>
  mix(values:Setting[]): Promise<void>
  transport(play:boolean|null, frame:number|null): Promise<State>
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
function state(s:State){
  playing=s.playing
  text('play',playing?'Ⅱ':'▶')
  text('now',clock(s.frame/session.rate,true))
  if(session.length)el('cursor').style.left='calc(var(--strip) + (100% - var(--strip)) * '+s.frame/session.length+')'
  const meter=el('meter').firstElementChild as HTMLElement
  meter.style.width=Math.min(100,100*s.peak)+'%'
  meter.style.background=s.peak>1?'#ff8465':'var(--mint)'
  const buffer=el('buffer') as HTMLSelectElement
  buffer.disabled=playing
  text('latency',s.latency?s.latency+' ms':'')
  text('drops',s.underruns?'Underruns '+s.underruns:'')
}
function transport(play:boolean|null, frame:number|null=null){
  if(!session?.length||busy)return
  revision++
  command(async()=>{state(await api.transport(play,frame)); revision++})
}
function draw(){
  if(!session?.length)return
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
  document.querySelectorAll('canvas').forEach((c,i)=>{
    c.width=Math.round(c.clientWidth*devicePixelRatio)
    const w=Math.round(c.width*session.tracks[i].frames/session.length)
    const h=c.height=Math.round(c.clientHeight*devicePixelRatio)
    const ctx=c.getContext('2d')!, peaks=session.tracks[i].peaks
    ctx.fillStyle=colors[i%colors.length]
    const max=Math.max(.001,...peaks)
    for(let x=0;x<w;x++){
      const start=Math.floor(x*peaks.length/w), end=Math.ceil((x+1)*peaks.length/w)
      let peak=0
      for(let j=start;j<end;j++)peak=Math.max(peak,peaks[j])
      const height=Math.max(1,h*.82*peak/max)
      ctx.fillRect(x,(h-height)/2,1,height)
    }
  })
}
function refresh(send=true){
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
    command(()=>api.mix(snapshot))
    dirty=true
    text('message','Saving…')
    clearTimeout(timer)
    timer=window.setTimeout(()=>command(flush),300)
  }
}
function load(data:Session){
  session=data
  mix=structuredClone(data.settings)
  el('rows').replaceChildren()
  const picker=el('project') as HTMLSelectElement
  picker.replaceChildren()
  if(!data.project)picker.add(new Option('Select a project',''))
  for(const p of data.projects)picker.add(new Option(p.name,p.id))
  if(data.legacy)picker.add(new Option('Import previous session…','legacy'))
  picker.value=data.project||''
  el('empty').hidden=!!data.tracks.length
  el('cursor').hidden=!data.length
  el('ticks').replaceChildren()
  el('tools').inert=!data.length
  ;(el('open') as HTMLButtonElement).disabled=!data.project
  text('empty',data.project?'Add stems to start mixing.':data.legacy?
    'Create a project or choose Import previous session from the project menu.':'Create a project to start mixing.')

  text('count',String(data.tracks.length))
  text('info','44.1 kHz · Stereo')
  text('end','/ '+clock(data.length/data.rate))
  data.tracks.forEach((track,i)=>{
    const row=(el('track') as HTMLTemplateElement).content.firstElementChild!.cloneNode(true) as HTMLElement
    row.style.setProperty('--color',colors[i%colors.length])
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
    gain.oninput=()=>{mix[i].gain=taper(Number(gain.value),position,decibels);refresh()}
    pan.oninput=()=>{mix[i].pan=Number(pan.value)/100;refresh()}
    for(const input of [gain,pan])input.ondblclick=()=>{input.value=input===gain?'75':'0';input.dispatchEvent(new Event('input'))}
    el('rows').append(row)
  })
  refresh(false)
  draw()
  state({playing:false,frame:0,peak:0,underruns:0})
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
  busy=true
  document.querySelector('header')!.inert=true
  el('desk').inert=true
  el('tools').inert=true
  try{
    await queue
    await flush()
    text('message','Opening…')
    const data=await (action==='startup'?api.startup():action==='add'?api.choose():api.project(action,value))
    if(data)load(data)
    savedStatus()
  }catch(e){error(e)}
  finally{
    const picker=el('project') as HTMLSelectElement
    picker.value=session?.project||''
    picker.blur()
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
  busy=true
  document.body.inert=true
  try{
    await queue
    await flush()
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
  const buffer=el('buffer') as HTMLSelectElement
  let previousSize=buffer.value
  buffer.onchange=()=>{
    const selected=buffer.value
    buffer.blur()
    command(async()=>{
      try{
        await api.set_buffer(Number(selected))
        previousSize=selected
        text('latency','')
        text('drops','')
      }catch(e){buffer.value=previousSize;throw e}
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
  const picker=el('project') as HTMLSelectElement
  picker.onchange=()=>{if(picker.value)openSession(picker.value==='legacy'?'legacy':'open',picker.value)}
  el('open').onclick=()=>openSession('add')
  el('retry').onclick=()=>command(flush)
  el('home').onclick=()=>transport(null,0)
  el('play').onclick=()=>transport(!playing)
  el('stop').onclick=()=>transport(false,0)
  el('reset').onclick=()=>{if(session?.tracks.length){mix=structuredClone(session.settings);refresh()}}
  el('desk').onclick=e=>{
    const lane=(e.target as HTMLElement).closest('.lane')
    if(!lane||!session?.length)return
    const r=lane.getBoundingClientRect()
    transport(null,Math.round(session.length*(e.clientX-r.left)/r.width))
  }
  window.onresize=draw
  window.onkeydown=e=>{
    if(dialog.open||e.target===picker||e.target===buffer||e.ctrlKey||e.altKey||e.metaKey||busy||e.repeat)return
    const action:Record<string,string>={' ':'play',home:'home'}
    const key=action[e.key.toLowerCase()]
    if(key&&session?.length){e.preventDefault();el(key).click()}
  }
  openSession('startup')
  poll()
},{once:true})
