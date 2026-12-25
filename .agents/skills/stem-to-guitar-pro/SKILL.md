---
name: stem-to-guitar-pro
description: Transcribe user-supplied WAV or MP3 stems, mixes or StemLab exports into a musically reviewed editable Guitar Pro GP5. Use for one-to-one vocal, guitar, harmonica or multitrack tabs, adding parts to a backing score, or correcting automatic GP transcriptions against supplied audio.
---

# Stems to Guitar Pro

Work independently of the app and prior chats. Deliver a real, editable score. Use automatic detections as candidates and make a second musical pass against the audio. Keep all processing local. Never fetch a recording or reconstruct absent copyrighted material. Use only the music supplied for the task.

## Establish the inputs

- Inventory the accessible files, durations, channel counts, rates, offsets and requested parts. If missing, request the source stems or mix. Accept a single track. Honor instrument labels from the user, especially for generic names like Other. Ask only if ambiguity matters after inspection.
- Default to one full-length GP5 with one clearly named track per requested instrument. Exclude duplicate parent mixes or alternate renders. Preserve the original backing score when adding a part. Write a separate copy and check the existing parts for changes. If a newer .gp cannot be round-tripped safely, request a GP5 export or supply a synchronized additive part and disclose limitations.
- For new exports from StemLab prefer separate aligned WAVs, identical start and end, untrimmed silence, no mix gain or pan, 32-bit float if peaks exceed unity. Preserve the originals. Work with what is provided.
- Use a per-job working directory. Keep a reproducible build script, measured time map and corrected note events there during revisions. Never edit application code or put song data in this skill.

## Build one clock

1. Decode with soundfile or FFmpeg. Inspect channels before summing. Compare common transients across stems and keep leading rests. Never align the first attack of every instrument to zero.
2. Measure tuning from several stable tones. Take supplied tempo and meter seriously. Cross-check spectral flux and onset autocorrelation over long and short windows against accents, bass motion, harmonic rhythm and repeated phrases. Check half and double time. Locate the first downbeat and any pickup. Treat a silent lead-in separately from meter.
3. Record bar boundaries in seconds. For drift or rubato use section or bar tempo changes. Compute BPM as 60 times quarter beats divided by elapsed seconds. Carry integer tempo rounding residual forward to avoid accumulating drift. Keep breaks, pickups and final ritardando. Avoid creating a measure for an isolated detector error.
4. Save performed onset, offset, MIDI pitch, strength and evidence separately from written bar, subdivision, duration, tie and fingering. Share the clock across all parts. Choose the simplest rhythm supported by attacks, including swing, tuplets and syncopation. Check for a systematic offset before quantizing.

## Transcribe by ear and measurement

Inspect representative passages and every questionable transition at slower playback or by waveform, fundamental contours and spectra. Use local NumPy/SciPy or equivalent. Compare recurring phrases independently. Keep actual variations, entrances, fills and endings. Leave unresolved gaps explicit. Never substitute a newly composed line for a requested transcription.

- **Guitar** — Start with polyphonic note and onset candidates such as Basic Pitch. Inspect short attack windows and longer harmonic spectra. Check whether upper peaks follow a lower fundamental exactly. Separate fresh attacks from open strings ringing across changes. Infer chord shapes from bass, inner voices and top line, then test against the individual sounded pitches. Distinguish a swept strum from a picked pattern. Reuse supported shapes and rhythmic patterns with bar-specific corrections. Prefer economical position shifts, feasible stretches and one simultaneous pitch per string. Default to standard E A D G B E unless evidence or instructions indicate alternate tuning. Account for capo once. Add chord names, stroke direction, let-ring, slides, bends, hammer-ons and pull-offs only where supported.
- **Vocals** — Write the sung line on a vocal staff at sounding pitch unless asked to arrange for guitar. Estimate F0 every 5–10 ms with Praat/Parselmouth or equivalent. Set the range from the singer. Check octave jumps with odd and even harmonics. Smooth candidates with a continuity cost and an explicit unvoiced state. Use vowel attacks, consonants and energy dips to recover repeated pitches. Preserve intentional short approaches, sustained notes and breaths. Avoid splitting vibrato into tiny chromatic notes or snapping genuine accidentals to the key.
- **Harmonica** — Identify active phrases first. Plot harmonics in each window, check for octave errors and compare against simultaneous vocal or guitar leakage. Require independent harmonic series for double stops. Follow pitch bends through sustained breath, preserving distinct attacks and chromatic approaches. Cut reverb tails at genuine rests. Recheck every isolated entry and exit, including near-silent spans. Use a treble staff with harmonica playback.
- **Other parts** — Confirm bass fundamentals below guitar, distinguish sustained piano or string voices from fresh onsets, and map drum transients to percussion pitches. Match the requested instrument and preserve meaningful rests.

## Engrave and verify

Use PyGuitarPro in a local environment or a compatible writer. In a StemLab checkout check Cache/guitar-packages for guitarpro and Cache/pitch25 for optional detectors. These are optional caches. Use an isolated environment for missing dependencies. Write with guitarpro.write(song, path, version=(5, 1, 0)). Use separate melodic MIDI channels, reserving zero-based 9 for drums. Typical zero-based programs are 25 for steel acoustic, 53 for voice, 22 for harmonica and 33 for finger bass. Verify clefs and actual playback octaves in a second reader. For virtual treble staves check both clef transpositions and avoid unnecessarily low dummy tuning.

1. Fill active voices to the meter using readable rests, dotted lengths and ties across boundaries. Mark sections. Check for excessive fragments, repeated attacks on held notes and impossible fingerings.
2. Reopen the GP5 and compare track count, names, bar lengths, tempo changes, attacks, pitches and ties to the corrected events. Compare ties via their originating string and pitch if the reader reports a zero fret. Check for dropped notes and spurious parts.
3. Run node "<skill directory>/scripts/check.cjs" "<score.gp5>" N with the expected track count N. It uses @coderline/alphatab from the current directory or Cache/gp-check under the project root. If unavailable, use another independent reader when possible. Inspect the reported first, middle and last attacks against the audio. Seconds are estimates for written bars with step tempos. Check repeats, ramps, intra-bar changes and pickups separately.
4. Compare actual audio landmarks at the beginning, middle, each transition and ending. Revisit any accumulating drift, misaligned rests or suspicious octaves. If Guitar Pro playback speed differs from the written tempo, check audio sync points and playback percentage. Structural checks alone cannot establish fidelity.
5. Return the actual file with a short account of parts, timing, checks performed and specific uncertain passages. Distinguish parser validation from opening in Guitar Pro. If revising, keep unaffected parts stable and rerun checks.
