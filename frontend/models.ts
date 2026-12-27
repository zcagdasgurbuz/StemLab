function separationLabel(done:number,total:number){
  if(!done)return 'First chunk of '+total+' (may take several minutes)'
  if(done===total)return 'Finalizing audio...'
  return Math.floor(100*done/total)+'% · '+done+'/'+total+' chunks'
}

type Catalog = {
  tools:{uv:boolean,powershell:boolean,script:boolean,environment:boolean,nvidia:boolean}
  models:{id:string,name:string,stems:string[],size:number,source:string,location:string,category:string,architecture:string,engine:string,description:string,tags:string[],defaults:string[],devices:string[],license:string,params:Record<string,number>,channels:number,rate:number}[]
  available:Catalog['models']
  separatorFolder:string
  devices:Record<string,string>
  warnings:string[]
  folder:string
  appFolder:string|null
  extra:string[]
  checks:{name:string,result:string}[]
  missing:string[]
}
type ModelState = {file?:number,count?:number,done?:number,total?:number,status:string, key?:string, device?:string, error?:string}

function separatorPlan(tools:Catalog['tools'],count:number){
  if(!tools.script)return {step:'blocked',hint:'Restore Setup-Separator.ps1 in the StemLab folder, then choose Refresh.'}
  if(!tools.powershell)return {step:'blocked',hint:'Windows PowerShell is required to run setup.'}
  if(!tools.uv)return {step:'uv',hint:'Install the uv package manager, then restart StemLab to detect it.'}
  return {step:'install',hint:tools.environment?
    'The separator failed its check. Run setup again or choose Refresh after a manual repair.':
    'Install the separator once to use the '+count+' models in Browse. Choose CPU for the smaller download.'}
}

function deviceHint(item:Catalog['models'][number]|undefined,device:string,nvidia:boolean){
  if(!item)return ''
  if(!device)return 'Open Setup to check which devices are available.'
  if(device==='local')return 'Runs on CPU without a model download.'
  if(device==='torch-gpu')return 'PyTorch CUDA uses your NVIDIA GPU for this Browse model.'
  if(device==='torch-cpu'){
    if(item.architecture==='MDX-Net')return item.devices.includes('cuda')?
      'Choose GPU · CUDA for faster MDX-Net separation, or keep CPU to free GPU memory.':
      nvidia?'For GPU processing, check NVIDIA separator and ONNX CUDA in Models > Setup.':'MDX-Net runs on CPU without an NVIDIA GPU.'
    return item.devices.includes('torch-gpu')?'Choose PyTorch CUDA for NVIDIA acceleration, or keep CPU to free GPU memory.':'CPU works without a dedicated GPU.'
  }
  if(device==='cuda')return 'Recommended for NVIDIA. This local model uses ONNX CUDA.'
  if(item.devices.includes('cuda'))return device==='dml'&&item.id==='mvsep-mega-53'?
    'DirectML can be very slow with Mega 53. Choose GPU · CUDA instead.':'Choose GPU · CUDA for NVIDIA acceleration.'
  if(device==='cpu'&&item.id==='mvsep-mega-53')
    return 'CPU is a good fallback for Mega 53 if DirectML is slow.'+(nvidia?' For CUDA, check Models > Setup.':'')
  if(device==='dml'&&item.id==='mvsep-mega-53'&&item.devices.includes('cpu'))
    return 'DirectML can be very slow with Mega 53. Try CPU.'+(nvidia?' For CUDA, check Models > Setup.':'')
  if(device==='dml')return 'DirectML uses your GPU.'+(nvidia?' For ONNX CUDA, check Models > Setup.':'')
  return item.devices.includes('dml')?'CPU keeps the GPU free. Try DirectML for GPU acceleration.':'Runs on CPU.'
}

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

  const category=el('category') as HTMLSelectElement
  let deviceModel=''
  const filter=el('findModel') as HTMLInputElement
  const browse=el('browseSearch') as HTMLInputElement
  const downloadMeter=el('downloadMeter') as HTMLProgressElement
  let downloading=false
  const installRuntime=el('installRuntime') as HTMLButtonElement
  const runtimeDevice=el('runtimeDevice') as HTMLSelectElement
  let installing=false
  el('browseSetup').onclick=el('welcomeSetup').onclick=()=>view('setupView')
  el('setupInstalled').onclick=()=>view('libraryView')
  el('setupBrowse').onclick=()=>view('availableView')
  el('setupFolders').onclick=()=>view('foldersView')
  const installCuda=el('installCuda') as HTMLButtonElement
  installRuntime.onclick=()=>install(runtimeDevice.value)
  installCuda.onclick=()=>install('onnx-cuda')
  async function install(target:string){
    const addon=target==='onnx-cuda'
    if(updating||installing||loading||ready||separating)return
    installing=updating=true
    clearTimeout(timer)
    el('cudaOptions').hidden=el('runtimeOptions').hidden=el('setupLog').hidden=true
    el('runtimeMeter').hidden=false
    refresh.disabled=true
    el('modelTabs').inert=el('setupView').querySelector('section')!.inert=true
    el('runtimeStatus').classList.remove('warning')
    text('runtimeStatus',addon?'Installing and checking ONNX CUDA…':'Installing and checking the separator. You can close this panel and continue mixing.')
    try{
      text('runtimeStatus',await api.model_setup(target))
    }catch(e){
      el('runtimeStatus').classList.add('warning')
      text('runtimeStatus',(addon?'ONNX CUDA setup failed. ':'Separator setup failed. ')+feedback(e))
      el('setupLog').hidden=!String(e).includes('separator-setup.log')
    }finally{
      installing=updating=false
      el('modelTabs').inert=el('setupView').querySelector('section')!.inert=false
      el('runtimeMeter').hidden=true
      await change('refresh')
    }
  }
  function matchesQuery(m:Catalog['models'][number],query:string){
    const norm=(s:string)=>s.toLowerCase().replace(/[-_ ]/g,'')
    const label=norm([m.name,m.category,m.architecture,m.engine,m.description,...m.tags,...m.stems].join(' '))
    return query.trim().split(/\s+/).every(t=>label.includes(norm(t)))
  }
  function available(){
    if(!catalog)return
    const list=el('availableModels')
    list.replaceChildren()
    for(const m of catalog.available.filter(m=>matchesQuery(m,browse.value))){
      const line=row('availableModels',m.name,[m.description,...m.stems].join(' · '))
      actionButton(line,m.size?'Installed':'Download',()=>change('install',undefined,m.id))
      const button=line.querySelector('button')!
      if(m.size||!m.devices.length)button.dataset.locked='1'
      button.disabled=!!button.dataset.locked||loading||ready||updating
    }
    if(!list.children.length)list.textContent='No matching models.'
    el('browseSetup').hidden=!!catalog.devices['torch-cpu']
    text('downloadPath',catalog.separatorFolder)
  }
  browse.oninput=available
  el('cancelDownload').onclick=()=>change('unload')
  function listModels(previous:string){
    const matches=catalog.models.filter(m=>(!category.value||category.value===m.category)&&matchesQuery(m,filter.value))
    key.replaceChildren(...matches.map(m=>new Option(m.name,m.id)))
    if(matches.some(m=>m.id===previous))key.value=previous
  }
  filter.oninput=category.onchange=()=>{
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
    start.textContent=el('outputPicker').hidden?'Process':n?'Process ('+n+')':'Process'
  }
  function choices(item:Catalog['models'][number]){
    if(rendered===item.id)return
    rendered=item.id
    el('outputPicker').hidden=item.stems.length===1
    text('resultHint','Adds new tracks and mutes the original. You can unmute it later.')
    text('outputHint',item.id==='mvsep-mega-53'?
      'Select at least one output. All 53 are computed. Save only what you need, as broad and specific parts like guitar and acoustic guitar can overlap.':
      'Keep the tracks you want. Filtering does not clear checked outputs.')
    el('parameters').replaceChildren()
    for(const [param,value] of Object.entries(item.params)){
      const input=document.createElement('input'),label=document.createElement('label'),out=document.createElement('output')
      input.type='range'
      input.id='param-'+param
      input.name=param
      label.htmlFor=input.id
      label.textContent=param==='delay'?'Prediction delay':'Strength'
      input.min=param==='delay'?'2':'0'
      input.max=param==='delay'?'8':'100'
      input.value=String(value)
      const display=()=>{out.value=param==='delay'?Math.round(Number(input.value)*512000/item.rate)+' ms':input.value+'%'}
      input.oninput=display
      display()
      label.append(out)
      el('parameters').append(label,input)
    }
    search.value=''
    el('choices').replaceChildren()
    for(const name of item.stems){
      const label=document.createElement('label')
      const box=document.createElement('input')
      box.type='checkbox'
      box.value=name
      box.checked=item.stems.length===1||item.defaults.includes(name)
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
  function updateDeviceHint(){
    const item=catalog.models.find(m=>m.id===key.value)
    text('deviceHint',deviceHint(item,device.value,catalog.tools.nvidia))
    el('deviceHint').dataset.slow=String(item?.id==='mvsep-mega-53'&&device.value==='dml')
  }
  device.onchange=updateDeviceHint
  function details(){
    const item=catalog.models.find(m=>m.id===key.value)
    if(deviceModel!==key.value){
      deviceModel=key.value
      const old=device.value
      device.replaceChildren(...(item?.devices||[]).map(d=>new Option(catalog.devices[d],d)))
      if(item?.devices.includes(old))device.value=old
    }
    prepare.disabled=ready||loading||!item||!device.value
    updateDeviceHint()
    text('modelDescription',item?.description||'')
    text('modelInfo',item?
      [item.source,item.engine==='wpe'?'Local DSP':item.engine==='audio-separator'?'PyTorch / ONNX Runtime':'ONNX',item.architecture,
       item.channels===1?'Mono per channel':'Stereo',item.rate/1000+' kHz',
       item.size?Math.round(item.size/1048576)+' MiB':'',item.license].filter(Boolean).join(' · '):
      'No matching models.')
    text('prepare',item?.engine==='wpe'?'Prepare':'Load model')
    text('modelPath',item?.location||'')
    el('setupPrompt').hidden=!item||!!device.value
    el('stemDetails').hidden=!item||source>=0
    el('splitBox').hidden=!item||source<0
    if(item&&source>=0)choices(item)
    count()
    text('stemNames',item?.stems.join(' · ')||'')
  }
  function show(state:ModelState){
    ready=state.status==='Loaded'
    downloading=state.status==='Downloading'
    loading=state.status==='Loading'||downloading
    const active=loading||ready||separating
    if(state.key&&!downloading&&state.status!=='Installed')key.value=state.key
    el('cancelDownload').hidden=downloadMeter.hidden=!downloading
    if(state.total){downloadMeter.max=state.total;downloadMeter.value=state.done||0}
    else downloadMeter.removeAttribute('value')
    const name=catalog.available.find(m=>m.id===state.key)?.name
    text('downloadHint',state.error||(downloading?
      'Downloading '+name+(state.file?' · File '+state.file+' of '+state.count+' · '+Math.round((state.done||0)/1048576)+' MiB':'…'):
      active?'Unload the current model to download another.':
      !catalog.devices['torch-cpu']?'Install the optional audio-separator environment. See Setup.':
      state.status==='Installed'?name+' installed. Select it in Installed.':'Models download once. Audio stays on this computer.'))
    el('availableModels').querySelectorAll('button').forEach(b=>b.disabled=active||!!b.dataset.locked)
    details()
    if(state.device&&device.value!==state.device){device.value=state.device;updateDeviceHint()}
    category.disabled=filter.disabled=key.disabled=device.disabled=active
    prepare.disabled=active||!key.value||!device.value
    installCuda.disabled=installRuntime.disabled=active
    text('installRuntime',active?'Unload the current model first':'Install separator')
    release.disabled=!active
    refresh.disabled=active
    add.disabled=active
    el('folders').querySelectorAll('button').forEach(b=>b.disabled=active)
    text('modelFolderHint',active?'Unload the model to edit folders.':'Only the selected folders are scanned, excluding subfolders.')
    if(state.error)el('setupPrompt').hidden=false
    text('release',loading?'Cancel':'Unload')
    text('loadStatus',state.error||state.status)
    el('switchHint').hidden=!ready
    el('loadedDot').hidden=!active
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
      if(!updating&&catalog&&!separating){
        if(downloading&&state.status==='Installed')await change('refresh')
        else show(state)
      }
      if(dialog.open&&Date.now()-lastMemory>1800){
        lastMemory=Date.now()
        await memory()
      }
    }catch(e){text('loadStatus',String(e))}
    finally{schedule()}
  }
  function view(id:string){
    el('modelGuide').hidden=id!=='libraryView'&&id!=='availableView'
    for(const tab of document.querySelectorAll<HTMLButtonElement>('#modelTabs button')){
      const active=tab.dataset.view===id
      tab.setAttribute('aria-pressed',String(active))
      el(tab.dataset.view!).hidden=!active
    }
    if(document.activeElement===document.body||document.activeElement?.closest('[hidden]')){
      dialog.querySelector<HTMLButtonElement>('#modelTabs [aria-pressed="true"]')?.focus()
    }
    dialog.scrollTop=0
  }
  async function link(id:string){
    try{await api.model_link(id)}
    catch(e){
      text('modelWarning','Could not open the setup resource. '+feedback(e))
      el('modelWarning').scrollIntoView({block:'nearest'})
    }
  }
  function row(target:string,title:string,subtitle:string){
    const line=document.createElement('div')
    line.className='setupRow'
    const label=document.createElement('div')
    const caption=document.createElement('small')
    caption.textContent=subtitle
    line.dataset.subject=target==='folders'?subtitle:title
    label.textContent=title
    label.append(caption)
    line.append(label)
    el(target).append(line)
    return line
  }
  function actionButton(parent:HTMLElement,label:string,fn:()=>void){
    const b=document.createElement('button')
    b.textContent=label
    b.setAttribute('aria-label',label+' '+parent.dataset.subject)
    b.onclick=fn
    parent.append(b)
  }
  let scanId=0
  async function analysisChecks(downloads:boolean){
    const scan=++scanId
    const list=el('analysisChecks')
    list.textContent='Checking local files...'
    text('analysisPrereq',downloads?'These tools share the separator environment. Install only what you use.':
      'Set up the separator first. No separation model download is required for analysis.')
    try{
      const [beat,notes]=await Promise.all([api.analysis_available(),api.transcription_status()])
      if(scan!==scanId)return
      list.replaceChildren()
      const check=(name:string,problem:string)=>{
        const line=row('analysisChecks',name,problem||'Installed')
        if(!problem)line.classList.add('ready')
      }
      check('Beat This! + ChordMini',beat?'':'Not installed')
      for(const [id,issue] of Object.entries(notes.problems)){
        const engine=notes.specialists[id]
        const title=engine?engine.label+' ('+engine.instrument+')':'MuScriptor '+id[0].toUpperCase()+id.slice(1)
        check(title,issue.startsWith('Run Setup-')?'Not installed':issue)
      }
    }catch(e){
      if(scan===scanId)list.textContent='Could not check analysis files. '+feedback(e)+' Try Refresh.'
    }
  }
  function setup(){
    el('folders').replaceChildren()
    row('folders','Local models',catalog.folder)
    if(catalog.appFolder)row('folders','StemLab application models',catalog.appFolder)
    catalog.extra.forEach((path,i)=>{
      actionButton(row('folders','Additional folder',path),'Remove',()=>change('refresh',i))
    })
    const cpu=!!catalog.devices.cpu
    const gpu=!!(catalog.devices.dml||catalog.devices.cuda)
    const downloads=!!catalog.devices['torch-cpu']
    const tools=catalog.tools
    const usable=catalog.models.filter(m=>m.devices.length&&m.engine!=='wpe')
    const canSplit=usable.some(m=>m.stems.length>1)
    el('modelWelcome').hidden=canSplit
    text('firstModelHint',canSplit?'Ready. Add a song, select its track and choose Process.':
      'Choose a model to split a song into instruments. Mixing works without one.')
    text('welcomeHint',downloads?'Choose a separation model in Browse or add a folder of compatible models.':
      'Add a folder of compatible ONNX models or set up downloads. Built-in reverb reduction works offline.')
    text('setupSummary',usable.length===1?'1 model ready to load':usable.length?usable.length+' models ready to load':'Add your first model')
    text('setupNext',canSplit?'Choose a model in Installed, then load it on an available device.':
      downloads?'Try HTDemucs in Browse for vocals, drums, bass and other instruments.':
      'Already have ONNX files? Add their folder. To download models from Browse, set up the separator below.')
    el('setupBrowse').hidden=!downloads
    el('setupInstalled').hidden=!usable.length
    el('checks').replaceChildren()
    el('providerChecks').replaceChildren()
    for(const check of catalog.checks)row('providerChecks',check.name,check.result)
    const status=(name:string,info:string,ok:boolean)=>row('checks',name,info).classList.add(ok?'ready':'missing')
    analysisChecks(downloads)
    status('Local ONNX support',[cpu?'CPU':'',catalog.devices.cuda?'CUDA':'',catalog.devices.dml?'DirectML':''].filter(Boolean).join(' + ')||'Not installed',cpu||gpu)
    status('Separator',catalog.devices['torch-gpu']?'CPU + CUDA':downloads?'CPU':tools.environment?'Check failed':'Not installed',downloads)
    const addon=!!catalog.devices['torch-gpu']&&!catalog.devices.cuda
    el('separatorGuide').hidden=downloads&&!addon
    text('separatorTitle',addon?'Accelerate local ONNX models':tools.environment?'Repair separator setup':'Set up model downloads')
    const plan=separatorPlan(tools,catalog.available.length)
    el('getUv').hidden=addon?tools.uv:plan.step!=='uv'
    el('cudaOptions').hidden=!addon||!tools.uv
    el('runtimeOptions').hidden=addon||plan.step!=='install'
    runtimeDevice.value=tools.nvidia?'cuda':'cpu'
    text('toolHint',addon?(tools.uv?'CUDA becomes the default after a successful test.':'Install uv and restart StemLab to enable setup.'):plan.hint)
    text('runtimeHelp',gpu&&!cpu?'GPU processing is available. CPU support is optional.':cpu&&gpu?'CPU and GPU are available. You only need one GPU provider.':
      !cpu?'CPU support is missing. Follow the installation steps below.':
      'CPU is available. For GPU acceleration, install DirectML or configure CUDA.')
    ;(el('instructions') as HTMLDetailsElement).open=!cpu&&!gpu
    el('availability').hidden=!catalog.missing.length
    text('availability','Optional models you can add here include '+catalog.missing.join(', ')+'.')
    const guide=el('installGuide') as HTMLDetailsElement
    guide.open=false
  }
  async function change(action:'refresh'|'load'|'unload'|'install',folder?:number|null,model?:string,probe=false){
    if(updating)return
    updating=true
    installCuda.disabled=installRuntime.disabled=true
    el('scanStatus').hidden=action!=='refresh'
    dialog.classList.toggle('scanning',action==='refresh')
    start.disabled=true
    add.disabled=true
    el('folders').querySelectorAll('button').forEach(b=>b.disabled=true)
    category.disabled=filter.disabled=refresh.disabled=prepare.disabled=release.disabled=key.disabled=device.disabled=true
    text('loadStatus',action==='install'?'Starting download…':action==='refresh'?'Scanning…':action==='load'?'Loading…':'Unloading…')
    try{
      if(action==='refresh'){
        const oldKey=key.value, oldDevice=device.value
        if(folder!==undefined)await api.model_folder(folder)
        const hadCuda=!!catalog?.devices.cuda
        catalog=await api.model_catalog(probe)
        filter.value=''
        category.replaceChildren(new Option('All categories',''),...Array.from(new Set(catalog.models.map(m=>m.category))).sort().map(c=>new Option(c,c)))
        deviceModel=''
        listModels(downloading?(await api.model_status()).key||oldKey:oldKey)
        details()
        if(!hadCuda&&catalog.devices.cuda&&Array.from(device.options).some(o=>o.value==='cuda'))device.value='cuda'
        else if(Array.from(device.options).some(o=>o.value===oldDevice))device.value=oldDevice
        updateDeviceHint()
        text('modelWarning',catalog.warnings.join(' · '))
        setup()
        available()
      }else if(action==='install'){
        downloading=true
        await api.model_install(model!)
      }else if(action==='load'){
        await api.model_load(key.value,device.value)
      }else{
        await api.model_unload()
      }
      show(await api.model_status())
      lastMemory=0
    }catch(e){
      refresh.disabled=add.disabled=false
      const reason=feedback(e)
      text('modelWarning',({refresh:'Could not check models. Try Refresh.',load:'Could not load the model.',unload:'Could not stop the model.',install:'Could not download the model.'})[action]+' '+reason)
      el('modelWarning').scrollIntoView({block:'nearest'})
      if(action==='install')text('downloadHint',reason)
      text('loadStatus','Unavailable')
    }finally{
      updating=false
      el('scanStatus').hidden=true
      dialog.classList.remove('scanning')
      schedule()
    }
  }
  document.querySelectorAll<HTMLButtonElement>('#modelTabs button').forEach(b=>b.onclick=()=>view(b.dataset.view!))
  dialog.querySelectorAll<HTMLButtonElement>('[data-link]').forEach(b=>b.onclick=()=>link(b.dataset.link!))
  el('setupPrompt').onclick=()=>view('setupView')
  add.onclick=()=>change('refresh',null)
  key.onchange=details
  selectSource=i=>{
    if(separating)return error('Finish or cancel processing first.')
    if(installing){view('setupView');dialog.showModal();return}
    if(busy||updating)return
    source=i
    text('processHeading',i<0?'Audio models':'Process track')
    rendered=''
    el('sourceCard').hidden=i<0
    if(i>=0){
      const track=session.tracks[i]
      text('sourceType','Track '+(i+1)+' · '+(track.parent?'Stem':track.kind==='merge'?'Merged track':track.kind==='duplicate'?'Copy':'Source'))
      text('sourceName',track.name)
      text('sourceParent',track.parent?'Processed from '+track.parent:'')
    }
    el('splitBox').hidden=true
    view('libraryView')
    dialog.showModal()
    change('refresh')
  }
  el('models').onclick=()=>selectSource(-1)
  el('manageSetup').onclick=el('firstModels').onclick=()=>{
    if(busy||separating||updating&&!installing){
      if((el('preferences') as HTMLDialogElement).open)text('prefError','Wait for the current operation to finish, then open model setup.')
      return
    }
    selectSource(-1)
    if(dialog.open){
      view('setupView')
      dialog.querySelector<HTMLButtonElement>('[data-view="setupView"]')!.focus()
    }
  }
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
    text('jobName','Processing '+track.name)
    const started=performance.now()
    text('jobElapsed','0:00')
    text('jobInfo','Preparing audio...')
    meter.removeAttribute('value')
    try{
      const params=Object.fromEntries(Array.from(document.querySelectorAll<HTMLInputElement>('#parameters input'),input=>[input.name,Number(input.value)]))
      await api.split_start(track.id,names,params)
      text('jobInfo','Processing audio...')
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
          load({...session,tracks,projects:result.projects,
            settings:result.settings},structuredClone(result.settings))
          main.scrollTop=scroll
          el("rows").children[index+1].scrollIntoView({block:"nearest"})
          state(await api.status())
          text('message','Source muted · Added '+names.length+(names.length===1?' track':' tracks'))
          return
        }
        if(s.status!=='Separating')throw Error(s.error||'Worker stopped.')
        text('jobElapsed',clock((performance.now()-started)/1000))
        if(s.total){
          const done=s.done||0
          if(done){
            meter.max=s.total
            meter.value=done
          }
          text('jobInfo',separationLabel(done,s.total))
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
  refresh.onclick=()=>change('refresh',undefined,undefined,true)
}
