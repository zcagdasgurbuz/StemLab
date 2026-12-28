// Use the full mixer order, including tracks hidden by collapsed groups.
function exportIndices(scope:string,wholeMix:boolean){
  const solo=mix.some(s=>s.solo)
  const included:boolean[]=[]
  const indices:number[]=[]
  session.tracks.forEach((track,i)=>{
    const s=mix[i]
    const audible=track.frames>0&&!s.mute&&s.gain>-60&&(!solo||s.solo)
    const chosen=selection.has(track.id)
    included[i]=chosen||(parents[i]>=0&&included[parents[i]])
    if(wholeMix){
      if(audible)indices.push(i)
      return
    }
    if(!included[i])return
    const leaf=parents[i+1]!==i
    if(scope==='all'||(scope==='selected'&&chosen)||
       (scope==='leaves'&&leaf)||(scope==='audible'&&audible))indices.push(i)
  })
  return indices
}

function bindActions(){
  const dialog=el('actions') as HTMLDialogElement
  const field=(id:string)=>el(id) as HTMLInputElement
  const mode=el('mode') as HTMLSelectElement
  const scope=el('scope') as HTMLSelectElement
  const format=el('format') as HTMLSelectElement
  const quality=el('quality') as HTMLSelectElement
  const peak=el('peakMode') as HTMLSelectElement,target=field('peakTarget')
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
    if(format.value==='WAV')quality.value='FLOAT'
  }
  function peakControls(){
    const exporting=action==='export',normalizing=exporting&&peak.value==='normalize'
    el('peakFields').hidden=el('peakHint').hidden=!exporting
    el('peakTargetField').hidden=target.disabled=!normalizing
    const hint=normalizing?'Adjusts each file to the target sample peak.':
      peak.value==='prevent'?'Only reduces files that exceed full scale.':
      'Keeps peaks above 0 dBFS. No automatic gain adjustment.'
    text('peakHint',hint+(format.value==='MP3'?' Decoded MP3 peaks may vary.':''))
  }
  function defaultPeak(){
    if(peak.value!=='normalize')peak.value=quality.value==='FLOAT'?'preserve':'prevent'
    text('actionError','')
    peakControls()
  }
  formats()
  format.onchange=()=>{formats();defaultPeak()}
  quality.onchange=defaultPeak
  peak.onchange=()=>{
    if(peak.value==='preserve'&&quality.value!=='FLOAT'){format.value='WAV';formats()}
    text('actionError','')
    peakControls()
  }
  function fields(){
    const exporting=action==='export', mixdown=exporting&&mode.value==='mix'
    const titled=action==='edit'||action==='merge'||(exporting&&mode.value!=='individual')
    peakControls()
    el('titleField').hidden=!titled
    name.required=titled
    el('modeField').hidden=el('fileFields').hidden=!exporting
    el('colorField').hidden=action!=='edit'
    el('levelField').hidden=action!=='merge'&&(!exporting||mixdown)
    el('scopeField').hidden=!exporting||mixdown
    el('actionList').hidden=exporting
    el('chooseSections').hidden=action!=='merge'
    el('exportPreview').hidden=!exporting
    el('exportSubfolderField').hidden=!exporting
    if(exporting)text('exportSubfolderName',session.projects.find(p=>p.id===session.project)?.name||'')
    text('actionList',labels)
    apply.disabled=false
    if(exporting){
      const indices=exportIndices(scope.value,mixdown)
      ids=indices.map(i=>session.tracks[i].id)
      const n=ids.length
      apply.disabled=!n
      const files=mode.value==='individual'?n:1
      text('exportCount',n?n+(n===1?' track':' tracks')+' · '+files+(files===1?' file':' files'):'No matching tracks')
      const list=el('exportList')
      list.replaceChildren()
      for(const i of indices){
        const row=document.createElement('li')
        row.textContent=(i+1)+' · '+session.tracks[i].name+(mix[i].mute?' (muted)':'')
        row.style.paddingLeft=Math.min(5,depths[i])*10+'px'
        list.append(row)
      }
    }
    const description:Record<string,string>={
      selected:'Only your selection, including muted tracks.',
      all:'Includes muted sources and all children. Combining them can double the audio.',
      leaves:'Only tracks without children in the selected branches, including muted tracks.',
      audible:'Only tracks in the selected branches that pass mute, solo and gain settings.'
    }
    const hint:Record<string,string>={
      edit:'This changes the project label and waveform color.',
      duplicate:'The copy starts muted and shares the original audio.',
      remove:'Only the listed tracks will be removed. Unselected children stay in the project.',
      merge:'Includes all selected tracks, even muted ones. The merged track starts muted. Originals stay unchanged.',
      export:(mixdown?'Uses master gain and the current track gain, pan, mute and solo settings.':description[scope.value])+
        ' Stereo, 44.1 kHz. Existing files are kept.'
    }
    text('actionHint',hint[action])
    text('applyAction',exporting&&field('exportSubfolder').checked?'Choose parent folder…':exporting?'Choose folder…':action==='edit'?'Save':actions[action].split(' ')[0])
  }
  field('exportSubfolder').onchange=fields
  mode.onchange=scope.onchange=()=>{text('actionError','');fields()}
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
    scope.value='selected'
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
        const paths=await api.export_audio(session.project,ids,mode.value,format.value,quality.value,levels,name.value.trim(),peak.value,target.disabled?-1:target.valueAsNumber,field('exportSubfolder').checked)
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

function bindPitchShift(){
  const dialog=el('pitchDialog') as HTMLDialogElement
  const inPlace=el('pitchInPlace') as HTMLInputElement
  const steps=el('pitchSteps') as HTMLInputElement
  const down=el('pitchDown') as HTMLButtonElement,up=el('pitchUp') as HTMLButtonElement
  const apply=el('pitchApply') as HTMLButtonElement,cancel=el('pitchCancel') as HTMLButtonElement
  let ids:string[]=[],running=false,stopping=false
  function update(){
    const n=steps.valueAsNumber
    text('pitchValue',(n>0?'+':'')+n)
    steps.disabled=inPlace.disabled=running
    text('pitchApply',inPlace.checked?'Apply in place':ids.length===1?'Create child':'Create '+ids.length+' children')
    text('pitchHint',inPlace.checked?
      'Replace the selected audio in the mixer. Names, groups and mix settings stay the same. Reanalyze for updated notes.':
      'Each selected track gets a child at the same tempo and length. The child inherits the mix settings and the original is muted.')
    down.disabled=running||n<=-12
    up.disabled=running||n>=12
    apply.disabled=running||!n
    el('pitchProgress').hidden=!running
  }
  inPlace.onchange=update
  steps.oninput=update
  down.onclick=()=>{steps.stepDown();update()}
  up.onclick=()=>{steps.stepUp();update()}
  el('menuPitch').onclick=()=>{
    const tracks=session.tracks.filter(t=>selection.has(t.id))
    ids=tracks.map(t=>t.id)
    text('pitchNames',tracks.map(t=>t.name).join(' / '))
    inPlace.checked=false
    text('pitchStatus','')
    steps.value='1'
    update()
    dialog.showModal()
    steps.focus()
  }
  cancel.onclick=async()=>{
    if(!running){dialog.close();return}
    stopping=cancel.disabled=true
    text('pitchStatus','Cancelling...')
    try{await api.pitch_cancel()}catch(e){stopping=cancel.disabled=false;text('pitchStatus',String(e))}
  }
  dialog.oncancel=e=>{if(running){e.preventDefault();cancel.click()}}
  apply.onclick=async()=>{
    if(busy||running||!steps.valueAsNumber)return
    busy=running=cancel.disabled=true
    update()
    text('pitchStatus','Preparing audio...')
    let timer=0
    try{
      await queue
      await flush()
      const job=api.pitch_shift(session.project,ids,steps.valueAsNumber,inPlace.checked)
      timer=window.setInterval(async()=>{
        const status=await api.pitch_status().catch(()=>'')
        if(timer&&status&&!stopping){
          text('pitchStatus',status)
          cancel.disabled=status.startsWith('Saving')
        }
      },250)
      const result=await job
      if(result){
        selectedId=result.outputs[0]
        load(result.session,structuredClone(result.session.settings))
        for(const id of result.outputs.slice(1)){
          const index=session.tracks.findIndex(t=>t.id===id)
          revealTrack(index)
          selection.add(id)
          el('rows').children[index].classList.add('selected')
        }
        foldRows()
        updateSelection()
        el('rows').children[selectedIndex()].scrollIntoView({block:'nearest'})
        text('message','Pitch shift complete')
      }else text('message','Pitch shift cancelled')
      dialog.close()
    }catch(e){text('pitchStatus',String(e))}
    finally{
      clearInterval(timer)
      timer=0
      busy=running=stopping=cancel.disabled=false
      update()
      if(closing)requestClose()
    }
  }
}
