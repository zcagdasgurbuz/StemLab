type StorageReport={models:number,cache:number,projects:(Project & {size:number|null,archived:boolean})[]}

function readableSize(n:number){
  const i=Math.min(4,Math.floor(Math.log2(Math.max(1,n))/10))
  return Number((n/1024**i).toFixed(i?2:0))+' '+['B','KiB','MiB','GiB','TiB'][i]
}

function bindStorage(){
  const panel=el('storagePanel') as HTMLDialogElement
  const refresh=el('storageRefresh') as HTMLButtonElement
  const trash=el('confirmTrash') as HTMLDialogElement
  function action(line:HTMLElement,title:string,run:()=>void){
    const button=document.createElement('button')
    button.textContent=title
    button.onclick=run
    line.append(button)
  }
  async function archive(project:StorageReport['projects'][number]){
    panel.inert=true
    try{
      const ok=await openSession(project.archived?'restore':'trash',project.id)
      await scan(ok?'':el('libraryNote').textContent||'Project unchanged.')
    }finally{panel.inert=false}
  }
  async function scan(message=''){
    refresh.disabled=true
    el('usageBody').hidden=true
    text('storageMessage','Checking storage...')
    try{
      const data=await api.storage_report()
      const projects=data.projects.reduce((sum,p)=>sum+(p.size||0),0)
      const total=projects+data.models+data.cache
      text('totalSize',readableSize(total))
      el('usageBar').replaceChildren()
      el('usageLegend').replaceChildren()
      for(const [name,size,color] of [['Projects',projects,'var(--mint)'],['Models',data.models,'#8ebaff'],['Cache',data.cache,'#c8a8fa']] as const){
        const bar=document.createElement('div'),key=document.createElement('span')
        bar.style.width=(100*size/(total||1))+'%'
        bar.style.background=color
        key.textContent=name+' '+readableSize(size)
        key.style.borderColor=color
        el('usageBar').append(bar)
        el('usageLegend').append(key)
      }
      el('usageRows').replaceChildren()
      for(const p of data.projects){
        const row=document.createElement('div'),label=document.createElement('div')
        const path=document.createElement('small'),size=document.createElement('span')
        row.className='setupRow storageProject'
        label.textContent=p.name
        path.textContent=p.path
        size.textContent=p.size===null?'Missing':readableSize(p.size)
        label.append(path)
        row.append(label,size)
        if(p.size!==null)action(row,'Show folder',()=>api.show_folder(p.id).catch(e=>text('storageMessage',String(e))))
        if(p.archived)action(row,'Restore',()=>archive(p))
        else action(row,'Archive',()=>{
          text('trashName',p.name)
          el('trashProject').onclick=()=>{trash.close();archive(p)}
          trash.showModal()
        })
        el('usageRows').append(row)
      }
      text('storageMessage',message)
      el('usageBody').hidden=false
    }catch(e){text('storageMessage',String(e))}
    finally{refresh.disabled=false}
  }
  el('storage').onclick=()=>{
    if(separating)return error('Finish processing before checking storage.')
    if(busy||refresh.disabled)return
    panel.showModal()
    scan()
  }
  el('storageDone').onclick=()=>panel.close()
  refresh.onclick=()=>scan()
}
