// Source labels are model outputs. Programs are zero-based General MIDI numbers.
const scorePrograms:Record<string,number>={
  acoustic_guitar:25,clean_electric_guitar:27,distorted_electric_guitar:30,electric_bass:33,acoustic_bass:32,
  voice:53,drums:0,acoustic_piano:0,electric_piano:4,violin:40,viola:41,cello:42,contrabass:43,
  string_ensemble:48,synth_strings:50,orchestral_harp:46,chromatic_percussion:12,organ:19,timpani:47,
  orchestra_hit:55,trumpet:56,trombone:57,tuba:58,french_horn:60,brass_section:61,soprano_and_alto_sax:65,
  tenor_sax:66,baritone_sax:67,oboe:68,english_horn:69,bassoon:70,clarinet:71,flutes:73,synth_lead:80,synth_pad:88
}
const bassTunings:Record<string,number[]>={Standard:[43,38,33,28],'Drop D':[43,38,33,26],'5-string B':[43,38,33,28,23]}
function scoreKind(id:string){
  return id.endsWith('_guitar')?'guitar':id.endsWith('_bass')?'bass':id==='drums'?'drums':'staff'
}
function guessInstrument(name:string,tag?:string){
  if(tag&&Object.hasOwn(scorePrograms,tag))return tag
  const hints: [RegExp,string][]=[[/vocal|voice/i,'voice'],[/drum|percussion/i,'drums'],[/bass/i,'electric_bass'],
    [/piano|keys/i,'acoustic_piano'],[/strings/i,'string_ensemble'],[/electric|lead/i,'clean_electric_guitar']]
  return hints.find(([pattern])=>pattern.test(name))?.[1]||'acoustic_guitar'
}
type ScoreInput={name:string,instrument:string,notes:TimedLabel[],tuning:number[],capo:number}
type MultiScore={tempo:number,num:number,den:number,parts:{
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
  const tuning=drums?[0,0,0,0,0,0,0]:[28,28,28,21,21,12,0]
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

function buildScore(inputs:ScoreInput[],timing:ReturnType<typeof scoreTiming>){
  const {bpm,num,den,bars,beats}=timing
  const {tick}=scoreGrid(inputs.flatMap(p=>p.notes),bars,bpm,num,den,beats)
  let omitted=0
  const score:MultiScore={tempo:Math.round(bpm),num,den,parts:[]}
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

function scoreSources(tracks:Session['tracks'],map:AnalysisMap){
  const analyzed=tracks.filter(t=>map[t.id]?.result.notes?.length)
  const parents=new Set<string>(),parent=new Map(tracks.map(t=>[t.id,t.group]))
  for(const track of analyzed){
    let id=track.group
    while(id&&!parents.has(id)){parents.add(id);id=parent.get(id)??null}
  }
  return analyzed.flatMap(track=>{
    const entry=map[track.id],groups=new Map<string,TimedLabel[]>()
    for(const note of entry.result.notes!){
      const tag=note[3]||entry.instrument||''
      if(!groups.has(tag))groups.set(tag,[])
      groups.get(tag)!.push(note)
    }
    return Array.from(groups,([tag,notes])=>{
      const instrument=guessInstrument(track.name,tag)
      const name=groups.size>1?instrumentName(instrument)+' - '+track.name:track.name
      return {name,notes,instrument,id:track.id,leaf:!parents.has(track.id)}
    })
  })
}

function bindScoreExport(){
  const dialog=el('scoreDialog') as HTMLDialogElement,clock=el('scoreClock') as HTMLSelectElement
  const all=el('scoreAll') as HTMLInputElement,save=el('scoreSave') as HTMLButtonElement
  const container=el('scoreRows')
  let rows:{checkbox:HTMLInputElement,read:()=>ScoreInput}[]=[]
  let map:AnalysisMap
  function refresh(){
    const count=rows.filter(r=>r.checkbox.checked).length
    all.checked=count===rows.length
    all.indeterminate=count>0&&!all.checked
    save.disabled=!count
    text('scoreStatus',count+' of '+rows.length+' parts selected')
    const t=scoreTiming(map[clock.value])
    text('scoreGridInfo',Math.round(t.bpm)+' BPM'+(t.fallback?' (default)':'')+' | '+t.num+'/'+t.den+' | Fixed tempo, 1/16 grid')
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
    const sources=scoreSources(session.tracks,map)
    if(!sources.length)return
    const timing=session.tracks.filter(t=>map[t.id])
    clock.replaceChildren(...timing.map(t=>new Option((map[t.id].reference?'Project - ':'')+t.name,t.id)))
    clock.value=timing.find(t=>map[t.id].reference)?.id||timing.find(t=>map[t.id].overrides.bpm||map[t.id].result.bpm)?.id||timing[0].id
    container.replaceChildren()
    rows=sources.map(part=>{
      const row=document.createElement('div'),label=document.createElement('label')
      row.className='scoreRow'
      const checkbox=document.createElement('input')
      checkbox.type='checkbox'
      checkbox.checked=selection.size>1?selection.has(part.id):part.leaf
      label.append(checkbox,part.name)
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
      instrument.onchange=configure
      configure()
      if(!el('sheetPanel').hidden&&!el('tabTools').hidden&&part.id===(el('musicSource') as HTMLSelectElement).value&&presets===tunings){
        tuning.value=(el('tabTuning') as HTMLSelectElement).value
        capo.value=(el('tabCapo') as HTMLSelectElement).value
      }
      row.append(label,instrument,tuning,capo,notation)
      container.append(row)
      return {checkbox,read:()=>({name:part.name,notes:part.notes,instrument:instrument.value,
        tuning:presets[tuning.value]||[],capo:Number(capo.value)})}
    })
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
      const {score,omitted}=buildScore(inputs,scoreTiming(map[clock.value]))
      const path=await api.export_tab(score)
      text('scoreStatus',path?'Saved '+score.parts.length+' parts to '+path+(omitted?' | '+omitted+' notes merged or unplayable':''):'Export cancelled')
    }catch(e){text('scoreStatus',e instanceof Error?e.message:String(e))}
    finally{dialog.inert=false}
  }
}
