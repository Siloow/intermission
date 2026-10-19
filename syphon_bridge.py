# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = ["syphon-python", "numpy"]
# ///
"""Syphon -> Blender bridge for the venue previz.

    uv run syphon_bridge.py --list          # show Syphon servers
    uv run syphon_bridge.py                 # Arena; without Arena, TouchDesigner's own output
    uv run syphon_bridge.py Resolume        # match by name or app name
    uv run syphon_bridge.py --demo          # moving test pattern, no Syphon needed

Blender's Python (3.13) has no syphon-python build, so this runs as its own
process under uv (Python 3.12) and hands frames over through a memory-mapped
file, .live/screen.rgba next to this script:

    16-byte header  b"VSCR", width, height, frame counter (uint32 LE)
    width*height*4  RGBA8, rows bottom-up (Blender's order)

venue_live.py inside Blender polls that file. Frames are scaled to --size
(default 960x540 at 30 fps): the previz needs to show what's on the screen, not
full res, and every pixel costs time in Blender's image upload.

Without Arena, Library clips on the timeline (a Base or Overlay cue) would not
reach the previz at all: the timeline says which one is on top at the playhead
(.live/preview.json "screen": name, time in the clip, fade level), and the
bridge plays it from the show folder's library/ with ffmpeg, over
TouchDesigner's picture (or on its own when nothing is on Syphon). Arena plays
its own clips, so with Arena on Syphon this stays out of the way.
"""
import argparse, json, math, os, struct, subprocess, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, ".live", "screen.rgba")
PREVIEW = os.path.join(HERE, ".live", "preview.json")
HEADER = struct.Struct("<4sIII")
BAND = 120          # rows under the picture that only the lights read (band.py)


class Sink:
    def __init__(self, w, h):
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        self.w, self.h, self.frame = w, h, 0
        self.mm = np.memmap(OUT, np.uint8, "w+", shape=HEADER.size + w * h * 4)
        self.px = self.mm[HEADER.size:].reshape(h, w, 4)
        self.mm[:HEADER.size] = np.frombuffer(HEADER.pack(b"VSCR", w, h, 0), np.uint8)
        self._ys = self._xs = None
        self._src = None
        self.base = np.zeros((h, w, 3), np.uint8)    # the last Syphon frame, top row first
        self.clip = None                              # a ScreenClip, or None
        self.written = 0.0
        self.had_clip = False

    def write_topdown(self, img, bgra=False):
        """img: (H, W, 4) uint8, top row first (Metal / Syphon order)."""
        sh, sw = img.shape[:2]
        if (sh - BAND) * 16 == sw * 9:
            # 16:9 plus the light band under it (1920x1200): the band isn't projected
            img, sh = img[:sh - BAND], sh - BAND
        if self._src != (sh, sw):
            self._src = (sh, sw)
            # nearest-neighbour index maps, flipped vertically for Blender
            self._ys = ((np.arange(self.h)[::-1] + 0.5) * sh / self.h).astype(np.intp)
            self._xs = ((np.arange(self.w) + 0.5) * sw / self.w).astype(np.intp)
        small = img[self._ys[:, None], self._xs[None, :]]
        self.base = small[::-1, :, 2::-1] if bgra else small[::-1, :, :3]
        self.show()

    def show(self, clip_only=False):
        """Write the last Syphon frame, with the timeline's Library clip over it.
        clip_only: only while a clip is on (and once more as it goes)."""
        out = self.base
        got = self.clip.frame() if self.clip else None
        if clip_only and got is None and not self.had_clip:
            return
        self.had_clip = got is not None
        if got is not None:
            img, level = got
            out = img if level >= 0.999 else \
                (out.astype(np.float32) * (1 - level) + img.astype(np.float32) * level).astype(np.uint8)
        self.px[..., :3] = out[::-1]                  # bottom row first, for Blender
        self.px[..., 3] = 255
        self.written = time.monotonic()
        self.frame = (self.frame + 1) & 0xFFFFFFFF
        # counter last, so the reader sees a new number only after the pixels
        self.mm[:HEADER.size] = np.frombuffer(HEADER.pack(b"VSCR", self.w, self.h, self.frame), np.uint8)


class ScreenClip:
    """The Library clip the timeline has on screen (preview.json "screen"), played
    with ffmpeg at the sink's size. frame() -> (top-down RGB, level) or None."""
    FRESH = 5.0          # seconds the timeline's word holds (it repeats while a clip is on)

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.mtime = 0.0
        self.want = None             # {"name", "t", "level", "playing", "at"}
        self.proc = None
        self.key = None              # (file, start time) the decoder runs from
        self.fps = 30.0
        self.n = 0                   # frames read since start
        self.img = None
        self.lib_mtime, self.lib = 0.0, {}
        self.show = None

    def _read(self):
        try:
            m = os.path.getmtime(PREVIEW)
        except OSError:
            self.want = None
            return
        if m != self.mtime:
            self.mtime = m
            try:
                p = json.load(open(PREVIEW))
                s = p.get("screen")
                self.want = dict(s, at=float(p.get("t") or 0)) if isinstance(s, dict) and s.get("name") else None
            except (ValueError, OSError, TypeError):
                pass

    def _clip(self, name):
        """The clip's file and length, from the show folder's library.json."""
        if self.show is None:
            sys.path.insert(0, HERE)
            try:
                import showfolder
                self.show = showfolder.root()
            except Exception:
                self.show = ""
        path = os.path.join(self.show, "library.json")
        try:
            m = os.path.getmtime(path)
            if m != self.lib_mtime:
                self.lib_mtime = m
                self.lib = {c["name"]: c for c in json.load(open(path)).get("clips", [])}
        except (OSError, ValueError):
            return None
        c = self.lib.get(name)
        if not c or not os.path.exists(os.path.join(self.show, c["file"])):
            return None
        return os.path.join(self.show, c["file"]), float(c.get("seconds") or 0), float(c.get("fps") or 30)

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
        self.proc, self.key, self.img = None, None, None

    def _start(self, path, t, fps):
        self.stop()
        self.fps, self.n, self.key = fps, 0, (path, t)
        self.proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-an",
             "-vf", f"scale={self.w}:{self.h}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def _next(self):
        size = self.w * self.h * 3
        buf = self.proc.stdout.read(size) if self.proc else b""
        if len(buf) < size:          # the clip's end: start again from its top
            return False
        self.img = np.frombuffer(buf, np.uint8).reshape(self.h, self.w, 3)
        self.n += 1
        return True

    def frame(self):
        self._read()
        w = self.want
        if not w or time.time() - w["at"] > self.FRESH:
            self.stop()
            return None
        found = self._clip(w["name"])
        if not found:
            self.stop()
            return None
        path, dur, fps = found
        t = float(w.get("t") or 0) + (max(0.0, time.time() - w["at"]) if w.get("playing") else 0.0)
        if dur:
            t %= dur
        # where the decoder is: its start plus the frames read (the frame shown is n-1)
        here = None if not self.key or self.key[0] != path else self.key[1] + max(self.n - 1, 0) / self.fps
        if here is None or t < here - 0.5 / self.fps or t > here + 0.5:
            self._start(path, t, fps)
            here = t - 1 / fps
        while self.img is None or here + 1 / self.fps <= t + 0.5 / self.fps:
            if not self._next():
                self._start(path, 0.0 if dur and t > dur - 0.5 else t, fps)
                if not self._next():
                    self.stop()
                    return None
            here = self.key[1] + (self.n - 1) / self.fps
        return self.img, max(0.0, min(1.0, float(w.get("level", 1))))


def demo(sink, fps=30):
    """Moving bands + a sweeping bar: enough to see motion and colour on the screen."""
    h, w = 540, 960
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    print(f"[bridge] demo pattern -> {OUT}  (ctrl-c to stop)")
    t0 = time.monotonic()
    while True:
        t = time.monotonic() - t0
        img = np.empty((h, w, 4), np.uint8)
        ph = x / w * 6.283 + t
        img[..., 0] = (127 + 127 * np.sin(ph)).astype(np.uint8)
        img[..., 1] = (127 + 127 * np.sin(ph + 2.1 + y / h * 3)).astype(np.uint8)
        img[..., 2] = (127 + 127 * np.sin(ph + 4.2)).astype(np.uint8)
        bar = int((t * 0.25 % 1.0) * w)
        img[:, max(0, bar - 12):bar + 12, :3] = 255
        img[: h // 12, : int(w * (0.5 + 0.5 * math.sin(t))), :3] = 255  # "top" marker
        sink.write_topdown(img)
        time.sleep(1 / fps)


def list_servers(directory):
    """directory.servers from syphon-python 0.1.1 raises KeyError for any server
    that publishes no icon, so read the raw descriptions ourselves."""
    from syphon.server_directory import SyphonServerDescription
    directory.update_run_loop()
    raw = directory._syphonServerDirectoryObjC.sharedDirectory().servers()
    return [SyphonServerDescription(str(s.get("SyphonServerDescriptionUUIDKey")),
                                    str(s.get("SyphonServerDescriptionNameKey") or ""),
                                    str(s.get("SyphonServerDescriptionAppNameKey") or ""),
                                    s.get("SyphonServerDescriptionIconKey"), s)
            for s in raw]


# Without a name to look for: Arena, which is what the room's screen shows. With
# Arena closed (a test with TouchDesigner and the previz only), TouchDesigner's
# own output (the liveset's Syphon "liveset"), until Arena comes back.
FALLBACK = ("liveset", "TouchDesigner")


def pick_server(directory, query):
    servers = list_servers(directory)
    if not servers:
        return None, servers
    match = lambda q: next((s for s in servers if q.lower() in s.name.lower() or q.lower() in s.app_name.lower()), None)
    if query is not None:
        return match(query), servers
    found = match("Arena")
    for q in FALLBACK:
        found = found or match(q)
    return found, servers


def idle(sink, fps):
    """No Syphon server: the timeline's Library clip on its own, else wait."""
    sink.show(clip_only=True)
    time.sleep(1 / fps)


def is_arena(desc):
    return desc is not None and ("arena" in desc.name.lower() or "arena" in desc.app_name.lower())


def run_syphon(sink, query, fps_cap, bottom_up=True):
    """bottom_up: the frames syphon-python's Metal client hands over from Arena 7.19
    are bottom row first (measured 2026-10-06 with a top-white test card: the
    white came out at the end). They are turned top row first here, which
    write_topdown expects; before this the previz showed Resolume upside down."""
    import Metal
    from syphon import SyphonMetalClient, SyphonServerDirectory
    from syphon.utils.raw import copy_mtl_texture_to_bytes

    directory = SyphonServerDirectory()
    directory.run_loop_interval = 0.2
    client, desc, last_report, frames = None, None, time.monotonic(), 0
    last_look, said = 0.0, False
    clip = ScreenClip(sink.w, sink.h)
    while True:
        # on the fallback, keep an eye out for Arena: it is what the room shows
        if client is not None and query is None and not is_arena(desc) and time.monotonic() - last_look > 2:
            last_look = time.monotonic()
            better, _ = pick_server(directory, None)
            if is_arena(better):
                print(f"[bridge] Arena is back: switching from '{desc.app_name} - {desc.name}'")
                client.stop()
                client = None
        if client is None or not client.is_valid:
            if client is not None:
                print(f"[bridge] lost '{desc.app_name} - {desc.name}', searching again")
                client = None
            if time.monotonic() - last_look < 2 and desc is None:
                idle(sink, fps_cap)
                continue
            last_look = time.monotonic()
            desc, servers = pick_server(directory, query)
            sink.clip = None if is_arena(desc) else clip
            if desc is None:
                if not said:
                    names = ", ".join(f"'{s.app_name} - {s.name}'" for s in servers) or "none"
                    print(f"[bridge] no server matching '{query or 'Arena or TouchDesigner'}' (have: {names}); "
                          "retrying (the timeline's Library clips still show)")
                    said = True
                sink.base[:] = 0
                idle(sink, fps_cap)
                continue
            said = False
            client = SyphonMetalClient(desc)
            print(f"[bridge] receiving '{desc.app_name} - {desc.name}' -> {OUT}")

        if client.has_new_frame:
            tex = client.new_frame_image
            data = copy_mtl_texture_to_bytes(tex)
            img = np.frombuffer(data, np.uint8).reshape(tex.height(), tex.width(), 4)
            if bottom_up:
                img = img[::-1]
            sink.write_topdown(img, bgra=tex.pixelFormat() == Metal.MTLPixelFormatBGRA8Unorm)
            frames += 1
            time.sleep(1 / fps_cap)
        elif sink.clip and time.monotonic() - sink.written > 1 / fps_cap:
            sink.show(clip_only=True)    # TD still (or slow): the clip keeps moving
            sink.written = time.monotonic()
        else:
            time.sleep(0.002)

        now = time.monotonic()
        if now - last_report > 5:
            print(f"[bridge] {frames / (now - last_report):.1f} fps")
            frames, last_report = 0, now


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("server", nargs="?", help="Syphon server name or app name to match "
                                              "(default: Arena, else TouchDesigner's liveset)")
    ap.add_argument("--list", action="store_true", help="list Syphon servers and exit")
    ap.add_argument("--demo", action="store_true", help="send a test pattern instead of Syphon")
    ap.add_argument("--size", default="960x540", help="frame size handed to Blender, WxH")
    ap.add_argument("--fps", type=float, default=30, help="max frames per second to Blender")
    ap.add_argument("--upright", action="store_true",
                    help="the server's frames already arrive top row first (don't turn them)")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    if a.list:
        from syphon import SyphonServerDirectory
        directory = SyphonServerDirectory()
        directory.run_loop_interval = 0.5
        for _ in range(4):               # servers answer discovery asynchronously
            servers = list_servers(directory)
        for s in servers:
            print(f"  app='{s.app_name}'  name='{s.name}'")
        if not servers:
            print("  (no Syphon servers - is Resolume's Syphon output on?)")
        return

    w, h = (int(v) for v in a.size.lower().split("x"))
    sink = Sink(w, h)
    try:
        demo(sink) if a.demo else run_syphon(sink, a.server, a.fps, bottom_up=not a.upright)
    except KeyboardInterrupt:
        print("\n[bridge] stopped")


if __name__ == "__main__":
    main()
