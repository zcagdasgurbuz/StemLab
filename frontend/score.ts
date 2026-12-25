// Source labels are model outputs. Programs are zero-based General MIDI numbers.
const scorePrograms:Record<string,number>={
  acoustic_guitar:25,clean_electric_guitar:27,distorted_electric_guitar:30,electric_bass:33,acoustic_bass:32,
  voice:53,harmonica:22,drums:0,acoustic_piano:0,electric_piano:4,violin:40,viola:41,cello:42,contrabass:43,
  string_ensemble:48,synth_strings:50,orchestral_harp:46,chromatic_percussion:12,organ:19,timpani:47,
  orchestra_hit:55,trumpet:56,trombone:57,tuba:58,french_horn:60,brass_section:61,soprano_and_alto_sax:65,
  tenor_sax:66,baritone_sax:67,oboe:68,english_horn:69,bassoon:70,clarinet:71,flutes:73,synth_lead:80,synth_pad:88
}
const bassTunings:Record<string,number[]>={Standard:[43,38,33,28],'Drop D':[43,38,33,26],'5-string B':[43,38,33,28,23]}
function scoreKind(id:string){
  return id.endsWith('_guitar')?'guitar':id.endsWith('_bass')?'bass':id==='drums'?'drums':'staff'
}
function guessInstrument(name:string,tag?:string){
  if(/harmonica/i.test(name)&&(!tag||tag==='auto'))return 'harmonica'
  if(tag&&Object.hasOwn(scorePrograms,tag))return tag
  const hints: [RegExp,string][]=[[/vocal|voice/i,'voice'],[/drum|percussion/i,'drums'],[/bass/i,'electric_bass'],
    [/piano|keys/i,'acoustic_piano'],[/strings/i,'string_ensemble'],[/electric|lead/i,'clean_electric_guitar']]
  return hints.find(([pattern])=>pattern.test(name))?.[1]||'acoustic_guitar'
}
type ScoreInput={name:string,instrument:string,notes:TimedLabel[],tuning:number[],capo:number}
type MultiScore={barTimes?:number[],tempo:number,num:number,den:number,parts:{
  name:string,kind:string,program:number,capo:number,tuning:number[],notes:PickedNote[]
}[]}

function scoreTiming(entry:AnalysisMap[string]){
  const {result,overrides}=entry
  const [num,den]=(overrides.meter||'4/4').split('/').map(Number)
  const bpm=overrides.bpm??result.bpm
  const detected=result.downbeats?.length&&!overrides.bpm&&overrides.offset===undefined&&!overrides.meter
  return {num,den,bpm:bpm||120,fallback:!bpm,bars:detected?result.downbeats!:[overrides.offset??result.offset??0],
    beats:detected?result.beats||[]:undefined}
}

// GP5 also represents notation-only voices as string slots. Keep a slot
// occupied through a sustain and reuse it on a repeated pitch.
function staffNotes(groups:Map<number,PickedNote[]>,drums:boolean){
  // Some readers infer the clef from the lowest virtual string even with
  // explicit clef metadata. Keep the slots within the performed register.
  let floor=60
  for(const group of groups.values())for(const note of group)floor=Math.min(floor,note.midi)
  const tuning=drums?Array(7).fill(0):floor>=28?Array(7).fill(floor):[28,28,28,21,21,12,0]
  const held=new Map<number,PickedNote>(),notes:PickedNote[]=[]
  for(const [tick,group] of groups){
    for(const n of group.sort((a,b)=>b.midi-a.midi)){
      const repeated=Array.from(held.values()).find(p=>p.midi===n.midi&&p.end>tick)
      if(repeated)repeated.end=tick
      const i=tuning.findIndex((base,k)=>n.midi>=base&&n.midi-base<=99&&(held.get(k)?.end??0)<=tick)
      if(i<0||n.midi>127)continue
      const note={...n,string:i+1,fret:n.midi-tuning[i],end:drums?tick+1:n.end}
      held.set(i,note)
      notes.push(note)
    }
  }
  return {notes,tuning}
}

function buildScore(inputs:ScoreInput[],timing:ReturnType<typeof scoreTiming>,duration=0){
  const {bpm,num,den,bars,beats}=timing
  const {tick,barTimes}=scoreGrid(inputs.flatMap(p=>p.notes),bars,bpm,num,den,beats,duration)
  let omitted=0
  const score:MultiScore={barTimes,tempo:Math.round(bpm),num,den,parts:[]}
  for(const part of inputs){
    const {name,instrument,capo}=part,kind=scoreKind(instrument)
    const groups=scoreGroups(part.notes.slice().sort((a,b)=>a[0]-b[0]),tick)
    const fretted=kind==='guitar'||kind==='bass'
    const {notes,tuning}=fretted?{notes:finger(groups,part.tuning,capo),tuning:part.tuning}:staffNotes(groups,kind==='drums')
    if(!notes.length)throw Error('No playable notes for '+name+'. Change its instrument or tuning, or uncheck this part.')
    omitted+=part.notes.length-notes.length
    score.parts.push({name,kind,program:scorePrograms[instrument],notes,tuning,capo:fretted?capo:0})
  }
  return {score,omitted}
}

function scoreSources(tracks:Session['tracks'],map:AnalysisMap,selected=new Set<string>()){
  const eligible=tracks.filter(t=>map[t.id]?.result.notes?.length&&(selected.size<2||selected.has(t.id)))
  const candidates=new Set(eligible.map(t=>t.id))
  const parents=new Set<string>(),parent=new Map(tracks.map(t=>[t.id,t.group]))
  for(const track of eligible){
    let id=track.group
    while(id&&!parents.has(id)){parents.add(id);id=parent.get(id)??null}
  }
  return tracks.map(track=>{
    const entry=map[track.id],groups=new Map<string,TimedLabel[]>()
    for(const note of entry?.result.notes||[]){
      const tag=note[3]||entry.instrument||''
      if(!groups.has(tag))groups.set(tag,[])
      groups.get(tag)!.push(note)
    }
    const parts=Array.from(groups,([tag,notes])=>{
      const instrument=groups.size===1&&track.instrument&&Object.hasOwn(scorePrograms,track.instrument)
        ?track.instrument:guessInstrument(track.name,tag)
      const name=groups.size>1?instrumentName(instrument)+' - '+track.name:track.name
      return {name,notes,instrument,id:track.id}
    })
    return {name:track.name,id:track.id,parts,checked:candidates.has(track.id)&&!parents.has(track.id)}
  })
}

function assignInstrument(track:Session['tracks'][number],value:string){
  const project=session.project!
  command(async()=>{
    await api.set_instrument(project,track.id,value)
    const current=session.project===project&&session.tracks.find(t=>t.id===track.id)
    if(current)current.instrument=value
  })
  return queue.then(()=>{if(session.project===project)draw()})
}

function bindScoreExport(){
  const dialog=el('scoreDialog') as HTMLDialogElement,clock=el('scoreClock') as HTMLSelectElement
  const all=el('scoreAll') as HTMLInputElement,save=el('scoreSave') as HTMLButtonElement
  const container=el('scoreRows')
  let rows:{checkbox:HTMLInputElement,read:()=>ScoreInput}[]=[]
  let syncGroups:(()=>number)[]=[]
  let map:AnalysisMap
  function refresh(){
    const count=rows.filter(r=>r.checkbox.checked).length
    all.checked=count===rows.length
    all.indeterminate=count>0&&!all.checked
    save.disabled=!count
    const tracks=syncGroups.reduce((sum,sync)=>sum+sync(),0)
    text('scoreStatus',tracks+(tracks===1?' track':' tracks')+' selected | '+count+(count===1?' GP5 part':' GP5 parts'))
    const t=scoreTiming(map[clock.value])
    text('scoreGridInfo',Math.round(t.bpm)+' BPM'+(t.fallback?' (default)':'')+' | '+t.num+'/'+t.den+(t.beats?' | Follow timing':' | Fixed tempo')+' | 1/16 grid')
  }
  all.onchange=()=>{for(const row of rows)row.checkbox.checked=all.checked;refresh()}
  clock.onchange=refresh
  container.onchange=refresh
  function dropdown(label:string){
    const select=document.createElement('select')
    select.setAttribute('aria-label',label)
    return select
  }
  el('scoreExport').onclick=()=>{
    map=session.analysis
    const sources=scoreSources(session.tracks,map,selection)
    if(!sources.length)return
    const timing=session.tracks.filter(t=>map[t.id])
    clock.replaceChildren(...timing.map(t=>new Option((map[t.id].reference?'Project - ':'')+t.name,t.id)))
    clock.value=timing.find(t=>map[t.id].reference)?.id||timing.find(t=>map[t.id].overrides.bpm||map[t.id].result.bpm)?.id||timing[0].id
    container.replaceChildren()
    rows=[]
    syncGroups=[]
    function addPart(part:ReturnType<typeof scoreSources>[number]['parts'][number],target:HTMLElement,checked:boolean,nested:boolean){
      const row=document.createElement('div'),label=document.createElement('label')
      row.className='scoreRow'
      const checkbox=document.createElement('input')
      checkbox.type='checkbox'
      checkbox.checked=checked
      label.append(checkbox,nested?instrumentName(part.instrument)+' ('+part.notes.length+')':part.name)
      label.title=part.name+' | '+part.notes.length+' notes'
      const instrument=dropdown('Instrument for '+part.name),tuning=dropdown('Tuning for '+part.name),capo=dropdown('Capo for '+part.name)
      for(const id of Object.keys(scorePrograms))instrument.add(new Option(id==='voice'?'Vocals':instrumentName(id),id))
      instrument.value=part.instrument
      for(let i=0;i<=12;i++)capo.add(new Option(i?String(i):'None',String(i)))
      const notation=document.createElement('small')
      let presets:Record<string,number[]>={}
      function configure(){
        const kind=scoreKind(instrument.value)
        presets=kind==='guitar'?tunings:kind==='bass'?bassTunings:{}
        tuning.replaceChildren(...Object.keys(presets).map(k=>new Option(k,k)))
        tuning.hidden=capo.hidden=!tuning.options.length
        notation.hidden=!tuning.hidden
        notation.textContent=kind==='drums'?'Percussion':'Standard notation'
      }
      instrument.onchange=async()=>{
        configure()
        if(nested)return
        const track=session.tracks.find(t=>t.id===part.id)!
        instrument.disabled=true
        await assignInstrument(track,instrument.value)
        instrument.value=track.instrument||part.instrument
        configure()
        instrument.disabled=false
      }
      configure()
      if(!el('sheetPanel').hidden&&!el('tabTools').hidden&&part.id===(el('musicSource') as HTMLSelectElement).value&&presets===tunings){
        tuning.value=(el('tabTuning') as HTMLSelectElement).value
        capo.value=(el('tabCapo') as HTMLSelectElement).value
      }
      row.append(label,instrument,tuning,capo,notation)
      target.append(row)
      rows.push({checkbox,read:()=>({name:part.name,notes:part.notes,instrument:instrument.value,
        tuning:presets[tuning.value]||[],capo:Number(capo.value)})})
      return checkbox
    }
    for(const [index,source] of sources.entries()){
      if(source.parts.length===1){
        const box=addPart(source.parts[0],container,source.checked,false)
        syncGroups.push(()=>Number(box.checked))
        continue
      }
      const group=document.createElement('div'),row=document.createElement('div')
      const label=document.createElement('label'),box=document.createElement('input')
      box.type='checkbox'
      label.append(box,source.name)
      row.className='scoreRow'
      row.append(label)
      group.append(row)
      container.append(group)
      if(!source.parts.length){
        box.disabled=true
        const hint=document.createElement('small')
        hint.className='scoreMissing'
        hint.textContent='No notes to export'
        row.append(hint)
        continue
      }
      const toggle=document.createElement('button'),children=document.createElement('div')
      children.id='scoreParts'+index
      children.className='scoreParts'
      children.hidden=true
      toggle.className='scoreExpand'
      toggle.setAttribute('aria-controls',children.id)
      toggle.setAttribute('aria-expanded','false')
      toggle.onclick=()=>{
        children.hidden=!children.hidden
        toggle.setAttribute('aria-expanded',String(!children.hidden))
      }
      row.append(toggle)
      group.append(children)
      const boxes=source.parts.map(part=>addPart(part,children,source.checked,true))
      box.onchange=()=>{for(const child of boxes)child.checked=box.checked}
      syncGroups.push(()=>{
        const count=boxes.filter(child=>child.checked).length
        box.checked=count===boxes.length
        box.indeterminate=count>0&&!box.checked
        toggle.textContent=count+' of '+boxes.length+' instruments'
        return Number(count>0)
      })
    }
    refresh()
    dialog.showModal()
    container.scrollTop=0
  }
  el('scoreClose').onclick=()=>dialog.close()
  dialog.oncancel=e=>{if(dialog.inert)e.preventDefault()}
  save.onclick=async()=>{
    if(dialog.inert||save.disabled)return
    dialog.inert=true
    text('scoreStatus','Preparing score...')
    try{
      await new Promise(resolve=>setTimeout(resolve,30))
      const inputs=rows.filter(r=>r.checkbox.checked).map(r=>r.read())
      const {score,omitted}=buildScore(inputs,scoreTiming(map[clock.value]),session.length/session.rate)
      const path=await api.export_tab(score)
      text('scoreStatus',path?'Saved '+score.parts.length+' parts to '+path+(omitted?' | '+omitted+' notes merged or unplayable':''):'Export cancelled')
    }catch(e){text('scoreStatus',e instanceof Error?e.message:String(e))}
    finally{dialog.inert=false}
  }
}
