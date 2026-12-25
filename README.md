# StemLab

A personal Windows workstation for AI stem separation and multitrack listening. Separate tracks locally, audition stems and save mixes. See the [architecture decision](docs/decisions/001-architecture.md).

## Count-in

Choose **Count-in** next to the transport, then **1 bar** or **2 bars**. Press Play or Space to hear the clicks and see the remaining beats before playback at the cursor. Pause cancels and holds position. Stop cancels and rewinds. Choose **Off** to resume immediately.

The count follows the selected track's analysis timing, including project timing and manual analysis overrides. Without a tempo it starts at 120 BPM in 4/4. Adjust BPM and meter in the menu, or turn off **Follow analyzed tempo** to override a detected tempo. BPM counts quarter notes. Each numbered beat clicks, including six eighth notes in 6/8. Count-in settings last for this session and never affect exports.

## Guitar tablature and Guitar Pro

For a combined score, run **Notes** analysis on each stem and click **Multitrack GP5** in the mixer or sheet. Choose parts, check instrument assignments, and adjust tuning and capo per guitar or bass. Each mixer track has one row. Expand the instrument count to select individual parts from a mixed track. Each checked instrument becomes a separate GP5 part. Tracks without notes are disabled. Selecting several tracks in the mixer limits the initial selection to those tracks. When both a parent and its analyzed descendants are candidates, only the descendants start checked to avoid doubling.

**Timing** defaults to the project reference. All parts share that grid, including pickups, leading silence and trailing rests through the last note. Change the timing source to use another track's grid for the whole score. **Export GP5** writes one editable file with notation and tabs for guitar and bass, percussion for drums, and standard notation for other instruments. GP5 supports seven simultaneous note slots per staff. The export status reports merged or unplayable notes. GP5 names are limited to 40 bytes in the Windows Western encoding.

For a single guitar part, analyze **Notes** on an isolated pitched track, then open **Note sheet** or **Chord sheet** and click **Guitar tab**. Filter to one instrument for mixed transcriptions. Select tuning and capo, click frets to audition the original attacks, then choose **Export GP5**. The file contains one editable six-string part with the displayed fingering. No audio is embedded. Existing virtual environments need the updated requirements.

The tab uses the song grid or independent track timing. Check the meter and tempo before export. Missing tempo defaults to 120 BPM. Playback follows the recording. GP5 uses a sixteenth-note grid. With automatic beat tracking, StemLab derives a four-beat grid from inconsistent downbeats without changing cached note times. It writes tempo changes, leading rests and the audio tail to the score. Manual timing settings and estimates without detected bars use fixed tempo. For meters other than 4/4, select the meter manually. Early pickups can add leading measures. The arranger favors nearby positions, open strings and keeping notes ringing. It shortens notes when a string is reused, merges duplicate pitches at the same grid position, excludes drums and reports merged or unplayable notes. Fingerings are estimates, and techniques such as slides and bends are not inferred.

## Run on Windows

Double-click **StemLab.exe** to open the desktop app without a terminal. Startup diagnostics go to `Cache\launcher.log`. The original **StemLab.cmd** remains available for console debugging.

For a fresh checkout, use Python 3.12, Node 24, and WebView2. In PowerShell from the repository root run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Build-Launcher.ps1
.\StemLab.exe
```

The launcher prefers the virtual environment, then tries the existing ComfyUI Easy Install interpreter under Documents, then Python on PATH. It installs nothing. The current TypeScript view uses Node to strip types at launch. React and Vite are deferred until packages are available.

## Projects

The collapsible sidebar holds New project, Open project and Close project. Recent projects lists up to eight sessions. Open project searches the full library. A prototype session appears under its own name. Opening it for the first time copies its WAVs into managed storage and leaves the old files intact.

In **Storage → Projects**, choose **Move to Trash** and confirm. Restore it in Storage or in **Open project → Trash**. Audio, track order, mix and project name are retained. Open a legacy session once before moving it to Trash.

Close project saves edits, releases playback and returns to the project screen. Exiting the app with a project open restores it paused at the next launch. Explicitly closing the project leaves the project screen open on restart.

**Add track** copies selected files to the local library. They start at frame zero. Adding files to a nonempty project starts the new tracks muted. Identical files share storage, and their mixer settings stay independent. Edits autosave after 300 ms of inactivity and flush on switching or closing. If a write fails, check available disk space and use Retry save. Reset mix returns gain to 0 dB and pan to center, keeping mute and solo choices. Right-click a track to reset just that track. Drag the grip next to its number or use Move up and Move down in the menu. Track order saves with the project.

### Edit, merge and export

Ctrl-click to select individual tracks or Shift-click for a range of visible tracks. Right-click to rename a track, choose its color, duplicate it, or remove the selection. Duplicates share the original audio. Removal keeps unselected children and stored files.

Use **Ctrl+Z** to undo, **Ctrl+Y** or **Ctrl+Shift+Z** to redo, or use the header arrows. Each project keeps its last 100 edits until StemLab exits. This covers adding and removing tracks, duplication, naming, colors, grouping, ordering, mixer changes, merging and separation. One slider drag is one edit. Redo reuses the stored audio. A new edit clears redo. Exported files and project trash are independent of track history.

Choose **Merge** with two or more tracks selected. StemLab renders a muted 32-bit float WAV track, leaving the original tracks unchanged. Select **Apply track gain and pan** to bake in those controls. A merged track can be separated again.

**Export** opens the Windows folder picker after choosing one of three modes.

- One file per selected track uses the track names.
- Selected tracks together writes a single sum. Both selection modes can apply gain and pan.
- Current audible mix follows gain, pan, mute and solo and clips at full scale like playback.

The **Include** menu filters both selection modes. The preview shows each track once in mixer order, even when groups overlap or are collapsed.

- **Selected tracks only** is the default.
- **Include descendants** includes the selected tracks and everything beneath them.
- **Leaf tracks only** keeps tracks without children in those branches.
- **Audible tracks only** filters those branches by mute, solo and the gain floor across the project.

The first three options include muted tracks. Combining sources with their stems may double the signal. Current audible mix always uses the whole project.

All exports are stereo at 44.1 kHz. Choose WAV (16-bit or 24-bit PCM, 32-bit float), FLAC (16-bit or 24-bit), or MP3 (128, 192, 256 or 320 kbps CBR). The last folder is remembered and filename collisions get numbered suffixes.

- **Preserve original** defaults to 32-bit float WAV and keeps over-range samples. For unmodified stems, export individually and uncheck **Apply track gain and pan**.
- **Prevent clipping** is the default for PCM, FLAC and MP3. Only over-range files are attenuated, to -0.1 dBFS for PCM or -1 dBFS before MP3 encoding. Lossy decoding can change peaks.
- **Normalize** adjusts each non-silent file to a sample peak of -1 dBFS by default. Set a target from -60 to 0 dBFS.

Peak adjustments use one gain across both channels after mixing. Separate files are adjusted independently. To retain relative levels between stems, use float WAV with Preserve original.

### Reduce reverb

Select a track and open **Process → Restoration → Reduce reverb**. Unload any previously loaded model first. Click **Prepare**, start at 25% strength, then click **Process**. The new Dry track is a child of the original. This local CPU effect estimates late reflections with weighted prediction error. Check the sustain and compare at matched loudness before keeping it.

### Track groups

Each separation puts new tracks directly under its source. Older projects group existing stems by their recorded source when opened. The small label above a nested track names its current group. Click the count to collapse or expand that branch. Hidden tracks keep playing.

Move up and Move down swap whole branches at the same level. Drag the grip to place a branch before or after another one at the destination level. **Nest under previous** makes the preceding sibling its group. **Move out one level** places the branch after its current group. Manual grouping preserves the original separation history shown in Separate.

Open **Storage** to see managed audio, models and cache sizes. Project sizes include removed tracks and count each shared file once per project. The library total counts each stored file once. Savings compare visible track copies across all projects, including Trash, against their unique audio size.

In **Storage → Projects**, use **Move to Trash** or **Restore** for reversible changes. **Delete forever** removes one trashed project and **Empty Trash** removes all trashed projects. Both preview the unique audio bytes that would be freed before confirmation. Files still referenced by another project stay in the library. Permanent deletion includes removed tracks and cannot be undone.

**Review unused files** previews unreferenced audio objects and abandoned import files. Confirming permanently removes verified candidates after a fresh scan. Removed tracks, archived projects, exports, model files and original imports outside the library are unaffected. Installed runtimes and external folders are excluded from the totals.

By default, the library lives under %LOCALAPPDATA%\StemLab. Set STEMLAB_LIBRARY before launch to choose another folder. Close the app before backing up stemlab.db and objects together. Only one window can write a library at a time. The Git repository excludes library data. See the [storage design](docs/decisions/002-project-storage.md).

## Listen

- Space toggles playback. Home rewinds. Click the ruler or a waveform to seek.
- M mutes a track. S solos it. Double-click a slider to reset it.
- Gain uses a nonlinear fader. The bottom is silent, 10% is -30 dB, 30% is -15 dB, 75% is unity and the top is +6 dB.
- Pause playback, then open Settings at the bottom of the sidebar to change the audio buffer. Try 1024 frames first, 2048 for more scheduling headroom or 512 for lower latency. Settings shows output latency. The footer shows any reported underruns. Changing buffer size resets the counter. StemLab remembers the buffer size across launches.
- The meter turns red above full scale. Reduce gain on overlapping tracks. Waveforms are individually scaled.

## Analyze in the mixer

Analysis runs one track at a time in the background. The status bar shows the source track and elapsed time. Keep playing, seeking or mixing while it runs. Cancel stops the worker and keeps previous results. Switching projects leaves the job attached to its original track.

Select a full mix and click **Analyze**. Choose **Use this track as project timing** and select **Key, chords & tuning**. Tempo is included automatically. The analyzed track supplies the song grid and chord lane. The mixer does not sum audible tracks for analysis. Select a vocal, bass or lead stem and run **Notes** separately. Each waveform shows its own pitch contour. The mixer shows the live chord for the analysis dropdown. Opening the sheet selects the current mixer track if it has chords or notes. Otherwise the dropdown selection stays in effect. Use the dropdown to switch tracks within the sheet.

Use Grid, Chords and Notes to toggle each overlay. Hover over a chord region or analyzed waveform for detail. The dropdown switches between analyzed sources. Reopen Analyze on a track to review its estimates or change settings. **Reanalyze** bypasses the cache and updates the shared estimate only after success. Identical audio with the same analysis configuration shares that result. Each track retains its own manual overrides. Manual tempo, bar-one offset, key, meter and tuning are saved independently from the estimates. Leave numeric fields blank for automatic values.

The local CPU worker estimates a steady tempo and beat phase from spectral flux. It cannot identify downbeats or changing tempos reliably. Meter defaults to 4/4. Pitch-class profiles estimate major/minor keys and triads. Tuning is an estimate relative to A4. The built-in note detector uses autocorrelation for one dominant pitch, so chords and overlapping instruments can produce incorrect notes. Short, silent or ambiguous passages may have no estimates. Review results by ear before transcribing.

The library caches results by audio digest, algorithm version, analysis selection and tuning. Track-specific overrides stay separate, including for duplicate tracks. The mixer displays estimates only. Score editing and tab export are future work.

### Neural rhythm and chord analysis

The optional engine reuses the isolated separator Python environment. After setting up that environment, run this once from the repository root in PowerShell, then restart StemLab.

```powershell
.\Cache\separator-env\Scripts\python.exe backend\analysis_models.py
```

The installer verifies pinned downloads of [Beat This!](https://github.com/CPJKU/beat_this) 1.1.0 with final0 and [ChordMini](https://github.com/ptnghia-j/ChordMini) with ChordNet 2E1D. Weights and code stay under Cache. Analysis runs locally with CUDA when available and otherwise CPU. The original CPU analyzer remains selectable.

Choose **Analyze** on the full recording, select **Beat This! + ChordMini** and choose **Use this track as project timing** with **Key, chords & tuning**. Use Auto meter and leave tempo and bar start blank for detected downbeats. Setting any of these manually switches to a fixed grid. The displayed BPM summarizes median beat spacing. The time signature defaults to 4/4 and is not inferred. Key uses a duration-weighted chord heuristic with the spectral estimate as fallback. The note engine is selected separately. Manual tuning affects the built-in pitch detector only for note transcription. ChordNet and MuScriptor use their trained pitch representations.

### Hybrid chords

When the analysis source has a beat grid and saved MuScriptor instrument notes, a chord selector appears beside the analysis dropdown. The mixer label, chord lane, sheet and chord navigation share this choice. Switching modes is local and immediate. It does not rerun models or replace any cached analysis.

- **Hybrid / Detailed** is the initial view. It considers extended chords, added ninths, inversions and slash bass notes.
- **Hybrid / Standard** simplifies ninths and keeps sevenths and slash bass notes.
- **Hybrid / Basic** hides bass inversions and most extensions, keeping suspended, augmented and diminished qualities.
- **Original chords** restores the unmodified predictions, including their original event times.

For a group, StemLab uses available harmonic notes in the child branches, falling back to the parent's own notes when none are available. A single stem uses only its own notes. Voice, drums, timpani and chromatic percussion are excluded. The instrument filter on the sheet changes the visible notes independently of chord calculation.

The estimator scores pitch combinations within bars, weighting overlap, beat position, bass and the original chord prediction. It can keep multiple changes within a bar when the original labels and note evidence support them. If the notes are sparse, the original estimate is retained. Without original predictions the estimator can suggest at most one chord per bar. Fast changes, passing tones and missing notes can still produce ambiguous labels.

### Optional vocal and drum transcription

After setting up the separator environment, run `.\Setup-Specialists.ps1` from the project folder. Setup downloads checksum-pinned code and weights under `Cache\specialists`. It shares the separator's PyTorch installation and installs inference dependencies into a separate directory. Once installed, transcription runs offline on CUDA when available, otherwise CPU.

Select an isolated track, open **Analyze**, enable **Notes**, and choose the engine in **Note transcription**. The specialist sets its own instrument. **Follow project** keeps the existing beat grid. Completed reports remember the engine, and each engine has a separate cache entry. Reanalysis replaces the displayed report only on success. MuScriptor Large remains the default when installed.

- **SOME + RMVPE** targets one singing voice. [SOME](https://github.com/openvpi/SOME) supplies note boundaries, rests and pitch estimates. StemLab checks pitch against the median voiced frequency from [RMVPE](https://github.com/yxlllc/RMVPE) and keeps SOME's estimate for sparse or conflicting evidence. The model is tuned to A4 = 440 Hz. Long uninterrupted passages are split at 20 seconds to limit memory, so boundaries may split a held note. The [SOME model release](https://github.com/openvpi/SOME/releases/tag/v1.0.0-baseline) uses CC BY-NC-SA 4.0.
- **ADTOF** uses the [PyTorch port](https://github.com/xavriley/ADTOF-pytorch) for kick, snare, tom, hi-hat and cymbal onsets. The sheet uses a 100 ms display window for each hit. The five groups do not distinguish individual tom sizes, open/closed hats or cymbal types. Simultaneous hits can share one position.

### Optional polyphonic transcription

1. Set up the separator Python environment first. Run `.\Setup-MuScriptor.ps1` from the StemLab folder in PowerShell. It installs the MuScriptor 0.4.0 inference packages under `Cache\muscriptor-packages` and reuses the separator's PyTorch installation.
2. Sign in to [MuScriptor Large](https://huggingface.co/MuScriptor/muscriptor-large) or [Medium](https://huggingface.co/MuScriptor/muscriptor-medium), review and accept the model terms, then download **model.safetensors** and **config.json** from the Files tab. The model weights are CC BY-NC 4.0.
3. Keep each pair together in its own folder named `muscriptor-large` or `muscriptor-medium` under Downloads or `Cache\analysis-models`. The latter takes priority. Use `STEMLAB_MUSCRIPTOR_LARGE_DIR` or `STEMLAB_MUSCRIPTOR_MEDIUM_DIR` for custom locations. Reopen Analyze after downloading. StemLab checks the configuration and file size, then verifies the weights against the pinned SHA-256 before inference.
4. Under **Analyze**, enable **Notes**, select **MuScriptor Large** (preferred when installed) or **Medium** and choose **Auto-detect** for a mix or a specific instrument for an isolated stem. An explicit choice constrains every detected event to that instrument. Run **Reanalyze** to replace an older report. Audio stays local. CUDA is selected when available, otherwise CPU.

The note sheet briefly highlights each new attack, including notes struck together. Sustained notes stay visible without lighting up again. For multiple detected instruments, the sheet filter changes the visible notes while keeping the same chords, project timing and playback. Drum hits use kit labels. Performed timing, instrument and MIDI pitch are retained. The model does not report playing dynamics or string positions.

To analyze a single instrument, select its track, choose **Analyze**, and check **Key, chords & tuning**. **Follow project** uses the same beats, bar boundaries and meter as the timing source, even when a stem has an older tempo estimate. Chords, melody, key and tuning still come from the selected track. Choose **Independent timing** and run analysis to give one track its own grid. To change the project grid, analyze another track with **Use this track as project timing**.

When opening older projects, StemLab prefers the earliest imported recording with a usable tempo over a previously selected separated stem. This leaves saved estimates intact. An explicit project timing choice takes priority.

Enable **Notes** during analysis to see note names in the sheet. Select the analyzed track in the dropdown and open **Note sheet** for melody alone or **Chord sheet** for combined analysis. With **Grid** on, read notes from top to bottom within each beat. A dash before a pitch marks a held note. Click a note to seek to its onset. **Notes** toggles the melody beneath chords.

**Grid** in the chord sheet displays numbered beats. Click a number to seek to the beat or a chord to hear its original onset within the measure. The highlighted column follows playback. With a fixed grid, each column represents a meter subdivision.

**Chord sheet** wraps measures into rows. Click a measure or chord to seek, navigate with Previous chord and Next chord, and toggle Follow to stop automatic scrolling. Dimmed symbols continue from the previous measure. Intro and Tail describe time outside the detected downbeats and final beat. Without tempo, the view uses five-second ranges. Separate tracks retain their own estimates. Changing analysis engines keeps the previous cache entry and updates the displayed analysis when the new run completes.

## Models

For Demucs, MDX23C, RoFormer, VR and MDX-Net, see the [optional audio-separator worker](docs/models.md#optional-audio-separator-worker). Open **Models → Browse** to search and install models.

The [model manager](docs/models.md) discovers local waveform models, including compatible INTERSECT downloads. Select a device and load or unload a session from the sidebar. Select a track and click Process in the toolbar or its right-click menu. Choose Separation for stems or Restoration for cleanup. Check the track number, name and parent above the model choices. Pick the outputs to keep. On success the source is muted and the new stems take its place in playback. You can split those tracks again. Settings → Unload idle model after defaults to 10 minutes. Select Never to keep it loaded.

## Verify

Run these commands with the project Python environment active.

```powershell
python -m unittest discover -s backend/tests
python backend/benchmark.py path\to\audio.wav
```

The benchmark mixes independent six-second copies of a local recording for four seconds per configuration. It zeroes output before the device receives it. On the development Focusrite via WASAPI at 44.1 kHz and 512 frames, 6 / 20 / 53 tracks took 0.106 / 0.190 / 0.268 ms at the 99th percentile. No underruns were reported. The driver reported 23.22 ms output latency. This excludes concurrent GPU inference and long-session memory pressure.

## Scope

Python owns the frame clock, audio device and in-memory stereo buffers. Only controls, status and waveform previews cross the desktop bridge. Full audio is decoded into RAM. Missing audio cannot yet be relinked. The experimental ONNX engine and API in App are separate from the desktop process.

Keep recordings, models, exported audio, local projects and caches outside version control.
