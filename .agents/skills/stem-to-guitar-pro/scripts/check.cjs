/* Independent notation reader. Usage: node check.cjs file.gp [expected-track-count] [--generated] */
const fs = require("node:fs");
const path = require("node:path");
const at = require(require.resolve("@coderline/alphatab", {
  paths: [__dirname, process.cwd(), path.resolve(__dirname, "../../../../Cache/gp-check"), path.resolve("Cache/gp-check")]
}));
const [, , file, count] = process.argv;
const score = at.importer.ScoreLoader.loadScoreFromBytes(new Uint8Array(fs.readFileSync(file)));
const bars = score.masterBars;
console.log("Embedded audio bytes", score.backingTrack?.rawAudioFile?.length ?? 0,
            "sync points", bars.reduce((n,b)=>n+(b.syncPoints?.length ?? 0),0));
const errors = [];
if (!bars.length || !score.tracks.length) errors.push("Empty score");
if (count && score.tracks.length !== Number(count)) errors.push("Unexpected track count");
let elapsed = 0, bpm = score.tempo;
const timeline = bars.map((b, i) => {
  const changes = b.tempoAutomations || [];
  if (changes.some(c => c.ratioPosition > 0))
    console.warn("Check intra-bar tempo manually at bar", i+1);
  bpm = changes.at(-1)?.value ?? bpm;
  if (!(bpm > 0)) throw new Error("Invalid tempo");
  const start = elapsed;
  const ticks = b.calculateDuration();
  elapsed += ticks / 960 * 60 / bpm;
  return { start, ticks, bpm };
});
console.log(bars.length, "bars, approximate written duration in seconds (no repeats)", elapsed.toFixed(3));
for (const t of score.tracks) {
  const attacks = [];
  for (const staff of t.staves) {
    if (staff.bars.length !== bars.length) errors.push(t.name + " bar count");
    staff.bars.forEach((bar,i) => {
      const timing = timeline[i];
      if (!timing) return;
      for (const voice of bar.voices) for (const beat of voice.beats) {
        const used = new Set();
        for (const n of beat.notes) {
          const label = t.name + " bar " + (i+1);
          if (n.string > 0 && !staff.isPercussion && used.has(n.string))
            errors.push(label + " repeated string");
          used.add(n.string);
          if (n.isTieDestination) {
            if (!n.tieOrigin) errors.push(label + " orphan tie");
            continue;
          }
          if (beat.playbackStart >= timing.ticks) errors.push(label + " attack beyond bar");
          attacks.push({bar:i+1, sec:+(timing.start+beat.playbackStart/960*60/timing.bpm).toFixed(3),
                        pitch:n.realValue, string:n.string, fret:n.fret});
        }
      }
    });
  }
  attacks.sort((a,b)=>a.sec-b.sec);
  if (!attacks.length) errors.push(t.name + " has no attacks");
  console.log(t.name, "GM", t.playbackInfo.program, "attacks", attacks.length,
              "first/middle/last", [attacks[0],attacks[Math.floor(attacks.length/2)],attacks.at(-1)]);
}
// Inspect native GPIF before relying on the reader's inferred pitches.
if (/\.gp$/i.test(file)) {
  const local = path.resolve(__dirname, "../../../../Cache/separator-env/Scripts/python.exe");
  const python = fs.existsSync(local) ? local : (process.env.PYTHON || "python");
  const result = require("node:child_process").spawnSync(python, ["-X", "utf8", "-c", String.raw`
import sys, zipfile, xml.etree.ElementTree as ET
with zipfile.ZipFile(sys.argv[1]) as archive:
    root = ET.fromstring(archive.read("Content/score.gpif"))
def index(tag):
    return {e.get("id"): e for e in root.find(tag)}
bars, voices, beats, notes = map(index, ("Bars","Voices","Beats","Notes"))
tracks = index("Tracks")
order = root.findtext("MasterTrack/Tracks").split()
issues = []
offset = 0
for tid in order:
    tr = tracks[tid]
    name = tr.findtext("Name",tid)
    engine = tr.findtext("AudioEngineState","?")
    strip = tr.findtext("RSE/ChannelStrip/Parameters","").split()
    level = strip[12] if len(strip)>12 else "?"
    dsp = [a.findtext("Type","") for a in tr.findall("RSE/ChannelStrip/Automations/Automation")]
    sounds = tr.findall("Sounds/Sound")
    patches = [s.findtext("RSE/SoundbankPatch","") for s in sounds]
    refs = {";".join(s.findtext(k,"") for k in ("Path","Name","Role")) for s in sounds}
    state = tr.findtext("PlaybackState","?")
    print("Playback",name,engine,state,"patches",patches,"strip[12]",level,"automations",sorted(set(dsp)))
    if engine=="RSE":
        if not any(patches) or level=="?" or (float(level)<=0 and state!="Mute"):
            print("REVIEW",name,"RSE patch or mixer level")
        for a in tr.findall("Automations/Automation"):
            if a.findtext("Type")=="Sound" and a.findtext("Value") not in refs:
                print("REVIEW",name,"unresolved sound automation",a.findtext("Value"))
    if dsp:
        print("REVIEW",name,"confirm these mixer automations belong to this instrument")
    missing = invalid = total = 0
    for staff in tr.findall("Staves/Staff"):
        if tr.findtext("InstrumentSet/Type","").lower() not in ("drumkit","percussion","drums"):
            for mb in root.find("MasterBars"):
                bar = bars[mb.findtext("Bars").split()[offset]]
                for vid in bar.findtext("Voices","").split():
                    if vid=="-1": continue
                    for bid in voices[vid].findtext("Beats","").split():
                        for nid in beats[bid].findtext("Notes","").split():
                            n = notes[nid]
                            if n.find("Properties/Property[@name='ConcertPitch']") is None and n.find("Properties/Property[@name='String']") is None and n.find("Properties/Property[@name='Tone']") is None:
                                continue
                            total += 1
                            value = n.findtext("Properties/Property[@name='Midi']/Number")
                            if not value: missing += 1
                            elif not value.isdecimal() or int(value)>127: invalid += 1
        offset += 1
    if total:
        print(name,"pitched note references",total,"missing explicit MIDI",missing,"invalid",invalid)
    if missing or invalid:
        issues.append(name+" explicit MIDI pitch review required for generated notes")
for issue in issues: print("REVIEW",issue)
sys.exit(2 if issues else 0)
`, file], {encoding:"utf8"});
  if (result.stdout) console.log(result.stdout.trimEnd());
  if (result.error || result.stderr) console.warn(result.error || result.stderr);
  if (result.status !== 0 && (result.status !== 2 || process.argv.includes("--generated"))) errors.push("Native playback check incomplete or explicit MIDI data missing/invalid. Review GPIF.");
  console.log("Playback metadata only. Audibility requires listening in Guitar Pro.");
}


if (errors.length) {
  console.error(errors.length, "issues", errors.slice(0,15));
  process.exitCode = 1;
}

