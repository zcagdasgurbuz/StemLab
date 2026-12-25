type Catalog = {
  models:{id:string,name:string,stems:string[],size:number,source:string,location:string}[]
  devices:Record<string,string>
  warnings:string[]
  folder:string
  shared:string|null
  extra:string[]
  checks:{name:string,result:string}[]
  downloads:{id:string,name:string,file:string,size:number}[]
}
type ModelState = {status:string, key?:string, device?:string, error?:string}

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

  function details(){
    const item=catalog.models.find(m=>m.id===key.value)
    text('modelInfo',item?
      [item.source,item.stems.length+' stems',Math.round(item.size/1048576)+' MiB on disk'].join(' · '):
      'No compatible models found.')
    text('modelPath',item?.location||'')
    el('stemDetails').hidden=!item
    text('stemNames',item?.stems.join(' · ')||'')
  }
  function show(state:ModelState){
    loading=state.status==='Loading'
    const active=loading||state.status==='Loaded'
    if(state.key)key.value=state.key
    if(state.device)device.value=state.device
    key.disabled=device.disabled=active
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
    if(dialog.open||loading)timer=window.setTimeout(pollModel,750)
  }
  async function pollModel(){
    if(updating)return
    try{
      const state=await api.model_status()
      if(!updating&&catalog)show(state)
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
    el('downloads').replaceChildren()
    for(const m of catalog.downloads){
      const installed=catalog.models.some(x=>x.id===m.id)
      const line=row('downloads',m.name,m.file+' · '+Math.round(m.size/1048576)+' MiB')
      actionButton(line,installed?'Download again':'Download',()=>link(m.id))
    }
  }
  async function change(action:'refresh'|'load'|'unload',folder?:number|null){
    if(updating)return
    updating=true
    add.disabled=true
    el('folders').querySelectorAll('button').forEach(b=>b.disabled=true)
    refresh.disabled=prepare.disabled=release.disabled=key.disabled=device.disabled=true
    text('loadStatus',action==='refresh'?'Scanning…':action==='load'?'Loading…':'Unloading…')
    try{
      if(action==='refresh'){
        const oldKey=key.value, oldDevice=device.value
        if(folder!==undefined)await api.model_folder(folder)
        catalog=await api.model_catalog()
        key.replaceChildren(...catalog.models.map(m=>new Option(m.name,m.id)))
        device.replaceChildren(...Object.entries(catalog.devices).map(([k,v])=>new Option(v,k)))
        if(catalog.models.some(m=>m.id===oldKey))key.value=oldKey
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
  el('models').onclick=()=>{dialog.showModal();change('refresh')}
  el('hideModels').onclick=()=>dialog.close()
  prepare.onclick=()=>change('load')
  release.onclick=()=>change('unload')
  refresh.onclick=()=>change('refresh')
}
