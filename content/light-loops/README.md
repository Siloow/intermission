# Control-band presets

1920x120, 16 fixtures, written at 140 bpm. Made in stage space from
rig.json: re-run `uv run make_light_loops.py` after moving fixtures.

White on black on purpose: colour comes from a Solid Color layer under
them, or a Colorize on top. The Colour category carries its own.

## Wash

| clip | bars | what |
|---|---|---|
| `breathe.mp4` | 4 | the whole rig swelling and falling |
| `breathe-slow.mp4` | 8 | the same, over eight bars |
| `glow-drift.mp4` | 8 | every fixture drifting on its own, slowly |
| `candle.mp4` | 2 | a warm, uneven flicker |
| `full.mp4` | 1 | everything on, steady |
| `tremor.mp4` | 1 | a low, uneasy shimmer on every fixture |
| `dark-glimmer.mp4` | 4 | near black with rare twinkles: holding a breath |

## Sweep

| clip | bars | what |
|---|---|---|
| `wave.mp4` | 2 | a smooth sine travelling across the stage |
| `sweep-lr.mp4` | 2 | a soft head crossing the stage, left to right on the plan |
| `sweep-rl.mp4` | 2 | the same, right to left on the plan |
| `pingpong.mp4` | 4 | a head sweeping across and back |
| `sweep-out.mp4` | 2 | from you outward, the nearest first |
| `sweep-in.mp4` | 2 | from the far edges in toward you |
| `rotate.mp4` | 2 | a beam of light going around you |
| `rotate-back.mp4` | 2 | around you the other way |
| `ripple.mp4` | 1 | every beat a ring from you outward |
| `slow-rotate.mp4` | 8 | a beam going around you, slowly |

## Chase

| clip | bars | what |
|---|---|---|
| `chase.mp4` | 1 | eighth notes, zone by zone across the stage |
| `chase-pairs.mp4` | 1 | mirrored pairs, from the middle out |
| `chase-random.mp4` | 2 | one fixture at a time, at random, on the eighths |
| `alternate.mp4` | 1 | odd and even fixtures flipping each beat |
| `sides.mp4` | 1 | stage right, stage left, on the beat |

## Rhythm

| clip | bars | what |
|---|---|---|
| `pulse.mp4` | 1 | a hit on every beat, decaying |
| `pulse-8.mp4` | 1 | a hit on every eighth |
| `kick-snare.mp4` | 1 | hard on 1 and 3, softer on 2 and 4 |
| `offbeat.mp4` | 1 | hits on the and |
| `downbeat.mp4` | 1 | one long hit per bar |
| `gate.mp4` | 1 | a sixteenth-note trance gate |
| `heartbeat.mp4` | 1 | lub-dub once a bar, for suspense |
| `half-pulse.mp4` | 1 | a hit every two beats: half time |

## Strobe

| clip | bars | what |
|---|---|---|
| `strobe.mp4` | 1 | eighth-note strobe |
| `strobe-16.mp4` | 1 | sixteenth-note strobe, short flashes |
| `strobe-random.mp4` | 2 | fixtures flashing at random, on the sixteenths |
| `blinder.mp4` | 1 | one full flash on the downbeat |
| `stutter.mp4` | 1 | steady, then four flashes on the last beat |

## Build

| clip | bars | what |
|---|---|---|
| `build.mp4` | 4 | brighter and busier toward the end |
| `riser-strobe.mp4` | 4 | a strobe speeding up over four bars |
| `riser-sweep.mp4` | 4 | sweeps speeding up over four bars |
| `fill-up.mp4` | 4 | fixtures joining one by one, outside in |
| `swell-16.mp4` | 16 | sixteen bars from nothing to everything |

## Colour

| clip | bars | what |
|---|---|---|
| `hue-sweep.mp4` | 4 | colour travelling across the stage |
| `hue-rotate.mp4` | 4 | colour going around you |
| `two-tone.mp4` | 4 | warm and cool halves, swapping each bar |

## Bars

| clip | bars | what |
|---|---|---|
| `bar-scan.mp4` | 1 | a dot running along each pixel bar |
| `sparkle.mp4` | 2 | pixels and pars twinkling at random |
| `bars-chase.mp4` | 1 | one pixel bar at a time, on the beat |

## Utility

| clip | bars | what |
|---|---|---|
| `identify.mp4` | 4 | one fixture at a time, in patch order, to check it |

## Show

| clip | bars | what |
|---|---|---|
| `me-warm.mp4` | 1 | the four pars round you, warm white, steady |
| `me-cozy.mp4` | 4 | the four round you, amber and low, flickering softly |
| `me-bars-breathe.mp4` | 8 | round you breathing warm, each its own; the bars a slow amber drift |
| `me-bars-ember.mp4` | 8 | round you and the bars, low ember red, drifting |
| `me-bars-ice.mp4` | 8 | round you pale ice, the bars a slow cold shimmer |
| `me-bars-green.mp4` | 8 | emerald, teal and lime drifting over you and the bars |
| `full-energy.mp4` | 8 | every par rose, every bar blue, each swelling on its own |
| `full-drive.mp4` | 8 | every par rose and lower, the bars a slow blue drift |
| `near-energy.mp4` | 8 | round you, the sides and the bars: a slow beam round you |

## Where the fixtures sample

From `band.py` (run `python3 band.py` to print it). In the Lumiverse, put
each par on its sample point, and stretch each bar's pixels from its first
sample to its last:

| fixture | cell | samples |
|---|---|---|
| PAR_01 | 0–96 | x 48 |
| PAR_02 | 96–192 | x 144 |
| PAR_03 | 192–288 | x 240 |
| PAR_04 | 288–384 | x 336 |
| PAR_05 | 384–480 | x 432 |
| PAR_06 | 480–576 | x 528 |
| PAR_07 | 576–672 | x 624 |
| PAR_08 | 672–768 | x 720 |
| BAR_01 | 768–960 | x 776 → 952 (12 pixels) |
| BAR_02 | 960–1152 | x 968 → 1144 (12 pixels) |
| BAR_03 | 1152–1344 | x 1160 → 1336 (12 pixels) |
| BAR_04 | 1344–1536 | x 1352 → 1528 (12 pixels) |
| PAR_09 | 1536–1632 | x 1584 |
| PAR_10 | 1632–1728 | x 1680 |
| PAR_11 | 1728–1824 | x 1776 |
| PAR_12 | 1824–1920 | x 1872 |

Play `identify.mp4` and watch the previz (or the real rig): the fixtures
should light one at a time in patch order. If they do not, the fixtures
are in the wrong cells.
