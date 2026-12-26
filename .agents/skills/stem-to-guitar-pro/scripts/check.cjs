/* Independent notation reader. Usage: node check.cjs file.gp [expected-track-count] */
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
if (errors.length) {
  console.error(errors.length, "issues", errors.slice(0,15));
  process.exitCode = 1;
}

