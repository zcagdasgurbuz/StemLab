function bindActions(){
  const dialog=el('actions') as HTMLDialogElement
  const field=(id:string)=>el(id) as HTMLInputElement
  const mode=el('mode') as HTMLSelectElement
  const format=el('format') as HTMLSelectElement
  const quality=el('quality') as HTMLSelectElement
  const name=field('trackName'), color=field('color'), auto=field('autoColor')
  const apply=el('applyAction') as HTMLButtonElement
  const actions:Record<string,string>={edit:'Rename & color',duplicate:'Duplicate track',
    remove:'Remove from project',merge:'Merge tracks',export:'Export audio'}
  let action='', ids:string[]=[], labels=''
  function formats(){
    const mp3=format.value==='MP3'
    text('qualityLabel',mp3?'Bitrate':'Bit depth')
    const options=mp3?['320','256','192','128'].map(n=>new Option(n+' kbps',n)):
      [new Option('24-bit PCM','PCM_24'),new Option('16-bit PCM','PCM_16')]
    if(format.value==='WAV')options.push(new Option('32-bit float','FLOAT'))
    quality.replaceChildren(...options)
  }
  formats()
  format.onchange=formats
  function fields(){
    const exporting=action==='export', mixdown=exporting&&mode.value==='mix'
    const titled=action==='edit'||action==='merge'||(exporting&&mode.value!=='individual')
    el('titleField').hidden=!titled
    name.required=titled
    el('modeField').hidden=el('fileFields').hidden=!exporting
    el('colorField').hidden=action!=='edit'
    el('levelField').hidden=action!=='merge'&&(!exporting||mixdown)
    text('actionList',mixdown?el('title').textContent||'Mix':labels)
    const hint:Record<string,string>={
      edit:'This changes the project label and waveform color.',
      duplicate:'The copy starts muted and shares the original audio.',
      remove:'Only the listed tracks will be removed. Children stay in the project. There is no undo.',
      merge:'Includes all selected tracks, even muted ones. The merged track starts muted. Originals stay unchanged.',
      export:(mixdown?'Uses the current gain, pan, mute and solo settings.':'Includes selected tracks regardless of mute or solo.')+
        ' Stereo, 44.1 kHz. Existing files are kept.'
    }
    text('actionHint',hint[action])
    text('applyAction',exporting?'Choose folder…':action==='edit'?'Save':actions[action].split(' ')[0])
  }
  mode.onchange=fields
  color.oninput=()=>{auto.checked=false}
  function open(actionName:string){
    if(busy||separating||!selection.size)return
    action=actionName
    const tracks=session.tracks.filter(t=>selection.has(t.id))
    ids=tracks.map(t=>t.id)
    labels=tracks.map(t=>(session.tracks.indexOf(t)+1)+' · '+t.name).join(' / ')
    text('actionTitle',actions[action])
    text('actionError','')
    name.value=action==='edit'?tracks[0].name:action==='merge'?'Merged tracks':el('title').textContent||'Mix'
    mode.value='individual'
    color.value=trackColor(selectedIndex())
    auto.checked=!tracks[0].color
    fields()
    dialog.showModal()
    if(action==='edit'||action==='merge'){name.focus();name.select()}
    if(action==='remove')el('actionCancel').focus()
  }
  for(const id of ['merge','export','duplicate','remove'])el(id).onclick=()=>open(id)
  el('menuMerge').onclick=()=>open('merge')
  el('menuExport').onclick=()=>open('export')
  el('editTrack').onclick=()=>open('edit')
  el('actionCancel').onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(busy)e.preventDefault()}
  el('actionForm').onsubmit=async e=>{
    e.preventDefault()
    if(busy||!session.project)return
    busy=true
    dialog.inert=true
    text('actionError','')
    apply.textContent='Working…'
    try{
      await queue
      await flush()
      const levels=field('levels').checked
      if(action==='export'){
        const paths=await api.export_audio(session.project,ids,mode.value,format.value,quality.value,levels,name.value.trim())
        if(!paths)return
        const path=paths[0]
        text('message',paths.length===1?'Exported '+path:'Exported '+paths.length+' files to '+path.slice(0,path.lastIndexOf('\\')))
      }else{
        const result=await api.track_edit(session.project,ids,action,name.value,auto.checked?null:color.value,levels)
        selectedId=result.selected||''
        const main=document.querySelector('main')!, scroll=main.scrollTop
        load(result.session,structuredClone(result.session.settings))
        main.scrollTop=scroll
        el('rows').children[selectedIndex()]?.scrollIntoView({block:'nearest'})
        state(await api.status())
        savedStatus()
      }
      dialog.close()
    }catch(e){text('actionError',String(e))}
    finally{
      fields()
      dialog.inert=false
      busy=false
      if(closing)requestClose()
    }
  }
}
