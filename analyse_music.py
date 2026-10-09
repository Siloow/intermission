# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy"]
# ///
"""Listen to the backing bounce and write what the music does, per bar, for
the timeline: analysis.json in the show folder.

    uv run analyse_music.py                 # the bounce the timeline plays
    uv run analyse_music.py path/to/x.mp3   # another one, on the same bar grid

Bars are the set's bars as show.json counts them (bar 1 starts at the
bounce's offset, from cues.json's "audio"), so it lines up with the timeline.

What it writes:
  energy   per bar, 0..1 on the whole set's own scale (silence is 0)
  sub, hi  per bar, how much low end and how much top there is, 0..1
  songs    per song: the measured tempo, and its parts (intro, build, peak,
           groove, break, fall, outro, silence), each with an energy and,
           where the energy jumps up into it, a drop
  marks    where a part starts, with a name to give it as a locator in Live
           ("Build 1", "Drop 1", ...); a part like the one before it is a
           minor mark, without a name. The timeline snaps to all of them.

It takes a few minutes for an hour of music. Only numpy and scipy (uv fetches
them), and ffmpeg to decode.
"""
import datetime, json, math, os, subprocess, sys
import numpy as np
from scipy import signal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import showfolder  # noqa: E402

SR = 22050
N_FFT, HOP = 2048, 512
FPS = SR / HOP


def db(v):
    return 10 * np.log10(np.maximum(v, 1e-12))


def smooth(v, n):
    if n <= 1 or len(v) < n:
        return np.asarray(v, float)
    pad = np.pad(np.asarray(v, float), (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(pad, np.ones(n) / n, "valid")


def decode(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def frame_features(x):
    """Band energies and spectral flux per STFT frame, two minutes at a time."""
    def chunk(seg):
        f, _, Z = signal.stft(seg, fs=SR, nperseg=N_FFT, noverlap=N_FFT - HOP, padded=False, boundary=None)
        S = np.abs(Z).astype(np.float32)
        P = S ** 2
        band = lambda lo, hi: P[(f >= lo) & (f < hi)].sum(0)
        L = np.log1p(S * 200.0)
        flux = np.concatenate([[0.0], np.maximum(L[:, 1:] - L[:, :-1], 0).sum(0)])
        return dict(tot=P.sum(0), sub=band(20, 120), hi=band(4000, 11000), flux=flux)
    CH = SR * 120
    out = {k: [] for k in ("tot", "sub", "hi", "flux")}
    pos = 0
    while pos < len(x):
        seg = x[pos:pos + CH + N_FFT]
        if len(seg) < N_FFT:
            break
        ff = chunk(seg)
        n = min(len(ff["tot"]), int(math.ceil(min(CH, len(x) - pos) / HOP)))
        for k in out:
            out[k].append(ff[k][:n])
        pos += CH
    return {k: np.concatenate(v) for k, v in out.items()}


def song_tempo(fl, a, z, label_bpm):
    """Tempo from the autocorrelation of the onset envelope, the octave resolved
    toward the song's labelled bpm."""
    env = fl[a:z] - smooth(fl[a:z], int(FPS))
    env = env - env.mean()
    if len(env) < FPS * 20:
        return None
    ac = signal.correlate(env, env, mode="full")[len(env) - 1:]
    ac /= max(ac[0], 1e-9)
    lags = np.arange(len(ac)) / FPS
    m = (lags >= 60 / 200.0) & (lags <= 60 / 40.0)
    pk, props = signal.find_peaks(ac[m], height=0.02)
    cand = sorted(((60.0 / lags[m][p], float(h)) for p, h in zip(pk, props["peak_heights"])), key=lambda c: -c[1])[:12]
    if not cand:
        return None
    try:
        want = float(str(label_bpm).lstrip("~"))
    except (TypeError, ValueError):
        want = None
    best = None
    for bpm, h in cand:
        for mult in (0.25, 0.5, 1, 2, 4):
            t = bpm * mult
            sc = h * 2.0 + 1.0 if want and abs(t - want) / want < 0.04 else h
            if 50 <= t <= 180 and (best is None or sc > best[1]):
                best = (t, sc)
    return round(best[0], 1) if best else round(cand[0][0], 1)


def parts_of(rows, b0, noise_floor, set_min, set_max):
    """A song's parts: boundaries from a self-similarity novelty on per-bar
    features, plus big level steps; then a label per part."""
    nb = len(rows)
    if nb < 8:
        return []
    F = np.array([[r["db"], r["sub"], r["hi"], math.log1p(r["flux"] * 10), r["onsets"]] for r in rows])
    F = (F - F.mean(0)) / (F.std(0) + 1e-6)
    Fs = np.stack([smooth(F[:, i], 3) for i in range(F.shape[1])], 1)
    nrm = np.linalg.norm(Fs, axis=1, keepdims=True) + 1e-9
    SSM = (Fs / nrm) @ (Fs / nrm).T
    K = 8
    kern = np.zeros((2 * K, 2 * K))
    kern[:K, :K] = 1; kern[K:, K:] = 1; kern[:K, K:] = -1; kern[K:, :K] = -1
    g = signal.windows.gaussian(2 * K, K * 0.6)
    kern *= np.outer(g, g)
    nov = np.zeros(nb)
    for i in range(K, nb - K):
        nov[i] = (SSM[i - K:i + K, i - K:i + K] * kern).sum()
    nov = np.maximum(nov, 0) / max(nov.max(), 1e-9)
    pk, _ = signal.find_peaks(nov, height=0.18, distance=6, prominence=0.08)
    cuts = set(int(p) for p in pk)
    d = np.array([r["db"] for r in rows])
    step = lambda i: abs(d[i:i + 4].mean() - d[i - 4:i].mean())
    for i in range(4, nb - 4):                    # a 5 dB step is a cut too, at its sharpest bar
        if step(i) >= 5.0 and all(abs(i - c) > 3 for c in cuts) and (i + 5 > nb or step(i) >= step(i + 1)):
            cuts.add(i)
    merged = []
    for c in sorted(c for c in cuts if 3 <= c <= nb - 3):
        if not merged or c - merged[-1] >= 4:
            merged.append(c)
    edges = [0] + merged + [nb]
    dmin, dmax = np.percentile(d, 5), np.percentile(d, 97)
    span = max(dmax - dmin, 6.0)
    parts = []
    for a, z in zip(edges[:-1], edges[1:]):
        sd = d[a:z]
        slope = float(np.polyfit(np.arange(len(sd)), sd, 1)[0]) if len(sd) > 2 else 0.0
        parts.append({"start_bar": b0 + a, "end_bar": b0 + z,
                      "energy": round(float(np.clip((sd.mean() - set_min) / max(set_max - set_min, 6.0), 0, 1)), 2),
                      "_e": float(np.clip((sd.mean() - dmin) / span, 0, 1)), "_slope": slope, "_db": float(sd.mean())})
    for i, p in enumerate(parts):
        e, sl = p.pop("_e"), p.pop("_slope")
        quiet = p.pop("_db") < noise_floor + 3
        prev = parts[i - 1].get("_e_was") if i else None
        p["_e_was"] = e
        if quiet:
            lab = "silence"
        elif e < 0.3:
            lab = "intro" if i == 0 else ("outro" if i == len(parts) - 1 else "break")
        elif sl > 0.25 and e < 0.85:
            lab = "build"
        elif e >= 0.72:
            lab = "peak"
        elif sl < -0.25:
            lab = "fall"
        else:
            lab = "groove"
        p["label"] = lab
        if prev is not None and e - prev >= 0.3 and e >= 0.6:
            p["drop"] = True
    for p in parts:
        p.pop("_e_was", None)
    return parts


NAMES = {"intro": "Intro", "build": "Build", "peak": "Peak", "groove": "Groove", "break": "Break",
         "fall": "Fall", "outro": "Outro", "silence": "Silence"}


def marks_of(song_name, parts):
    """Locator names for a song's parts, numbered per kind ("Build 1", "Drop 1").
    A part of the same kind as the one before is a minor mark: the timeline
    snaps to it, but it isn't worth a locator. The first part starts with the
    song itself: Live can't hold two locators on one bar, so it stays "Start"."""
    count, out, prev = {}, [], None
    for i, p in enumerate(parts):
        kind = "drop" if p.get("drop") else p["label"]
        base = "Drop" if kind == "drop" else NAMES[kind]
        minor = kind == prev
        prev = kind
        if not minor:
            count[base] = count.get(base, 0) + 1
        if i == 0:
            continue
        m = {"bar": p["start_bar"], "song": song_name, "kind": kind}
        if minor:
            m["minor"] = True
        else:
            m["name"] = f"{base} {count[base]}" if base not in ("Intro", "Outro") else base
        out.append(m)
    return out


def main(argv):
    show_dir = showfolder.root()
    show = json.load(open(os.path.join(show_dir, "show.json")))
    try:
        audio = json.load(open(os.path.join(show_dir, "cues.json"))).get("audio") or {}
    except (OSError, ValueError):
        audio = {}
    src = argv[0] if argv else os.path.join(show_dir, "audio", audio.get("file") or "")
    if not os.path.isfile(src):
        sys.exit(f"no bounce to listen to: {src} (pick one in the timeline, or pass a path)")
    offset = float(audio.get("offset_seconds") or 0) if not argv else 0.0
    tempo = float(show["tempo"])
    bpb = int(show.get("beats_per_bar", 4))
    bar_sec = 60.0 / tempo * bpb
    total = int(show["total_bars"])

    print(f"listening to {os.path.basename(src)} …", flush=True)
    x = decode(src)
    print(f"  {len(x) / SR:.0f} s; bar 1 at {offset:g} s; {tempo:g} bpm", flush=True)
    F = frame_features(x)
    n_frames = len(F["tot"])
    fl = F["flux"]
    loc = signal.medfilt(fl, 2 * int(FPS * 0.5) + 1)
    pk, _ = signal.find_peaks(fl - loc, height=np.percentile(fl - loc, 85), distance=int(FPS * 0.08))
    onset = np.zeros(n_frames); onset[pk] = 1

    def frames(b):
        a = int(round((offset + (b - 1) * bar_sec) * FPS)); z = int(round((offset + b * bar_sec) * FPS))
        return slice(max(0, a), min(n_frames, z))

    rows = []
    for b in range(1, total + 1):
        s = frames(b)
        if s.stop <= s.start:
            rows.append(None)
            continue
        rows.append({"db": float(db(F["tot"][s].mean() / N_FFT)), "sub": float(db(F["sub"][s].mean() / N_FFT)),
                     "hi": float(db(F["hi"][s].mean() / N_FFT)), "flux": float(fl[s].mean()),
                     "onsets": int(onset[s].sum())})
    have = [r for r in rows if r]
    all_db = np.array([r["db"] for r in have])
    noise_floor = float(np.percentile(all_db, 2))
    loud = all_db[all_db > noise_floor + 6]
    set_min, set_max = float(np.percentile(loud, 5)), float(np.percentile(loud, 97))

    def scale(v, lo, hi):
        return round(float(np.clip((v - lo) / max(hi - lo, 1e-6), 0, 1)), 3)
    subs = np.array([r["sub"] - r["db"] for r in have]); his = np.array([r["hi"] - r["db"] for r in have])
    s_lo, s_hi = np.percentile(subs, 5), np.percentile(subs, 95)
    h_lo, h_hi = np.percentile(his, 5), np.percentile(his, 95)
    energy = [scale(r["db"], set_min, set_max) if r else 0 for r in rows]
    sub = [scale(r["sub"] - r["db"], s_lo, s_hi) if r and r["db"] > noise_floor + 6 else 0 for r in rows]
    hi = [scale(r["hi"] - r["db"], h_lo, h_hi) if r and r["db"] > noise_floor + 6 else 0 for r in rows]

    songs, marks = [], []
    for song in show["songs"]:
        b0, n = int(song["sections"][0]["bar"]), int(round(song["bars"]))
        part_rows = [rows[b - 1] for b in range(b0, b0 + n) if b - 1 < len(rows) and rows[b - 1]]
        a = int((offset + (b0 - 1) * bar_sec) * FPS); z = min(n_frames, int((offset + (b0 - 1 + n) * bar_sec) * FPS))
        bpm = song_tempo(fl, a, z, (song.get("info") or {}).get("bpm"))
        parts = parts_of(part_rows, b0, noise_floor, set_min, set_max)
        songs.append({"name": song["name"], "start_bar": b0, "bars": n, "measured_bpm": bpm, "parts": parts})
        marks += marks_of(song["name"], parts)
        print(f"  {song['name']:<20} {str(bpm):>6} bpm  " + " ".join(
            f"{p['label']}{'!' if p.get('drop') else ''}@{p['start_bar']}" for p in parts), flush=True)

    out = {"made": datetime.datetime.now().isoformat(timespec="seconds"), "audio": os.path.basename(src),
           "offset_seconds": offset, "tempo": tempo, "total_bars": total,
           "energy": energy, "sub": sub, "hi": hi, "songs": songs, "marks": marks}
    dest = os.path.join(show_dir, "analysis.json")
    tmp = dest + ".tmp"
    json.dump(out, open(tmp, "w"), separators=(",", ":"))
    os.replace(tmp, dest)
    print(f"wrote {dest}: {len(marks)} marks in {len(songs)} songs")


if __name__ == "__main__":
    main(sys.argv[1:])
