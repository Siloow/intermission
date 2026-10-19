# /// script
# requires-python = ">=3.10"
# dependencies = ["reportlab"]
# ///
"""The light plan as a PDF, from rig.json: where every fixture goes, how the DMX
and the power run to it, and how much cable that takes.

    uv run light_plan.py                       # -> <show>/Light plan.pdf
    uv run light_plan.py --out plan.pdf

Pages: the plot (top view, DMX lines and power runs drawn in), the fixture
schedule, the DMX lines with every cable, the power circuits with their load,
and a pick list of everything to bring, with the assumptions to check on site.

Cable lengths follow the floor: along the stage strip, down the step, along the
side aisle and up the stairs, plus slack at both ends, rounded up to the next
stock length. The positions are the floor plan's (rig.json); the room is the
previz's (build_venue.py numbers), so re-measure before you cut anything.
"""
import argparse, datetime, json, math, os, sys
from collections import Counter

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import showfolder  # noqa: E402

# ------------------------------------------------------------------ the room --
# The previz room (build_venue.py): origin = the floor where the performer sits.
SCREEN_Y = -1.8
STAGE_FRONT_Y = 1.2           # the carpeted strip ends here; one step (0.35 m) down to the seats
STAGE_STEP = 0.35
FIRST_ROW_Y, ROW_PITCH, ROW_RISE = 2.2, 0.95, 0.18
ROOM_W, BACK_Y = 15.0, 18.2
AISLE_X = 6.75                # the side aisles with the stairs, between the seats and the walls
SEAT_HALF = 6.0

# ------------------------------------------------------- what plugs in where --
# ASSUMPTIONS, printed in the PDF: check them on site.
NODE = {"name": "Art-Net node", "x": 0.18, "y": -1.6, "z": 0.0}      # by the performer, at the screen wall
WOLF = {"name": "Wolfmix", "x": -5.7, "y": 9.45, "z": 0.0}           # row 8, the audience-left end by the aisle
POWER = {"name": "Mains", "x": -0.18, "y": -1.6, "z": 0.0}            # a 230 V / 16 A point at the screen wall
SLACK = 1.0                   # m per cable: 0.5 at each end for the drop and the loop
STOCK = [1, 2, 3, 5, 10, 15, 20, 25, 30]
CIRCUIT_A = 16 * 230          # W on one 16 A circuit
DERATE = 0.8                  # keep a circuit below 80 %

# Line order: physical daisy chains, out from the node. Universe 1 reaches both
# lines through a 2-way DMX splitter (or a 2-port node), so either side can fail
# alone. The Wolfmix's key lights are their own line.
DMX_LINES = [
    ("DMX A", "universe 1, audience left", NODE,
     ["PAR_02", "PAR_01", "BAR_02", "BAR_01", "PAR_06", "PAR_05", "PAR_09", "PAR_10"]),
    ("DMX B", "universe 1, audience right", NODE,
     ["PAR_03", "PAR_04", "BAR_03", "BAR_04", "PAR_07", "PAR_08", "PAR_11", "PAR_12"]),
    ("DMX W", "Wolfmix, its own line", WOLF,
     ["PAR_13", "PAR_14", "PAR_15", "PAR_16"]),
]
# Power: each circuit is a powerCON daisy chain (link out to the next fixture's in).
POWER_RUNS = [
    ("Power 1", "audience left", POWER,
     ["PAR_02", "PAR_01", "BAR_02", "BAR_01", "PAR_06", "PAR_05", "PAR_09", "PAR_10"]),
    ("Power 2", "audience right", POWER,
     ["PAR_03", "PAR_04", "BAR_03", "BAR_04", "PAR_07", "PAR_08", "PAR_11", "PAR_12"]),
    ("Power 3", "key lights", POWER,
     ["PAR_13", "PAR_14", "PAR_15", "PAR_16"]),
]
LINE_COLOURS = {"DMX A": colors.HexColor("#1f77b4"), "DMX B": colors.HexColor("#d62728"),
                "DMX W": colors.HexColor("#9467bd")}
POWER_COLOURS = {"Power 1": colors.HexColor("#ff9f1c"), "Power 2": colors.HexColor("#2a9d8f"),
                 "Power 3": colors.HexColor("#8d6e63")}


def floor_z(x, y):
    """The floor under a point: the stage strip, the seating floor, a stair step."""
    if y <= STAGE_FRONT_Y:
        return 0.0
    if y < FIRST_ROW_Y:
        return -STAGE_STEP
    row = int((y - FIRST_ROW_Y) // ROW_PITCH)
    return -STAGE_STEP + row * ROW_RISE


def route(a, b):
    """Waypoints along the floor from a to b: straight across the stage strip; from
    the stage to the seats, along the side wall and up the aisle stairs."""
    pts = [(a["x"], a["y"])]
    up_a, up_b = a["y"] > STAGE_FRONT_Y, b["y"] > STAGE_FRONT_Y
    if up_a != up_b:
        lo, hi = (a, b) if not up_a else (b, a)
        side = math.copysign(AISLE_X + 0.4, hi["x"])     # tight along the wall, outside the walkway
        mid = [(side, lo["y"]), (side, hi["y"])]
        pts += mid if not up_a else mid[::-1]
    elif up_a and up_b and abs(a["x"] - b["x"]) > 1:
        side = math.copysign(AISLE_X + 0.4, a["x"])
        pts += [(side, a["y"]), (side, b["y"])]
    pts.append((b["x"], b["y"]))
    return pts


def run_length(a, b):
    pts = route(a, b)
    flat = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
    climb = abs(floor_z(b["x"], b["y"]) - floor_z(a["x"], a["y"]))
    # bends are rarely straight lines on site: +10 %, then the drops and loops
    return flat * 1.1 + climb * 1.2 + SLACK, pts


def stock(m):
    return next((s for s in STOCK if s >= m), math.ceil(m / 5) * 5)


def build(rig):
    fx = {f["name"]: f for f in rig["fixtures"]}
    prof = json.load(open(os.path.join(HERE, "fixtures.json")))["profiles"]
    watts = {n: prof.get(f.get("profile"), {}).get("watts", 70) for n, f in fx.items()}
    lines, circuits = [], []
    for name, what, src, chain in DMX_LINES:
        hops, prev = [], src
        for n in chain:
            L, pts = run_length(prev, fx[n])
            hops.append({"from": prev["name"], "to": n, "m": L, "stock": stock(L), "pts": pts})
            prev = fx[n]
        lines.append({"name": name, "what": what, "hops": hops, "end": chain[-1]})
    for name, what, src, chain in POWER_RUNS:
        hops, prev = [], src
        for n in chain:
            L, pts = run_length(prev, fx[n])
            hops.append({"from": prev["name"], "to": n, "m": L, "stock": stock(L), "pts": pts})
            prev = fx[n]
        load = sum(watts[n] for n in chain)
        circuits.append({"name": name, "what": what, "hops": hops, "load": load,
                         "amps": load / 230, "fixtures": chain})
    return fx, watts, lines, circuits


# --------------------------------------------------------------------- pages --
W, H = landscape(A4)
M = 14 * mm
INK, MUTED, LINE, PAPER = (colors.HexColor(c) for c in ("#1b1b1b", "#6b6b6b", "#d9d6cf", "#ffffff"))


class Doc:
    def __init__(self, path, title):
        self.c = canvas.Canvas(path, pagesize=(W, H))
        self.c.setTitle(title)
        self.c.setAuthor("Intermission")
        self.page = 0
        self.title = title

    def header(self, heading, sub=""):
        c = self.c
        self.page += 1
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(M, H - M - 4 * mm, heading)
        c.setFont("Helvetica", 9)
        c.setFillColor(MUTED)
        if sub:
            c.drawString(M, H - M - 10 * mm, sub)
        c.drawRightString(W - M, H - M - 4 * mm, f"{self.title}  ·  page {self.page}")
        c.setStrokeColor(LINE)
        c.line(M, H - M - 13 * mm, W - M, H - M - 13 * mm)

    def table(self, x, y, cols, rows, size=8, lead=4.6 * mm, bold_first=False):
        c = self.c
        c.setFont("Helvetica-Bold", size)
        c.setFillColor(INK)
        cx = x
        for title, w, *al in cols:
            if al and al[0] == "r":
                c.drawRightString(cx + w - 2 * mm, y, title)
            else:
                c.drawString(cx, y, title)
            cx += w
        y -= 2 * mm
        c.setStrokeColor(LINE)
        c.line(x, y, x + sum(w for _, w, *_ in cols), y)
        y -= lead - 1 * mm
        for r in rows:
            cx = x
            for i, ((_, w, *al), v) in enumerate(zip(cols, r)):
                c.setFont("Helvetica-Bold" if (bold_first and i == 0) else "Helvetica", size)
                c.setFillColor(INK)
                if al and al[0] == "r":
                    c.drawRightString(cx + w - 2 * mm, y, str(v))
                else:
                    c.drawString(cx, y, str(v))
                cx += w
            y -= lead
        return y

    def para(self, x, y, text, width, size=8.5, lead=4.4 * mm, colour=INK, bold=False):
        c = self.c
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.setFillColor(colour)
        for block in text.split("\n"):
            words, line = block.split(), ""
            for w in words:
                t = (line + " " + w).strip()
                if c.stringWidth(t, "Helvetica-Bold" if bold else "Helvetica", size) > width:
                    c.drawString(x, y, line)
                    y -= lead
                    line = w
                else:
                    line = t
            c.drawString(x, y, line)
            y -= lead
        return y


def plot(doc, rig, fx, lines, circuits, detail=False, near=False):
    """The top view. detail=True: the stage strip alone, at about twice the scale,
    with every cable's length; the overview labels only the runs out into the hall."""
    c = doc.c
    fs = 1.0                                       # text and marker scale
    if near:
        detail, fs = True, 1.45
        doc.header("Plot · around you",
                   "The fixtures by the performer, big: each cable's run in metres (boxed; power follows the DMX "
                   "unless it has its own box). Solid: DMX, dashed: power, @: DMX start address.")
        box_l, box_r, box_b, box_t = M, W - M, M + 10 * mm, H - M - 22 * mm
        ymin, ymax, xmin, xmax = -2.0, 1.6, -2.7, 2.7
    elif detail:
        doc.header("Plot · the stage, close up",
                   "Every cable on the stage with its run in metres (boxed; power follows the DMX unless it has its "
                   "own box). Solid: DMX, dashed: power, @: DMX start address. Legend on page 1.")
        box_l, box_r, box_b, box_t = M, W - M, M + 4 * mm, H - M - 20 * mm
        ymin, ymax, xmin, xmax = -2.25, 1.75, -7.8, 7.8
    else:
        doc.header("Plot · top view",
                   "Screen at the top, audience at the bottom. Solid: DMX, dashed: power, @: DMX start address. "
                   "Boxed: runs into the hall in metres; the stage runs are on pages 2 and 3.")
        box_l, box_r, box_b, box_t = M, W - M - 62 * mm, M + 6 * mm, H - M - 18 * mm
        ymin, ymax, xmin, xmax = -2.4, 11.6, -8.0, 8.0
    s = min((box_r - box_l) / (xmax - xmin), (box_t - box_b) / (ymax - ymin))
    ox = box_l + ((box_r - box_l) - s * (xmax - xmin)) / 2 - xmin * s
    P = lambda x, y: (ox + x * s, box_t - (y - ymin) * s)
    c.saveState()
    if detail:                                     # the close-up shows only the stage strip
        clip = c.beginPath()
        a, b = P(xmin, ymin), P(xmax, ymax)
        clip.rect(a[0], b[1], b[0] - a[0], a[1] - b[1])
        c.clipPath(clip, stroke=0, fill=0)
    taken = []                                     # boxes of text already on the page: (x0, y0, x1, y1)

    # room
    c.setLineWidth(0.6)
    c.setStrokeColor(colors.HexColor("#9a958b"))
    c.setFillColor(colors.HexColor("#f4f2ed"))
    x0, y0 = P(-ROOM_W / 2, SCREEN_Y)
    x1, y1 = P(ROOM_W / 2, ymax)
    c.rect(x0, y1, x1 - x0, y0 - y1, fill=1, stroke=1)
    # stage strip
    c.setFillColor(colors.HexColor("#e6e1d6"))
    a, b = P(-ROOM_W / 2, SCREEN_Y), P(ROOM_W / 2, STAGE_FRONT_Y)
    c.rect(a[0], b[1], b[0] - a[0], a[1] - b[1], fill=1, stroke=0)
    # screen
    c.setStrokeColor(INK)
    c.setLineWidth(3)
    c.line(*P(-5.75, SCREEN_Y + 0.05), *P(5.75, SCREEN_Y + 0.05))
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(INK)
    c.drawCentredString(P(0, SCREEN_Y)[0], P(0, SCREEN_Y)[1] + 2.2 * mm, "SCREEN 11.5 m")
    # seat rows and aisles
    c.setLineWidth(0.4)
    c.setStrokeColor(colors.HexColor("#c9c3b6"))
    y = FIRST_ROW_Y
    i = 0
    while y < ymax - 0.5:
        c.setFillColor(colors.HexColor("#dcd6c9"))
        p, q = P(-SEAT_HALF, y + 0.35), P(SEAT_HALF, y + 0.85)
        c.rect(p[0], q[1], q[0] - p[0], p[1] - q[1], fill=1, stroke=0)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 5.5)
        c.drawString(P(-SEAT_HALF, 0)[0] + 1.5 * mm, P(0, y + 0.55)[1] - 1.5, f"row {i + 1}")
        y += ROW_PITCH
        i += 1
    c.setFont("Helvetica", 6.5)
    c.setFillColor(MUTED)
    for sx in (-AISLE_X, AISLE_X):
        px, py = P(sx, FIRST_ROW_Y + 1.0)
        c.saveState(); c.translate(px, py); c.rotate(-90); c.drawString(0, -2, "stairs / aisle"); c.restoreState()
    c.drawCentredString(P(-3.2, STAGE_FRONT_Y)[0], P(0, STAGE_FRONT_Y)[1] - 3 * mm, "step down 0.35 m")
    if not detail:
        c.drawCentredString(P(0, ymax)[0], P(0, ymax)[1] + 2 * mm, "audience (the back rows are not shown)")

    # cables
    def draw_runs(items, palette, dash):
        for it in items:
            c.setStrokeColor(palette[it["name"]])
            c.setLineWidth(1.2 if not dash else 0.9)
            c.setDash(*dash) if dash else c.setDash()
            off = {"DMX A": -0.06, "DMX B": -0.06, "DMX W": 0, "Power 1": 0.08, "Power 2": 0.08, "Power 3": 0.1}[it["name"]]
            for h in it["hops"]:
                pts = [P(x + off, y + off) for x, y in h["pts"]]
                p = c.beginPath()
                p.moveTo(*pts[0])
                for q in pts[1:]:
                    p.lineTo(*q)
                c.drawPath(p, stroke=1, fill=0)
        c.setDash()
    draw_runs(circuits, POWER_COLOURS, (3, 2))
    draw_runs(lines, LINE_COLOURS, None)

    def length_labels():
        """Each cable's run in metres, on its longest straight stretch: DMX on one side of
        the line, power on the other, and power only where it doesn't follow the DMX."""
        dmx_hops = {(h["to"]): h["m"] for l in lines for h in l["hops"]}
        todo = [(h, LINE_COLOURS[l["name"]], 1) for l in lines for h in l["hops"]]
        todo += [(h, POWER_COLOURS[k["name"]], -1) for k in circuits for h in k["hops"]
                 if abs(dmx_hops.get(h["to"], -9) - h["m"]) > 0.25]
        c.setFont("Helvetica-Bold", 5.6 * fs)
        for h, col, side in todo:
            seg = max(zip(h["pts"], h["pts"][1:]), key=lambda ab: math.dist(*ab))
            if not detail and (seg[0][1] + seg[1][1]) / 2 < STAGE_FRONT_Y:
                continue                                   # a stage run: on the close-up
            (ax, ay), (bx, by) = P(*seg[0]), P(*seg[1])
            L = math.dist((ax, ay), (bx, by)) or 1
            nx, ny = -(by - ay) / L, (bx - ax) / L          # the line's normal
            if ny < 0 or (ny == 0 and nx < 0):
                nx, ny = -nx, -ny
            txt = f"{h['m']:.1f} m"
            w = c.stringWidth(txt, "Helvetica-Bold", 5.6 * fs) + 1.6 * mm * fs
            hgt = 3.2 * mm * fs

            def clash(mx, my):
                bx0, by0, bx1, by1 = mx - w / 2, my - hgt / 2, mx + w / 2, my + hgt / 2
                return sum(max(0, min(bx1, t[2]) - max(bx0, t[0])) * max(0, min(by1, t[3]) - max(by0, t[1]))
                           for t in taken)
            cands = [((ax + (bx - ax) * t) + nx * off * sd, (ay + (by - ay) * t) + ny * off * sd)
                     for t in (0.5, 0.35, 0.65, 0.22, 0.78) for off in (2.6 * mm * fs, 0.0) for sd in (side, -side)]
            mx, my = min(cands, key=lambda q: (clash(*q) > 0.5, clash(*q), cands.index(q)))
            taken.append((mx - w / 2, my - hgt / 2, mx + w / 2, my + hgt / 2))
            c.setFillColor(colors.white); c.setStrokeColor(col); c.setLineWidth(0.4)
            c.roundRect(mx - w / 2, my - hgt / 2, w, hgt, 0.8 * mm, fill=1, stroke=1)
            c.setFillColor(col)
            c.drawCentredString(mx, my - 0.65 * mm * fs, txt)

    # sources
    for src, col in ((NODE, LINE_COLOURS["DMX A"]), (WOLF, LINE_COLOURS["DMX W"]), (POWER, POWER_COLOURS["Power 1"])):
        px, py = P(src["x"], src["y"])
        c.setFillColor(col)
        c.rect(px - 2 * mm * fs, py - 1.5 * mm * fs, 4 * mm * fs, 3 * mm * fs, fill=1, stroke=0)
        taken.append((px - 2 * mm * fs, py - 1.5 * mm * fs, px + 2 * mm * fs, py + 1.5 * mm * fs))
    c.setFont("Helvetica", 6.5)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 6.5 * fs); c.setFillColor(colors.white)
    for src, ch in ((NODE, "N"), (POWER, "M")):
        px, py = P(src["x"], src["y"])
        c.drawCentredString(px, py - 2.2 * fs, ch)
    c.setFont("Helvetica", 6.5); c.setFillColor(INK)
    px, py = P(WOLF["x"], WOLF["y"])
    c.drawCentredString(px, py - 4.6 * mm, "Wolfmix")
    # performer
    px, py = P(0, 0)
    c.setStrokeColor(INK); c.setFillColor(colors.white); c.setLineWidth(0.8)
    c.circle(px, py, 2.6 * mm * fs, fill=1, stroke=1)
    c.setFont("Helvetica-Bold", 5.5 * fs); c.setFillColor(INK)
    c.drawCentredString(px, py - 2 * fs, "YOU")
    taken.append((px - 2.6 * mm * fs, py - 2.6 * mm * fs, px + 2.6 * mm * fs, py + 2.6 * mm * fs))

    # fixtures
    for f in fx.values():
        px, py = P(f["x"], f["y"])
        bar = f["name"].startswith("BAR")
        manual = f.get("control", "resolume") != "resolume"
        col = colors.HexColor("#7b5cc4") if manual else colors.HexColor("#222222")
        a = math.radians(f.get("aim_deg", 0))
        dx, dy = math.sin(a), -math.cos(a)            # page y points down the room
        c.setStrokeColor(col); c.setFillColor(col); c.setLineWidth(0.8)
        L = 5 * mm * fs
        c.line(px, py, px + dx * L, py + dy * L)
        if bar:
            c.rect(px - 0.5 * s, py - 1.2 * mm * fs, 1.0 * s, 2.4 * mm * fs, fill=1, stroke=0)
        else:
            c.circle(px, py, 1.7 * mm * fs, fill=1, stroke=0)
        addr = ("W" if manual else "") + str(f["address"])
        txt = f"{f['name'].replace('_', ' ')}  @{addr}" + (f"  z {f['z']:.2f}" if f["z"] > 0.3 else "")
        c.setFont("Helvetica-Bold", 6.3 * fs); c.setFillColor(INK)
        tw = c.stringWidth(txt, "Helvetica-Bold", 6.3 * fs)
        if bar:                                   # above the bar
            tx, ty, al = px, py + 2.6 * mm * fs, "c"
        elif f["y"] < -0.8:                       # by the bars: below, toward the middle
            tx, ty, al = px, py - 4.6 * mm * fs, "c"
        elif manual:                              # in front of the performer: below
            tx, ty, al = px, py - 5.0 * mm * fs, "c"
        else:                                     # out to the side
            tx, ty, al = px + (3 if f["x"] >= 0 else -3) * mm * fs, py + 2 * mm * fs, ("l" if f["x"] >= 0 else "r")
        {"c": c.drawCentredString, "l": c.drawString, "r": c.drawRightString}[al](tx, ty, txt)
        x0 = {"c": tx - tw / 2, "l": tx, "r": tx - tw}[al]
        taken.append((x0, ty - 0.6 * mm * fs, x0 + tw, ty + 2.4 * mm * fs))
        taken.append((px - 1.8 * mm * fs, py - 1.8 * mm * fs, px + 1.8 * mm * fs, py + 1.8 * mm * fs))

    length_labels()
    c.restoreState()

    # scale bar
    sx, sy = P(xmin + 0.3, ymax)
    c.setStrokeColor(INK); c.setLineWidth(1)
    c.line(sx, sy - 4 * mm, sx + 2 * s, sy - 4 * mm)
    c.setFont("Helvetica", 6.5); c.setFillColor(INK)
    c.drawString(sx, sy - 7 * mm, "2 m")
    if detail:
        c.showPage()
        return

    # legend
    lx, ly = W - M - 58 * mm, H - M - 24 * mm
    c.setFont("Helvetica-Bold", 9); c.setFillColor(INK)
    c.drawString(lx, ly, "Legend"); ly -= 6 * mm
    c.setFont("Helvetica", 8)
    for name, col in LINE_COLOURS.items():
        c.setStrokeColor(col); c.setLineWidth(1.4); c.line(lx, ly + 1, lx + 8 * mm, ly + 1)
        c.setFillColor(INK); c.drawString(lx + 10 * mm, ly - 1, next(f"{l['name']}: {l['what']}" for l in lines if l["name"] == name))
        ly -= 5 * mm
    for name, col in POWER_COLOURS.items():
        c.setStrokeColor(col); c.setLineWidth(1); c.setDash(3, 2); c.line(lx, ly + 1, lx + 8 * mm, ly + 1); c.setDash()
        k = next(x for x in circuits if x["name"] == name)
        c.setFillColor(INK); c.drawString(lx + 10 * mm, ly - 1, f"{name}: {k['what']}")
        ly -= 5 * mm
    ly -= 2 * mm
    c.setFillColor(colors.HexColor("#222222")); c.circle(lx + 2 * mm, ly + 1, 1.7 * mm, fill=1, stroke=0)
    c.setFillColor(INK); c.drawString(lx + 10 * mm, ly - 1, "par, Resolume (Art-Net)"); ly -= 5 * mm
    c.setFillColor(colors.HexColor("#7b5cc4")); c.circle(lx + 2 * mm, ly + 1, 1.7 * mm, fill=1, stroke=0)
    c.setFillColor(INK); c.drawString(lx + 10 * mm, ly - 1, "par, by hand on the Wolfmix"); ly -= 5 * mm
    c.setFillColor(colors.HexColor("#222222")); c.rect(lx, ly - 0.2 * mm, 5 * mm, 2.4 * mm, fill=1, stroke=0)
    c.setFillColor(INK); c.drawString(lx + 10 * mm, ly - 1, "LED bar on the floor"); ly -= 5 * mm
    for ch, col, what in (("M", POWER_COLOURS["Power 1"], "mains point (assumed)"),
                          ("N", LINE_COLOURS["DMX A"], "Art-Net node + DMX splitter")):
        c.setFillColor(col); c.rect(lx, ly - 1 * mm, 4 * mm, 3 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 6.5); c.drawCentredString(lx + 2 * mm, ly - 0.4 * mm, ch)
        c.setFillColor(INK); c.setFont("Helvetica", 8); c.drawString(lx + 10 * mm, ly - 1, what); ly -= 5 * mm
    ly -= 4 * mm
    n_par = sum(1 for f in fx.values() if not f["name"].startswith("BAR"))
    n_bar = len(fx) - n_par
    tot = {k["name"]: k["load"] for k in circuits}
    doc.para(lx, ly, f"{n_par} pars, {n_bar} bars.\nUniverse 1: {sum(1 for f in fx.values() if f.get('control','resolume')=='resolume')} fixtures, "
             f"channels 1–336.\nWolfmix line: 4 pars, 1–16.\nTotal load ~ {sum(tot.values())} W.", 56 * mm, size=8)
    c.showPage()


def schedule(doc, fx, watts, lines, circuits):
    doc.header("Fixture schedule", "Every fixture with its place (metres from the performer: +x audience right, +y toward the audience, z above the stage floor), "
               "its patch and where its cables come from.")
    roles = {f: "" for f in fx}
    line_of = {n: l["name"] for l in lines for n in [h["to"] for h in l["hops"]]}
    circ_of = {n: k["name"] for k in circuits for n in k["fixtures"]}
    cols = [("Fixture", 17 * mm), ("Type", 41 * mm), ("Role", 45 * mm), ("x", 13 * mm, "r"), ("y", 13 * mm, "r"),
            ("z", 12 * mm, "r"), ("aim°", 13 * mm, "r"), ("tilt°", 13 * mm, "r"), ("Control", 19 * mm),
            ("Address", 17 * mm), ("Mode", 12 * mm), ("W", 12 * mm, "r"), ("DMX", 16 * mm), ("Power", 16 * mm)]
    order = sorted(fx.values(), key=lambda f: (f.get("control", "resolume") != "resolume", f["name"]))
    rows = []
    for f in order:
        manual = f.get("control", "resolume") != "resolume"
        typ = "LED bar 12×RGBWA+UV" if f["name"].startswith("BAR") else "GM LED PAR RGBW 7×10 IP65"
        rows.append([f["name"], typ, f.get("note", ""), f"{f['x']:.2f}", f"{f['y']:.2f}", f"{f['z']:.2f}",
                     f"{f.get('aim_deg', 0):.0f}", f"{f.get('tilt_deg', 0):.0f}",
                     "Wolfmix" if manual else "Resolume", ("W " if manual else "U1 ") + str(f["address"]),
                     f.get("mode", ""), watts[f["name"]], line_of.get(f["name"], ""), circ_of.get(f["name"], "")])
    y = doc.table(M, H - M - 20 * mm, cols, rows, size=7.6, lead=5.0 * mm, bold_first=True)
    doc.para(M, y - 4 * mm,
             "Set every par to 4-channel mode (R, G, B, W) and every bar to 72 channels (12 segments × R G B W A UV). "
             "The Wolfmix pars sit on the Wolfmix's own DMX line, so their addresses (1, 5, 9, 13) don't clash with "
             "universe 1. aim° is the direction the beam leans in the plan (0 = toward the audience, + toward audience "
             "right); tilt° is above horizontal (90 = straight up).", W - 2 * M, size=8)
    doc.c.showPage()


def cables_page(doc, lines, circuits):
    c = doc.c
    doc.header("DMX and power runs", "Each cable, in the order you lay it. Lengths follow the floor (stage strip, step, side "
               "aisle, stairs) with +10 % and 1 m of slack, then the stock length to bring.")
    colw = (W - 2 * M - 10 * mm) / 2
    y0 = H - M - 22 * mm
    for i, group in enumerate((lines, circuits)):
        x = M + i * (colw + 10 * mm)
        y = y0
        for it in group:
            c.setFont("Helvetica-Bold", 9.5)
            col = (LINE_COLOURS if i == 0 else POWER_COLOURS)[it["name"]]
            c.setFillColor(col)
            c.rect(x, y - 0.5 * mm, 3 * mm, 3 * mm, fill=1, stroke=0)
            c.setFillColor(INK)
            extra = (f"   load {it['load']} W ~ {it['amps']:.1f} A of 16 A" if i else
                     f"   ends at {it['end']}: terminator")
            c.drawString(x + 5 * mm, y, it["name"] + " · " + it["what"])
            c.setFont("Helvetica", 7.5); c.setFillColor(MUTED)
            c.drawString(x + 5 * mm, y - 4 * mm, extra.strip())
            y -= 9 * mm
            rows = [[f"{k + 1}", h["from"].replace("_", " "), "-> " + h["to"].replace("_", " "),
                     f"{h['m']:.1f} m", f"{h['stock']} m"] for k, h in enumerate(it["hops"])]
            tot = sum(h["stock"] for h in it["hops"])
            rows.append(["", "", "total", f"{sum(h['m'] for h in it['hops']):.1f} m", f"{tot} m"])
            y = doc.table(x, y, [("#", 8 * mm), ("from", 34 * mm), ("to", 34 * mm), ("run", 20 * mm, "r"),
                                 ("bring", 20 * mm, "r")], rows, size=7.6, lead=4.3 * mm)
            y -= 5 * mm
    c.showPage()


def picklist(doc, fx, lines, circuits):
    c = doc.c
    doc.header("Pick list, and what to check on site")
    dmx = Counter(h["stock"] for l in lines for h in l["hops"])
    pwr = Counter(h["stock"] for k in circuits for h in k["hops"] if h["from"] != POWER["name"])
    feed = Counter(h["stock"] for k in circuits for h in k["hops"] if h["from"] == POWER["name"])
    rows = [[f"DMX cable {s} m", n] for s, n in sorted(dmx.items())]
    rows += [["DMX terminator (120 ohm)", len(lines)],
             ["2-way DMX splitter (or a 2-port Art-Net node), universe 1 on both", 1],
             ["Art-Net node (laptop to DMX), by the performer", 1],
             ["Ethernet cable laptop to node", 1]]
    rows += [[f"Mains cable {s} m, Schuko to powerCON (first fixture of a circuit)", n] for s, n in sorted(feed.items())]
    rows += [[f"powerCON link cable {s} m (fixture to fixture)", n] for s, n in sorted(pwr.items())]
    rows += [["Power strip for laptop and node; power for the Wolfmix at row 8", 1],
             ["Gaffer tape (black), cable mats / ramps for the stage step and any crossing", "lots"],
             ["Spare: 1 DMX 5 m, 1 DMX 10 m, 1 power link 3 m, 1 terminator", "–"]]
    y = doc.table(M, H - M - 22 * mm, [("Item", 120 * mm), ("Qty", 18 * mm, "r")], rows, size=8.4, lead=5.0 * mm)
    tot_dmx = sum(s * n for s, n in dmx.items())
    tot_pwr = sum(s * n for s, n in pwr.items()) + sum(s * n for s, n in feed.items())
    y = doc.para(M, y - 3 * mm, f"Cable to bring: {tot_dmx} m of DMX and {tot_pwr} m of power, before spares.", 140 * mm, bold=True)

    x2 = M + 150 * mm
    load = sum(k["load"] for k in circuits)
    txt = (
        "ASSUMPTIONS — check these first\n"
        f"• Power: one 230 V / 16 A point at the screen wall behind the performer. Total load ~ {load} W "
        f"({load / 230:.1f} A), so one circuit carries it, but the plan splits it in three chains so a fault takes out "
        "one side only. If there are outlets near the side walls or the stairs, feed the side and stair pars from there "
        "and the long runs get much shorter.\n"
        "• The GM pars (IP65) and the bars have power in/out (powerCON or similar) for daisy-chaining; check the "
        "connector type on the real units and bring matching link cables.\n"
        "• The Art-Net node sits by the performer. The Wolfmix sits in row 8, at the audience-left end by the aisle: "
        "its DMX runs down the wall side of the stairs to the key lights, and it needs its own power there (its battery "
        "or USB power, or an outlet near row 8). DMX is 3-pin XLR on the pars; check the Wolfmix's output (adapter if "
        "it is 5-pin).\n"
        "• The room is the previz's estimate (seats from 4 m off the screen, rows 0.95 m, side aisles at ±6.75 m). "
        "Measure the stairs before cutting cable to length.\n"
        "\nSAFETY\n"
        "• The stair pars stand in the side aisles, which are walkways and escape routes: agree the spot with the "
        "venue, keep the step clear, tape every cable flat along the wall side, and never block an exit sign.\n"
        "• Don't run cable across a walkway without a mat or ramp. Keep the stage step edge clear.\n"
        "• Daisy-chained power: stay under the fixture's maximum link-through current (see its manual); at 70 W a "
        "par draws ~0.3 A, so 8 per chain is well inside.\n"
        "• Terminate the last fixture of every DMX line; never split DMX with a Y-cable, use the splitter.\n"
        "\nON THE DAY\n"
        "1. Lay power and DMX per side, as page 5 lists them.  2. Address each par (4ch mode) and bar (72ch) as "
        "page 4 says.  3. Play identify.mp4 from the light loops: each fixture should light in patch order.  "
        "4. Wolfmix: patch its 4 pars at 1, 5, 9, 13, RGBW.")
    doc.para(x2, H - M - 22 * mm, txt, W - M - x2, size=8.2)
    c.showPage()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=showfolder.path("Light plan.pdf"))
    a = ap.parse_args()
    rig = json.load(open(showfolder.path("rig.json")))
    fx, watts, lines, circuits = build(rig)
    doc = Doc(a.out, f"Intermission light plan · {datetime.date.today():%Y-%m-%d}")
    plot(doc, rig, fx, lines, circuits)
    plot(doc, rig, fx, lines, circuits, detail=True)
    plot(doc, rig, fx, lines, circuits, near=True)
    schedule(doc, fx, watts, lines, circuits)
    cables_page(doc, lines, circuits)
    picklist(doc, fx, lines, circuits)
    doc.c.save()
    print(f"[light plan] {a.out}")
    for l in lines:
        print(f"  {l['name']}: {sum(h['stock'] for h in l['hops'])} m in {len(l['hops'])} cables")
    for k in circuits:
        print(f"  {k['name']}: {k['load']} W, {sum(h['stock'] for h in k['hops'])} m in {len(k['hops'])} cables")


if __name__ == "__main__":
    main()
