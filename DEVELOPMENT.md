# How we work on this repo

The history should read like a list of features and fixes, one step at a time.

## Branches

- `main` always runs: the Host starts, the timeline opens, the player follows Live.
  Nothing half-done lands there, because the other Mac pulls `main` with
  `Update.command`.
- One branch per feature or fix: `feature/<short-name>` or `fix/<short-name>`.
  Experiments that may be thrown away: `experiment/<short-name>`.
- A branch is merged into `main` with a merge commit (`git merge --no-ff`), so
  `git log --first-parent main` shows one line per feature.
- Delete the branch after merging.

## Commits

- **Small and whole.** One commit is one step that works on its own:
  "keep the music analysis with a project", then "a New bounce button on the Host".
  Not "timeline stuff" at the end of the day.
- **Commit as soon as a step works.** Don't start the next step with
  uncommitted changes from the previous one. If a session ends mid-step,
  commit what works on the branch and say in the message what's left.
- **Message:** one plain sentence in the imperative style the log already uses,
  under ~72 characters, saying what the change does for the show:
  `Timeline: Escape on a new cue removes it`, `Host: Live on another Mac`.
  If the why isn't obvious, add a short body after a blank line.
- No `wip`, `fix stuff`, `update`, `misc`. No tool or assistant attribution
  lines, and no mention of them anywhere in the repo.
- Refactors, formatting and renames get their own commit, separate from behaviour changes.
- The show itself (plan files, media, bounces, projects) lives in the show
  folder, never in this repo (see `.gitignore`).

## Features and their status

`features.yaml` lists every feature with its status:
`planned` → `building` → `testing` → `shipped` (or `dropped`).
Change a feature's status **in the same commit** that moves it, so the history
and the list never disagree.

## Before merging into main

1. `python3 -m py_compile *.py` passes.
2. The change is checked on a copy of the show folder, never the real one:
   `INTERMISSION_SHOW=<copy> python3 plan_server.py --port 8766 --no-open`,
   then the page at `http://localhost:8766`.
3. `features.yaml`, `START_HERE.md` and `docs.html` are up to date.

## Releases

`python3 release.py X.Y.Z` bumps `VERSION`, writes `CHANGELOG.md` from the
commit subjects since the last tag (merge commits left out), tags `vX.Y.Z` and
pushes after asking. Never bump `VERSION` by hand. The other Mac picks a
release up with `Update.command`.
