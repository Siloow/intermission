# Changelog

What changed in Intermission, newest first. `python3 release.py x.y.z` adds a
section from the commits since the last release; edit it into sentences when a
release deserves them. The version shows next to the name in the top bar — click
it for this list, in the docs — and on the Host.

## Unreleased

- **Automation lanes** fold to a thin strip, show values as sent in the target's
  units, have a rest value, shape by segment (chips) and take gestures (build,
  snap, dip, breathe, hold to the end of the song). Ramps into the next song are amber.
- **Room to see the show** — the music and the notes are pinned at the top, a
  layer folds away with its automation (click its name), **Fit** (F) shows the
  whole show, and the Resolume panel is a drawer (R).
- **The music in the timeline** — `analyse_music.py` writes `analysis.json`; a strip
  under the ruler shows each bar's energy, the parts and drops; ♪ (M) snaps to them;
  Show → Music lists suggested locators to add in Live.
- **Checks** — a tab listing what would go wrong in the room, as you edit; click
  one to go there.
- **Smoother zoom** — a trackpad pinch zooms by how far the fingers move, and only
  the part of the set around the view is built, so a zoom step redraws in about
  10 ms instead of 50–100.
- **Light colour cues show their colour** along their bottom edge, over time
  (`make_colour_loops.py --swatches`).

## 0.1.1 — 2026-09-29

- **What changed, in the docs** — the changelog is rendered at the end of *How
  Intermission works*; the version next to the name in the top bar links there.
- **The tools moved** to `~/Work/swaile/intermission` (they were the `venue`
  folder inside `blender-visualisation`). Nothing depends on the location: the
  show folder and the Library's source folders are per Mac and absolute.
- The Library scan skips the tools folder by path, not by its old name.
- The Host shows a new version without a restart.

## 0.1.0 — 2026-09-29

The first numbered version: everything built so far, as one system.

- **Show timeline** — the visual plan against the music: cues anchored to the
  sections of the Ableton set (locators are the contract), fades and easing,
  automation at three levels, looks, a quick picker, Drive from the timeline.
  Waveform of the bounce, an overview strip, ruler zoom, sticky labels.
- **Player** — follows Live over AbletonOSC and fires Resolume over OSC; panic
  and resume; picks up plan edits while running; restarts itself on show night.
- **Floor plan** — place the pars in the browser with a 3D preview; looks as
  colours per par; 38 light presets on the control band; the Blender previz
  follows Resolume over Art-Net and Syphon.
- **Library** — gathers renders, image sequences and live sources, converts to
  DXV, installs into the screen layers. Which folders to look in is per Mac.
- **Host** — projects (save, load, new), one click to start everything for
  test or the show, and the versions of everything the show runs on.
- **Two Macs** — the code is this repo; the show is one folder in Dropbox
  (`showfolder.py`). `START_HERE.md` for the second Mac, `Update.command` to
  pull the tools.
- Launchers: `Test.command`, `Live.command`, `Intermission.command`, with
  `preflight.py` checks. Docs at `/docs`.
