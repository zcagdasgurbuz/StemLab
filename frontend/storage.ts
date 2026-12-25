type AudioAsset = {digest:string,stamp:string,size:number,names:string[],projects:string[],copies:number,status:string}
type StorageReport = {
  audio:number,models:number,cache:number,saved:number,missing:number,assets:AudioAsset[],staging:Pick<AudioAsset,"digest"|"stamp"|"names"|"size">[],
  projects:{name:string,trash:boolean,size:number,shared:number,tracks:number,removed:number}[]
}

function readableSize(n:number){
  const i=Math.min(4,Math.floor(Math.log2(Math.max(1,n))/10))
  return Number((n/1024**i).toFixed(i?2:0))+' '+['B','KiB','MiB','GiB','TiB'][i]
}

function bindStorage(){
  const panel=el('storagePanel') as HTMLDialogElement
  const confirm=el('cleanupPanel') as HTMLDialogElement
  const filter=el('usageFilter') as HTMLInputElement
  const refresh=el('storageRefresh') as HTMLButtonElement
  const remove=el('cleanupConfirm') as HTMLButtonElement
  let data:StorageReport, files=false, unused:StorageReport["staging"]=[]
  function row(target:string,title:string,detail:string,size:number){
    const line=document.createElement('div'),label=document.createElement('div')
    const sub=document.createElement('small'),value=document.createElement('span')
    line.className='setupRow'
    label.textContent=title
    sub.textContent=detail
    value.textContent=readableSize(size)
    label.append(sub)
    line.append(label,value)
    el(target).append(line)
  }
  function showList(){
    filter.hidden=!files
    el('usageProjects').classList.toggle('on',!files)
    el('usageAssets').classList.toggle('on',files)
    el('usageRows').replaceChildren()
    if(files){
      text('usageNote','One row per stored copy. Shared files count once in the total.')
      for(const a of data.assets){
        const label=a.names.join(', ')||'Unattached audio'
        const detail=[a.status,...(a.projects.length>1?['Shared']:[]),...a.projects,a.digest.slice(0,12)].join(' · ')
        if((label+' '+detail).toLowerCase().includes(filter.value.trim().toLowerCase()))
          row('usageRows',label,detail,a.size)
      }
    }else{
      text('usageNote','Each project includes its shared files and removed tracks. The total counts each file once.')
      for(const p of data.projects)row('usageRows',p.name,
        (p.trash?'Trash · ':'')+p.tracks+(p.tracks===1?' track':' tracks')+(p.removed?' · '+p.removed+' removed':'')+(p.shared?' · '+readableSize(p.shared)+' shared':''),p.size)
    }
    if(!el('usageRows').children.length)text('usageRows',files?'No matching audio files.':'No projects yet.')
  }
  async function scan(message=''){
    refresh.disabled=true
    el('usageBody').hidden=true
    text('storageMessage','Checking storage…')
    try{
      data=await api.storage_report()
      const total=data.audio+data.models+data.cache
      text('totalSize',readableSize(total))
      el('usageBar').replaceChildren()
      el('usageLegend').replaceChildren()
      for(const [name,size,color] of [['Audio',data.audio,'var(--mint)'],['Models',data.models,'#8ebaff'],['Cache',data.cache,'#c8a8fa']] as const){
        const bar=document.createElement('div'),key=document.createElement('span')
        bar.style.width=(100*size/(total||1))+'%'
        bar.style.background=color
        key.style.borderColor=color
        key.textContent=name+'  '+readableSize(size)
        el('usageBar').append(bar)
        el('usageLegend').append(key)
      }
      const breakdown=el('audioBreakdown')
      breakdown.replaceChildren()
      for(const status of ['Active','Trash only','Removed tracks','Unused']){
        const group=data.assets.filter(a=>a.status===status)
        const label=document.createElement('div'),value=document.createElement('div')
        label.textContent=status+' ('+group.length+')'
        value.textContent=readableSize(group.reduce((sum,a)=>sum+a.size,0))
        label.append(value)
        breakdown.append(label)
      }
      text('usageSavings',readableSize(data.saved)+' saved by reusing identical audio across tracks.')
      unused=[...data.assets.filter(a=>a.status==='Unused'),...data.staging]
      const size=unused.reduce((sum,a)=>sum+a.size,0)
      text('unusedSize',unused.length?readableSize(size)+' unused':'No unused files · Trash and removed tracks are retained')
      ;(el('reviewUnused') as HTMLButtonElement).disabled=!unused.length
      text('cleanupSummary','Delete '+unused.length+(unused.length===1?' file':' files')+' totaling '+readableSize(size)+'? This cannot be undone.')
      text('storageMessage',[message,data.missing?data.missing+' missing audio files excluded.':''].filter(Boolean).join(' '))
      showList()
      el('usageBody').hidden=false
    }catch(e){text('storageMessage',String(e))}
    finally{refresh.disabled=false}
  }
  el('storage').onclick=()=>{
    if(separating)return error('Finish processing before checking storage.')
    if(busy||refresh.disabled)return
    files=false
    filter.value=''
    panel.showModal()
    scan()
  }
  el('storageDone').onclick=()=>panel.close()
  refresh.onclick=()=>scan()
  el('usageProjects').onclick=()=>{files=false;showList()}
  el('usageAssets').onclick=()=>{files=true;showList()}
  filter.oninput=showList
  el('reviewUnused').onclick=()=>{
    el('cleanupRows').replaceChildren()
    for(const a of unused)row('cleanupRows',a.names.join(', ')||'Unattached audio',a.digest.slice(0,12),a.size)
    confirm.showModal()
    el('cleanupCancel').focus()
  }
  el('cleanupCancel').onclick=()=>confirm.close()
  remove.onclick=async()=>{
    confirm.close()
    refresh.disabled=true
    el('usageBody').hidden=true
    text('storageMessage','Verifying unused files…')
    let message=''
    try{
      const result=await api.storage_cleanup(Object.fromEntries(unused.map(a=>[a.digest,a.stamp])))
      message='Removed '+readableSize(result.removed)+'.'+(result.failed?' Skipped '+result.failed+' files that could not be verified or deleted.':'')
    }catch(e){message=String(e)}
    await scan(message)
  }
}
