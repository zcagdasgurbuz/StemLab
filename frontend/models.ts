type Catalog = {
  models:{id:string,name:string,stems:string[],size:number,source:string}[]
  devices:Record<string,string>
  warnings:string[]
  folder:string
}
type ModelState = {status:string, key?:string, device?:string, error?:string}

function bindModels(){
  const dialog=el('modelPanel') as HTMLDialogElement
  const key=el('modelKey') as HTMLSelectElement
  const device=el('device') as HTMLSelectElement
  const prepare=el('prepare') as HTMLButtonElement
  const release=el('release') as HTMLButtonElement
  const refresh=el('rescan') as HTMLButtonElement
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
  async function change(action:'refresh'|'load'|'unload'){
    if(updating)return
    updating=true
    refresh.disabled=prepare.disabled=release.disabled=key.disabled=device.disabled=true
    text('loadStatus',action==='refresh'?'Scanning…':action==='load'?'Loading…':'Unloading…')
    try{
      if(action==='refresh'){
        const oldKey=key.value, oldDevice=device.value
        catalog=await api.model_catalog()
        key.replaceChildren(...catalog.models.map(m=>new Option(m.name,m.id)))
        device.replaceChildren(...Object.entries(catalog.devices).map(([k,v])=>new Option(v,k)))
        if(catalog.models.some(m=>m.id===oldKey))key.value=oldKey
        if(oldDevice in catalog.devices)device.value=oldDevice
        text('modelWarning',catalog.warnings.join(' · ')||(!device.value?'No ONNX runtime found.':''))
        text('modelPath','Local models · '+catalog.folder)
      }else if(action==='load'){
        await api.model_load(key.value,device.value)
      }else{
        await api.model_unload()
      }
      show(await api.model_status())
      lastMemory=0
    }catch(e){
      refresh.disabled=false
      text('modelWarning',String(e))
      text('loadStatus','Unavailable')
    }finally{
      updating=false
      schedule()
    }
  }
  key.onchange=details
  el('models').onclick=()=>{dialog.showModal();change('refresh')}
  el('hideModels').onclick=()=>dialog.close()
  prepare.onclick=()=>change('load')
  release.onclick=()=>change('unload')
  refresh.onclick=()=>change('refresh')
}
