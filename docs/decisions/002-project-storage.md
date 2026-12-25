# 002 · Project storage

Proposed for review · 2026-12-24

## User experience

New Project creates a named empty session. Open Project restores track order, labels, both mix banks and the active bank, with playback paused. Open Stems adds files to the current project. Start new imports muted when there is already audio in the project. Reopen the last project on launch. Keep the output buffer preference device-local.

## One library per Windows user

Default to %LOCALAPPDATA%\StemLab, separate from the checkout. Keep stemlab.db, objects, staging and disposable cache folders together. No model files in the object store. A backup requires the database and objects together. A Git checkout alone cannot recover projects.

Store each import byte for byte, including its container and metadata. Compute SHA-256 while copying. Use objects/<first two hex digits>/<full digest> with no filename dependency. Identical copies share one object. Two encodings of the same performance remain distinct. Decode and resample for playback in memory. Generated stems use lossless WAV.

## SQLite model

| Table | Key and important fields | Invariant |
| --- | --- | --- |
| assets | digest, bytes, format, sample_rate, channels, frames | Global immutable content. Derive the path from the digest. |
| projects | id, name, active_bank, updated_at, archived_at | A project owns its session and history. |
| tracks | id, project_id, digest, name, position, bank_a, bank_b, removed_at | Each track has a stable identity even when another track uses the same asset. |
| operations | id, project_id, kind, model, model_version, settings, created_at | One completed import, separation or merge. Only record known provenance. |
| operation_tracks | operation_id, direction, ordinal, track_id, role | Ordered inputs and outputs. Track and operation must share a project. |

Bank A and B each hold a validated JSON object with gain in dB, stereo balance, mute and solo. The UI can send both in one small update keyed by track ID. Store the exact gain and balance used in a merge in the operation settings so later mixer edits cannot rewrite its history. Track audio references are fixed. Processing creates a new track. A track has at most one producing operation, even if its audio deduplicates.

Keep project and asset foreign keys enabled on every connection. Enforce same-project edges using composite foreign keys. Use SQLite user_version and ordered transactional migrations. Refuse newer schemas. Leave the last valid database intact on migration failure.

## Writes and recovery

1. A single application writer serializes imports, saves and cleanup. Keep disk work off the audio callback. Limit the first version to one writer per library.
2. Stream imports or worker outputs into unique staging files on the same volume. Close and flush them, validate audio, and publish by atomic rename without replacing existing content. Check an existing object against its digest before reusing it.
3. After all files exist, commit asset rows, tracks and operation history in one SQLite transaction. On failure leave the previous project usable. A crash can leave orphan files. Present them in cleanup preview.
4. Coalesce mix edits for 300 ms, save both banks and the active bank together, and flush before switching projects or closing. Scope queued edits to their project. Keep edits in memory and show a retry action on write failure. Never claim a failed save succeeded.
5. If an object is missing, show an offline track and offer relink by verified digest. Keep the remaining tracks playable.

## Removal and retention

Removing a track hides it from the mixer. It remains recoverable and keeps its object alive. Archive projects similarly. Cleanup initially covers abandoned staging files and objects with no references, including files with no database row. Preview the count and bytes, then recheck under the writer lock. Never follow links out of managed storage. Do not touch external originals. Explicit permanent history pruning can wait.

## Existing session

Offer a one-time import of the prototype JSON and its four WAVs. Reuse the legacy project ID to make retries idempotent. Preserve names, order, mute state and parent relationships. Label the three stems as externally separated with BS-RoFormer SW and leave its version unknown. The original mix in the session is a decoded WAV. Do not silently substitute the source MP3. Keep the old folder unchanged. Only one mix was persisted, so initialize both banks from that mix.

## First acceptance checks

- Import one WAV twice under different names across two projects. Verify one object and independent mixer state.
- Close immediately during a slider drag. Reopen and verify the latest completed edit and both banks.
- Simulate interruption after publication but before commit. Verify no broken tracks and a recoverable orphan.
- Remove a source and verify derived tracks still play. Verify cleanup excludes shared, archived and hidden tracks.
- Import the prototype twice and check track count, audio digests and parent links.
