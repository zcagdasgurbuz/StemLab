type Catalog = {
  models:{id:string,name:string,stems:string[],size:number,source:string,location:string}[]
  devices:Record<string,string>
  warnings:string[]
  folder:string
  shared:string|null
  extra:string[]
  checks:{name:string,result:string}[]
  missing:string[]
}
type ModelState = {done?:number,total?:number,status:string, key?:string, device?:string, error?:string}

function bindModels(){
  const dialog=el('modelPanel') as HTMLDialogElement
  const key=el('modelKey') as HTMLSelectElement
  const device=el('device') as HTMLSelectElement
  const prepare=el('prepare') as HTMLButtonElement
  const release=el('release') as HTMLButtonElement
  const refresh=el('rescan') as HTMLButtonElement
  const add=el('addFolder') as HTMLButtonElement
  let catalog:Catalog
  let updating=false
  let loading=false
  let timer=0
  let lastMemory=0

  const filter=el('findModel') as HTMLInputElement
  function listModels(previous:string){
    const terms=filter.value.toLowerCase().trim().split(/\s+/)
    const matches=catalog.models.filter(m=>{
      const label=[m.name,...m.stems].join(' ').toLowerCase().replaceAll('-',' ')
      return terms.every(t=>label.includes(t.replaceAll('-',' ')))
    })
    key.replaceChildren(...matches.map(m=>new Option(m.name,m.id)))
    if(matches.some(m=>m.id===previous))key.value=previous
  }
  filter.oninput=()=>{
    listModels(key.value)
    prepare.disabled=!key.value||!device.value
    details()
  }
  const start=el('splitStart') as HTMLButtonElement
  const cancel=el('jobCancel') as HTMLButtonElement
  const search=el('findStem') as HTMLInputElement
  const meter=el('jobMeter') as HTMLProgressElement
  let source=-1, rendered='', ready=false, cancelling=false
  const inputs=()=>Array.from(document.querySelectorAll<HTMLInputElement>('#choices input'))
  const selected=()=>inputs().filter(c=>c.checked).map(c=>c.value)
  function count(){
    const n=selected().length
    start.disabled=!ready||!n||separating
    start.textContent=n?'Separate ('+n+')':'Separate'
  }
  function choices(item:Catalog['models'][number]){
    if(rendered===item.id)return
    rendered=item.id
    search.value=''
    el('choices').replaceChildren()
    for(const name of item.stems){
      const label=document.createElement('label')
      const box=document.createElement('input')
      box.type='checkbox'
      box.value=name
      box.checked=item.stems.length<=6
      box.onchange=count
      label.append(box,name.replaceAll('-',' '))
      el('choices').append(label)
    }
  }
  search.oninput=()=>{
    for(const c of inputs())c.parentElement!.hidden=!c.parentElement!.textContent!.toLowerCase().includes(search.value.trim().toLowerCase())
  }
  for(const id of ['allStems','noStems'])el(id).onclick=()=>{
    for(const c of inputs())c.checked=id==='allStems'
    count()
  }
  function details(){
    const item=catalog.models.find(m=>m.id===key.value)
    text('modelInfo',item?
      [item.source,item.stems.length+' stems',Math.round(item.size/1048576)+' MiB on disk'].join(' · '):
      filter.value?'No matching models.':'No compatible models found.')
    text('modelPath',item?.location||'')
    el('stemDetails').hidden=!item||source>=0
    el('splitBox').hidden=!item||source<0
    if(item&&source>=0)choices(item)
    count()
    text('stemNames',item?.stems.join(' · ')||'')
  }
  function show(state:ModelState){
    ready=state.status==='Loaded'
    loading=state.status==='Loading'
    const active=loading||ready||separating
    if(state.key)key.value=state.key
    if(state.device)device.value=state.device
    filter.disabled=key.disabled=device.disabled=active
    prepare.disabled=active||!key.value||!device.value
    release.disabled=!active
    refresh.disabled=active
    add.disabled=active
    el('folders').querySelectorAll('button').forEach(b=>b.disabled=active)
    text('folderHint',active?'Unload the model to edit folders.':'Only the selected folders are scanned, excluding subfolders.')
    el('setupPrompt').hidden=!!key.value&&!!device.value&&!state.error
    text('release',loading?'Cancel':'Unload')
    text('loadStatus',state.error||state.status)
    el('loadedDot').hidden=!active
    details()
  }
  async function memory(){
    const meter=el('vram') as HTMLProgressElement
    const gpu=await api.model_memory()
    text('gpuName',gpu?.name||'GPU monitoring unavailable')
    text('gpuValue',gpu?gpu.used+' / '+gpu.total+' MiB':'')
    meter.hidden=!gpu
    meter.title='Total VRAM usage across all applications'
    if(gpu){meter.max=gpu.total;meter.value=gpu.used}
  }
  function schedule(){
    clearTimeout(timer)
    if(!separating&&(dialog.open||loading||ready))timer=window.setTimeout(pollModel,dialog.open||loading?750:3000)
  }
  async function pollModel(){
    if(updating)return
    try{
      const state=await api.model_status()
      if(!updating&&catalog&&!separating)show(state)
      if(dialog.open&&Date.now()-lastMemory>1800){
        lastMemory=Date.now()
        await memory()
      }
    }catch(e){text('loadStatus',String(e))}
    finally{schedule()}
  }
  function view(id:string){
    for(const tab of document.querySelectorAll<HTMLButtonElement>('#modelTabs button')){
      const active=tab.dataset.view===id
      tab.setAttribute('aria-pressed',String(active))
      el(tab.dataset.view!).hidden=!active
    }
    dialog.scrollTop=0
  }
  async function link(id:string){
    try{await api.model_link(id)}
    catch(e){text('modelWarning',String(e))}
  }
  function row(target:string,title:string,subtitle:string){
    const line=document.createElement('div')
    line.className='setupRow'
    const label=document.createElement('div')
    const caption=document.createElement('small')
    caption.textContent=subtitle
    label.textContent=title
    label.append(caption)
    line.append(label)
    el(target).append(line)
    return line
  }
  function actionButton(parent:HTMLElement,label:string,fn:()=>void){
    const b=document.createElement('button')
    b.textContent=label
    b.onclick=fn
    parent.append(b)
  }
  function setup(){
    el('folders').replaceChildren()
    row('folders','Local models',catalog.folder)
    if(catalog.shared)row('folders','INTERSECT',catalog.shared)
    catalog.extra.forEach((path,i)=>{
      actionButton(row('folders','Additional folder',path),'Remove',()=>change('refresh',i))
    })
    el('checks').replaceChildren()
    for(const check of catalog.checks){
      const line=row('checks',check.name,check.result)
      line.classList.add(check.result==='Ready'?'ready':'missing')
    }
    const cpu=!!catalog.devices.cpu
    const gpu=!!(catalog.devices.dml||catalog.devices.cuda||catalog.devices.shared)
    text('runtimeHelp',cpu&&gpu?'CPU and GPU are available. You only need one GPU provider.':
      !cpu?'CPU support is missing. Follow the installation steps below.':
      'CPU is available. For GPU acceleration, install DirectML or configure CUDA.')
    ;(el('instructions') as HTMLDetailsElement).open=!cpu||!gpu
    text('availability',catalog.missing.length?
      'Available to add — '+catalog.missing.join(', '):
      'Both built-in models are installed. Select one in Models to load it.')
    const guide=el('installGuide') as HTMLDetailsElement
    guide.open=!!catalog.missing.length
  }
  async function change(action:'refresh'|'load'|'unload',folder?:number|null){
    if(updating)return
    updating=true
    start.disabled=true
    add.disabled=true
    el('folders').querySelectorAll('button').forEach(b=>b.disabled=true)
    filter.disabled=refresh.disabled=prepare.disabled=release.disabled=key.disabled=device.disabled=true
    text('loadStatus',action==='refresh'?'Scanning…':action==='load'?'Loading…':'Unloading…')
    try{
      if(action==='refresh'){
        const oldKey=key.value, oldDevice=device.value
        if(folder!==undefined)await api.model_folder(folder)
        catalog=await api.model_catalog()
        filter.value=''
        listModels(oldKey)
        device.replaceChildren(...Object.entries(catalog.devices).map(([k,v])=>new Option(v,k)))
        if(oldDevice in catalog.devices)device.value=oldDevice
        text('modelWarning',catalog.warnings.join(' · ')||(!device.value?'No ONNX runtime found.':''))
        setup()
      }else if(action==='load'){
        await api.model_load(key.value,device.value)
      }else{
        await api.model_unload()
      }
      show(await api.model_status())
      lastMemory=0
    }catch(e){
      refresh.disabled=add.disabled=false
      text('modelWarning',String(e))
      text('loadStatus','Unavailable')
    }finally{
      updating=false
      schedule()
    }
  }
  document.querySelectorAll<HTMLButtonElement>('#modelTabs button').forEach(b=>b.onclick=()=>view(b.dataset.view!))
  dialog.querySelectorAll<HTMLButtonElement>('[data-link]').forEach(b=>b.onclick=()=>link(b.dataset.link!))
  el('setupPrompt').onclick=()=>view('setupView')
  add.onclick=()=>change('refresh',null)
  key.onchange=details
  selectSource=i=>{
    if(separating)return error('Finish or cancel separation first.')
    if(busy||updating)return
    source=i
    rendered=''
    el('sourceCard').hidden=i<0
    if(i>=0){
      const track=session.tracks[i]
      text('sourceType','Separating · Track '+(i+1)+' · '+(track.parent?'Stem':track.kind==='merge'?'Merged track':track.kind==='duplicate'?'Copy':'Source'))
      text('sourceName',track.name)
      text('sourceParent',track.parent?'Separated from '+track.parent:'')
    }
    el('splitBox').hidden=true
    view('libraryView')
    dialog.showModal()
    change('refresh')
  }
  el('models').onclick=()=>selectSource(-1)
  cancel.onclick=()=>{cancelling=true;cancel.disabled=true;text('jobInfo','Cancelling...')}
  start.onclick=async()=>{
    if(updating||separating||busy||source<0||!ready)return
    let finishing=false
    const track=session.tracks[source], names=selected()
    if(!names.length)return
    separating=true
    updateSelection()
    cancelling=false
    cancel.disabled=false
    dialog.close()
    clearTimeout(timer)
    el('job').hidden=false
    text('jobName','Separating '+track.name)
    text('jobInfo','Starting...')
    meter.removeAttribute('value')
    try{
      await api.split_start(track.id,names)
      while(!cancelling){
        await new Promise(resolve=>setTimeout(resolve,350))
        if(busy||cancelling)continue
        const s=await api.model_status()
        if(busy||cancelling)continue
        if(s.status==='Complete'){
          finishing=busy=true
          cancel.disabled=true
          el('desk').inert=true
          text('jobInfo','Saving tracks...')
          await queue
          await flush()
          const result=await api.split_finish()
          const main=document.querySelector('main')!, scroll=main.scrollTop
          const tracks=session.tracks.slice()
          const index=tracks.findIndex(t=>t.id===track.id)
          tracks[index]={...tracks[index],source:true}
          tracks.splice(index+1,0,...result.tracks)
          selectedId=result.tracks[0].id
          load({...session,tracks,
            settings:result.settings},structuredClone(result.settings))
          main.scrollTop=scroll
          el("rows").children[index+1].scrollIntoView({block:"nearest"})
          state(await api.status())
          text('message','Source muted · Added '+names.length+(names.length===1?' stem':' stems'))
          return
        }
        if(s.status!=='Separating')throw Error(s.error||'Worker stopped.')
        if(s.total){
          meter.max=s.total
          meter.value=s.done||0
          text('jobInfo',Math.round(100*meter.value/meter.max)+'%')
        }
      }
      await api.split_cancel()
      text('message','Cancelled · Model unloaded')
    }catch(e){
      error(e)
      await api.split_cancel().catch(error)
    }finally{
      separating=false
      updateSelection()
      el('job').hidden=true
      el('desk').inert=false
      if(finishing)busy=false
      pollModel()
      if(closing)requestClose()
    }
  }
  el('hideModels').onclick=()=>dialog.close()
  prepare.onclick=()=>change('load')
  release.onclick=()=>change('unload')
  refresh.onclick=()=>change('refresh')
}
