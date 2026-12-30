type SectionMove={start:number,end:number,target:string}

function sectionTime(frame:number,rate:number){
  const ms=Math.round(frame*1000/rate)
  return Math.floor(ms/60000)+':'+String(Math.floor(ms/1000)%60).padStart(2,'0')+'.'+String(ms%1000).padStart(3,'0')
}

function sectionFrame(value:string,rate:number,length:number){
  const time=value.trim()
  if(time===sectionTime(length,rate))return length
  if(!/^(?:\d+:[0-5]?\d|\d+)(?:\.\d+)?$/.test(time))return NaN
  const [seconds,minutes='0']=time.split(':').reverse()
  return Math.round((Number(minutes)*60+Number(seconds))*rate)
}

function sectionProblem(parts:{start:number,end:number}[],length:number){
  const sorted=[...parts].sort((a,b)=>a.start-b.start)
  for(const [i,p] of sorted.entries()){
    if(!(p.start>=0&&p.end<=length&&p.start<p.end))return 'Enter start and end times within the track, in seconds or m:ss.sss.'
    if(i&&sorted[i-1].end>p.start)return 'Sections overlap. Adjust the times or remove one.'
  }
  return ''
}

type MergePart={start:number,end:number,source:string}

function anchoredStart(total:number,span:number,frame:number,ratio:number){
  return Math.max(0,Math.min(total-span,Math.round(frame-ratio*span)))
}

type SectionView={start:number,span:number,peaks?:number[]}

function nextSectionView(part:{start:number,end:number},view:SectionView){
  const length=part.end-part.start
  if(length<=0||length>=view.span||part.start<view.start||part.end>view.start+view.span)return null
  // Leave room to adjust both edges. A second click fits the selection exactly.
  const padded=Math.ceil(length*1.3)
  const span=padded<view.span?padded:length
  const center=(part.start+part.end)/2-view.start
  return {start:view.start+anchoredStart(view.span,span,center,.5),span}
}

function paintPeaks(ctx:CanvasRenderingContext2D,track:{peaks:number[],frames:number},origin:number,span:number,color:string){
  const {width,height}=ctx.canvas,{peaks,frames}=track
  if(!width||!frames||!span)return
  const scale=peaks.length/frames,max=Math.max(.001,...peaks)
  ctx.fillStyle=color
  for(let x=0;x<width;x++){
    const first=Math.floor((origin+x*span/width)*scale)
    if(first>=peaks.length)break
    const end=Math.min(peaks.length,Math.ceil((origin+(x+1)*span/width)*scale))
    let peak=0
    for(let j=first;j<end;j++)peak=Math.max(peak,peaks[j])
    const h=Math.max(1,height*.82*peak/max)
    ctx.fillRect(x,(height-h)/2,1,h)
  }
}

function sectionWaveform(canvas:HTMLCanvasElement,track:Session['tracks'][number],length:number,view?:SectionView){
  const {start:origin,span,peaks}=view??{start:0,span:length}
  const {width:w,height:h}=canvas,ctx=canvas.getContext('2d')!
  const x=(f:number)=>(f-origin)*w/span
  ctx.clearRect(0,0,w,h)
  const color=trackColor(session.tracks.indexOf(track))
  if(peaks)paintPeaks(ctx,{frames:span,peaks},0,span,color)
  else paintPeaks(ctx,track,origin,span,color)
  function shade(start:number,end:number,color:string){
    ctx.fillStyle=color
    ctx.globalAlpha=.25
    ctx.fillRect(x(start),0,x(end)-x(start),h)
    ctx.globalAlpha=1
    for(const edge of [start,end])ctx.fillRect(x(edge)-2,0,4,h)
  }
  return {ctx,x,shade}
}

function bindSections(){
  const dialog=el('sections') as HTMLDialogElement
  const canvas=el('sectionWave') as HTMLCanvasElement
  const apply=el('sectionApply') as HTMLButtonElement
  const split=el('sectionSplit') as HTMLButtonElement
  const rows=el('sectionRows')
  let source:Session['tracks'][number], parts:SectionMove[]=[], cursor=0, anchor:number|null=null
  const time=(frame:number)=>sectionTime(frame,session.rate)
  function drawSections(){
    const {ctx,x,shade}=sectionWaveform(canvas,source,source.frames)
    parts.forEach(p=>{
      const i=session.tracks.findIndex(t=>t.id===p.target)
      if(p.start>=0&&p.end>p.start)shade(p.start,p.end,i<0?'#82ebc0':trackColor(i))
    })
    if(anchor!==null)shade(anchor,cursor,'#ffffff')
    ctx.fillStyle='#fff'
    ctx.fillRect(x(cursor)-1,0,3,canvas.height)
    text('sectionCursor',time(cursor))
    const problem=sectionProblem(parts,source.frames)
    text('sectionError',problem)
    apply.disabled=!!problem||!parts.length||parts.some(p=>!p.target)
    split.disabled=!!problem||cursor<=0||cursor>=source.frames||
      (parts.length>0&&!parts.some(p=>p.start<cursor&&cursor<p.end))
  }
  function refreshRows(){
    rows.replaceChildren()
    for(const p of parts){
      const row=document.createElement('div')
      row.className='sectionRow'
      function label(title:string,control:HTMLElement){
        const l=document.createElement('label')
        l.append(title,control)
        row.append(l)
      }
      for(const key of ['start','end'] as const){
        const input=document.createElement('input')
        input.value=Number.isFinite(p[key])?time(p[key]):''
        input.oninput=()=>{p[key]=sectionFrame(input.value,session.rate,source.frames);drawSections()}
        input.onblur=()=>{if(Number.isFinite(p[key]))input.value=time(p[key])}
        label(key==='start'?'Start':'End',input)
      }
      const select=document.createElement('select')
      select.add(new Option('Choose track…',''))
      session.tracks.forEach((t,i)=>{
        if(t.id!==source.id&&t.frames)select.add(new Option((i+1)+' · '+t.name,t.id))
      })
      select.value=p.target
      const tint=()=>{
        const i=session.tracks.findIndex(t=>t.id===p.target)
        row.style.borderColor=i<0?'#82ebc0':trackColor(i)
      }
      select.onchange=()=>{p.target=select.value;tint();drawSections()}
      tint()
      label('Move to',select)
      const remove=document.createElement('button')
      remove.type='button'
      remove.textContent='×'
      remove.title='Remove section'
      remove.onclick=()=>{parts.splice(parts.indexOf(p),1);refreshRows()}
      row.append(remove)
      rows.append(row)
    }
    drawSections()
  }
  function add(start:number,end:number){
    parts.push({start,end,target:''})
    refreshRows()
    rows.scrollTop=rows.scrollHeight
  }
  split.onclick=()=>{
    const p=parts.find(p=>p.start<cursor&&cursor<p.end)
    if(!parts.length)parts.push({start:0,end:cursor,target:''})
    const end=p?.end??source.frames
    if(p)p.end=cursor
    add(cursor,end)
  }
  el('sectionAdd').onclick=()=>{
    let start=0
    for(const p of [...parts].sort((a,b)=>a.start-b.start)){
      if(start<p.start){add(start,p.start);return}
      start=p.end
    }
    if(start<source.frames)add(start,source.frames)
    else text('sectionError','Click the waveform and split a section, or shorten an existing section first.')
  }
  const frameAt=(e:PointerEvent)=>{
    const rect=canvas.getBoundingClientRect()
    return Math.round(source.frames*Math.min(1,Math.max(0,(e.clientX-rect.left)/rect.width)))
  }
  canvas.onpointerdown=e=>{
    if(e.button||!e.isPrimary)return
    canvas.setPointerCapture(e.pointerId)
    cursor=anchor=frameAt(e)
    drawSections()
  }
  canvas.onpointermove=e=>{
    if(anchor===null||!e.isPrimary)return
    cursor=frameAt(e)
    drawSections()
  }
  canvas.onpointercancel=()=>{anchor=null;drawSections()}
  canvas.onpointerup=e=>{
    if(anchor===null||!e.isPrimary)return
    const start=anchor
    anchor=null
    cursor=frameAt(e)
    if(Math.abs(start-cursor)*canvas.clientWidth/source.frames>=3)add(Math.min(start,cursor),Math.max(start,cursor))
    else drawSections()
  }
  el('menuSections').onclick=()=>{
    if(busy||separating||analyzing)return
    source=session.tracks[selectedIndex()]
    parts=[]
    anchor=null
    cursor=Math.min(playheadFrame,source.frames)
    text('sectionSource',source.name)
    text('sectionLength',time(source.frames))
    refreshRows()
    dialog.showModal()
  }
  el('sectionCancel').onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(busy)e.preventDefault()}
  el('sectionsForm').onsubmit=async e=>{
    e.preventDefault()
    if(busy||!session.project||apply.disabled)return
    busy=true
    dialog.inert=true
    text('sectionApply','Moving…')
    try{
      await queue
      await flush()
      const result=await api.move_sections(session.project,source.id,parts)
      selectedId=result.selected
      const main=document.querySelector('main')!,scroll=main.scrollTop
      load(result.session,structuredClone(result.session.settings))
      main.scrollTop=scroll
      dialog.close()
      state(await api.status())
      savedStatus()
    }catch(e){text('sectionError',String(e))}
    finally{
      dialog.inert=false
      busy=false
      text('sectionApply','Move sections')
      if(closing)requestClose()
    }
  }
}

type PartRange={start:number,end:number,source:string|null}
type PartTrack=Pick<Session['tracks'][number],'id'|'frames'>

function partsForTrack(ranges:PartRange[],track:PartTrack):MergePart[]{
  if(!track.frames)return []
  return ranges.filter(r=>r.source===track.id||r.source===null&&!(r.start>=track.frames))
    .map(r=>({source:track.id,start:r.start,end:r.source===null?Math.min(r.end,track.frames):r.end}))
}

// Re-link only exact matches across all online tracks. Never overwrite an independent edit.
function linkMatching(parts:MergePart[],tracks:PartTrack[]):PartRange[]{
  const online=tracks.filter(t=>t.frames)
  const groups=new Map<string,MergePart[]>()
  for(const p of parts){
    const key=p.start+'-'+p.end
    if(!groups.has(key))groups.set(key,[])
    groups.get(key)!.push(p)
  }
  const out:PartRange[]=[]
  for(const group of groups.values()){
    if(group.length===online.length&&online.every(t=>group.some(p=>p.source===t.id)))
      out.push({...group[0],source:null})
    else out.push(...group)
  }
  return out
}

function bindMergeParts(){
  const dialog=el('mergeParts') as HTMLDialogElement
  const name=el('partsName') as HTMLInputElement
  const mode=el('partsMode') as HTMLSelectElement
  const lock=el('partsLock') as HTMLInputElement
  const apply=el('partsApply') as HTMLButtonElement
  const lanes=el('partsLanes')
  const time=(frame:number)=>sectionTime(frame,session.rate)
  type Track=Session['tracks'][number]
  type Lane={track:Track,paint:()=>void,rows:()=>void}
  let editors:Lane[]=[],ranges:PartRange[]=[],length=0,cursor=0
  let drag:{track:Track,start:number}|null=null
  const parts=()=>editors.flatMap(l=>partsForTrack(ranges,l.track))
  function update(){
    const used=parts(),count=new Set(used.map(p=>p.source)).size
    let problem=''
    for(const {track} of editors){
      const msg=sectionProblem(partsForTrack(ranges,track),track.frames)
      if(msg){problem=track.name+' — '+msg;break}
    }
    for(const r of ranges){
      if(r.source===null&&!(r.start>=0&&r.start<r.end&&r.end<=length)){
        problem='Enter start and end times within the timeline.'
        break
      }
    }
    text('partsHelp',lock.checked?'Drag once to select the same time on all tracks.':'Drag on each waveform to select different times.')
    text('partsCount',ranges.length+(ranges.length===1?' section':' sections')+' · '+count+' tracks')
    text('partsError',problem)
    text('partsHint','Uses audio before gain and pan, including muted tracks. '+(mode.value==='copy'?
      'The new track starts muted. Originals stay unchanged.':
      'The new track starts unmuted. Selected audio will be removed from the sources.'))
    apply.disabled=count<2||!!problem||!name.value.trim()
  }
  function refresh(editing?:Track){
    for(const l of editors){
      if(l.track!==editing)l.rows()
      l.paint()
    }
    update()
  }
  function append(track:Track,start:number,end:number){
    if(start===end)return
    ranges.push({start,end,source:lock.checked?null:track.id})
    refresh()
  }
  lock.onchange=()=>{
    drag=null
    ranges=lock.checked?linkMatching(parts(),editors.map(l=>l.track)):parts()
    refresh()
  }
  function lane(track:Track){
    const div=document.createElement('div')
    div.className='partLane'
    div.innerHTML='<div class="line"><b></b><span class="space"></span><small></small><button type="button">Add section</button></div><canvas width="1800" height="160"></canvas><div></div>'
    lanes.append(div)
    const index=session.tracks.indexOf(track),color=trackColor(index)
    const title=div.querySelector('b')!,stamp=div.querySelector('small')!
    title.textContent=(index+1)+' · '+track.name
    title.title=track.name
    title.style.color=color
    const canvas=div.querySelector('canvas')!,add=div.querySelector('button')!
    const container=div.lastElementChild!
    function paint(){
      const {ctx,x,shade}=sectionWaveform(canvas,track,length)
      for(const p of partsForTrack(ranges,track))if(p.end>p.start)shade(p.start,p.end,color)
      const preview=drag&&(lock.checked||drag.track===track)?drag:null
      if(preview)shade(Math.min(track.frames,preview.start),Math.min(track.frames,cursor),'#fff')
      ctx.fillStyle='white'
      ctx.fillRect(x(cursor)-1,0,3,canvas.height)
      stamp.textContent=!track.frames?'Offline':!preview?time(cursor)+' / '+time(track.frames):
        time(Math.min(preview.start,cursor))+' – '+time(Math.max(preview.start,cursor))
    }
    function rows(){
      container.replaceChildren()
      if(!track.frames)return
      for(const p of ranges){
        if(p.source!==null&&p.source!==track.id)continue
        const row=document.createElement('div')
        row.className='sectionRow'
        row.style.borderColor=color
        const shared=p.source===null
        for(const k of ['start','end'] as const){
          const label=document.createElement('label'),input=document.createElement('input')
          input.value=Number.isFinite(p[k])?time(p[k]):''
          input.oninput=()=>{
            p[k]=sectionFrame(input.value,session.rate,shared?length:track.frames)
            refresh(track)
          }
          input.onblur=()=>{if(Number.isFinite(p[k]))input.value=time(p[k])}
          label.append(k==='start'?'Start':'End',input)
          row.append(label)
        }
        const remove=document.createElement('button')
        remove.type='button'
        remove.textContent=shared?'Remove on all':'Remove'
        remove.onclick=()=>{ranges.splice(ranges.indexOf(p),1);refresh()}
        row.append(remove)
        container.append(row)
      }
    }
    add.disabled=!track.frames
    add.onclick=()=>{
      const limit=lock.checked?length:track.frames
      const taken=lock.checked?ranges:partsForTrack(ranges,track)
      let start=0
      for(const p of [...taken].sort((a,b)=>a.start-b.start)){
        if(start<p.start){append(track,start,p.start);return}
        start=Math.max(start,p.end)
      }
      if(start<limit)append(track,start,limit)
      else text('partsError','Shorten or remove a section to make room for another.')
    }
    const frameAt=(e:PointerEvent)=>{
      const rect=canvas.getBoundingClientRect()
      return Math.min(lock.checked?length:track.frames,Math.max(0,Math.round(length*(e.clientX-rect.left)/rect.width)))
    }
    canvas.onpointerdown=e=>{
      if(e.button||!e.isPrimary||!track.frames)return
      canvas.setPointerCapture(e.pointerId)
      cursor=frameAt(e)
      drag={track,start:cursor}
      editors.forEach(l=>l.paint())
    }
    canvas.onpointermove=e=>{
      if(drag?.track!==track||!e.isPrimary)return
      cursor=frameAt(e)
      editors.forEach(l=>l.paint())
    }
    canvas.onpointercancel=()=>{drag=null;editors.forEach(l=>l.paint())}
    canvas.onpointerup=e=>{
      if(drag?.track!==track||!e.isPrimary)return
      const start=drag.start
      drag=null
      cursor=frameAt(e)
      if(Math.abs(start-cursor)*canvas.clientWidth/length>=3)append(track,Math.min(start,cursor),Math.max(start,cursor))
      else editors.forEach(l=>l.paint())
    }
    paint()
    return {track,rows,paint}
  }
  function open(){
    if(busy||separating||selection.size<2)return
    if(analyzing){text('actionError','Wait for analysis to finish before merging sections.');return}
    const tracks=session.tracks.filter(t=>selection.has(t.id))
    const actions=el('actions') as HTMLDialogElement
    if(actions.open)actions.close()
    length=Math.max(1,...tracks.map(t=>t.frames))
    cursor=Math.min(length,playheadFrame)
    lanes.replaceChildren()
    ranges=[]
    drag=null
    lock.checked=true
    editors=tracks.map(lane)
    mode.value='copy'
    name.value='Merged sections'
    update()
    dialog.showModal()
    lanes.scrollTop=0
    name.select()
  }
  el('menuMergeSections').onclick=el('chooseSections').onclick=open
  mode.onchange=name.oninput=update
  el('partsCancel').onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(busy)e.preventDefault()}
  el('partsForm').onsubmit=async e=>{
    e.preventDefault()
    if(busy||apply.disabled||!session.project)return
    busy=true
    dialog.inert=true
    apply.textContent='Merging…'
    try{
      await queue
      await flush()
      const result=await api.merge_sections(session.project,parts(),name.value.trim(),mode.value)
      selectedId=result.selected
      load(result.session,structuredClone(result.session.settings))
      dialog.close()
      el('rows').children[selectedIndex()]?.scrollIntoView({block:'nearest'})
      state(await api.status())
      savedStatus()
    }catch(e){text('partsError',String(e))}
    finally{
      busy=false
      dialog.inert=false
      apply.textContent='Merge sections'
      if(closing)requestClose()
    }
  }
}
