type Setting = { mute:boolean, solo:boolean, gain:number, pan:number }
type Session = { rate:number, length:number, settings:Setting[], tracks:{name:string,frames:number,peaks:number[]}[] }
type State = { playing:boolean, frame:number, peak:number, underruns:number, latency?:number|null }
interface Bridge {
  startup(): Promise<Session|null>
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
let api:Bridge, session:Session, banks:Setting[][], slot=0, playing=false, busy=false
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
  el('cursor').style.left='calc(var(--strip) + (100% - var(--strip)) * '+s.frame/session.length+')'
  const meter=el('meter').firstElementChild as HTMLElement
  meter.style.width=Math.min(100,100*s.peak)+'%'
  meter.style.background=s.peak>1?'#ff8465':'var(--mint)'
  const buffer=el('buffer') as HTMLSelectElement
  buffer.disabled=playing
  text('latency',s.latency?s.latency+' ms':'')
  text('drops',s.underruns?'Underruns '+s.underruns:'')
}
function transport(play:boolean|null, frame:number|null=null){
  if(!session||busy)return
  revision++
  command(async()=>{state(await api.transport(play,frame)); revision++})
}
function draw(){
  if(!session)return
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
  const mix=banks[slot], solo=mix.some(s=>s.solo)
  el('a').classList.toggle('on',!slot)
  el('b').classList.toggle('on',!!slot)
  text('copy',slot?'Copy B → A':'Copy A → B')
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
  }
}
function load(data:Session){
  session=data
  slot=0
  banks=[structuredClone(data.settings),structuredClone(data.settings)]
  el('rows').replaceChildren()
  el('empty').hidden=true
  text('count',String(data.tracks.length))
  text('info',(data.rate/1000)+' kHz  ·  Stereo  ·  In memory')
  text('end','/ '+clock(data.length/data.rate))
  data.tracks.forEach((track,i)=>{
    const row=(el('track') as HTMLTemplateElement).content.firstElementChild!.cloneNode(true) as HTMLElement
    row.style.setProperty('--color',colors[i%colors.length])
    row.querySelector('b')!.textContent=track.name
    row.querySelector('b')!.title=track.name
    row.querySelector('.number')!.textContent=String(i+1).padStart(2,'0')
    for(const key of ['mute','solo'] as const){
      row.querySelector<HTMLButtonElement>('.'+key)!.onclick=()=>{
        const s=banks[slot][i]
        s[key]=!s[key]
        if(key==='solo'&&s.solo)s.mute=false
        if(key==='mute'&&s.mute)s.solo=false
        refresh()
      }
    }
    const [gain,pan]=row.querySelectorAll('input')
    gain.oninput=()=>{banks[slot][i].gain=taper(Number(gain.value),position,decibels);refresh()}
    pan.oninput=()=>{banks[slot][i].pan=Number(pan.value)/100;refresh()}
    for(const input of [gain,pan])input.ondblclick=()=>{input.value=input===gain?'75':'0';input.dispatchEvent(new Event('input'))}
    el('rows').append(row)
  })
  refresh(false)
  draw()
  state({playing:false,frame:0,peak:0,underruns:0})
}
async function openSession(first=false){
  if(busy)return
  busy=true
  el('desk').inert=true
  el('tools').inert=true
  text('message','Loading audio…')
  try{
    await queue
    const data=await (first?api.startup():api.choose())
    if(data)load(data)
    text('message',session?'Ready · Changes are session only':'Select one or more audio files')
  }catch(e){error(e)}
  finally{
    text('empty','Open stems to load audio files together on one timeline.')
    el('desk').inert=false
    el('tools').inert=false
    busy=false
  }
}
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
  el('open').onclick=()=>openSession()
  el('home').onclick=()=>transport(null,0)
  el('play').onclick=()=>transport(!playing)
  el('stop').onclick=()=>transport(false,0)
  el('reset').onclick=()=>{if(session){banks[slot]=structuredClone(session.settings);refresh()}}
  el('desk').onclick=e=>{
    const lane=(e.target as HTMLElement).closest('.lane')
    if(!lane||!session)return
    const r=lane.getBoundingClientRect()
    transport(null,Math.round(session.length*(e.clientX-r.left)/r.width))
  }
  ;['a','b'].forEach((key,i)=>el(key).onclick=()=>{if(session){slot=i;refresh()}})
  el('copy').onclick=()=>{
    if(session){banks[1-slot]=structuredClone(banks[slot]);text('message',slot?'Copied B to A':'Copied A to B')}
  }
  window.onresize=draw
  window.onkeydown=e=>{
    if(e.target===buffer||e.ctrlKey||e.altKey||e.metaKey||busy||e.repeat)return
    const action:Record<string,string>={' ':'play',a:'a',b:'b',home:'home'}
    const key=action[e.key.toLowerCase()]
    if(key){e.preventDefault();el(key).click()}
  }
  openSession(true)
  poll()
},{once:true})
