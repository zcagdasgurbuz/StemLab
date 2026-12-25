# StemLab backlog

## Project storage follow-up

- Add a verified relink action for missing audio and a preview of unused files before cleanup.
- Add project rename and archive controls.

## UI ideas for later review

- Give Settings its own page. Keep a Settings link in the sidebar and move the audio buffer control and output latency display to the page.
- Fix the welcome screen's New project and Open project buttons. Give both labels enough width and padding to stay on one line without clipping. Scope the 30 px button width to mixer controls and check the new-project dialog too.
- Make the sidebar easy to collapse and reopen from both the project screen and the mixer. Make the existing header toggle more visible and clearly indicate the action in each state.
- **Medium** — Make it easy to reset mixer settings for one stem or all stems. Keep the existing Reset mix action and add a per-stem reset that leaves other stems unchanged.
- **Low** — Double-click a displayed gain or pan value to type an exact number. Keep double-clicking the slider itself as the shortcut to reset that value.
- Revisit the status bar once autosave is available. Keep output latency and underrun information accessible.
- Collect additional UI requests before the polish pass.

## Later workflows

- Separate any track locally with progress and cancellation.
- Merge selected stems, inspect their history and export lossless audio.
