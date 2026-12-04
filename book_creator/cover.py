"""Generate a KDP wraparound cover (back + spine + front) with a per-language motif.

KDP wants a single PDF spanning the whole wrap, sized from the trim, the page
count (which sets the spine width), and the paper stock, plus 0.125" bleed all
round. Each source language gets its own accent colour and vector emblem.
"""

from __future__ import annotations

import math
import re
import tempfile
from pathlib import Path

from reportlab.lib.colors import HexColor, Color
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Frame, Paragraph

from . import decorations, fonts
from .model import FontSpec

BLEED = 0.125
# Inches of spine per interior page, by paper stock (KDP figures). Colour is
# what KDP's cover check actually asks for, 0.00235, not the 0.002347 its
# calculator tables print: it expected 13.225 in for 415 pages and 13.251 for
# 426, and 0.002347 falls short of both.
_PAPER_THICKNESS = {"white": 0.002252, "cream": 0.0025, "color": 0.00235}

# Per-language motif: accent colour + emblem drawing function (set below).
_MOTIFS: dict[str, dict] = {
    "la": {"name": "Latin", "color": "#7c2128"},     # imperial oxblood
    "grc": {"name": "Greek", "color": "#1f3d63"},     # Aegean blue
    "el": {"name": "Greek", "color": "#1f3d63"},
    "fr": {"name": "French", "color": "#27408b"},     # royal azure
    "de": {"name": "German", "color": "#3d5234"},     # forest/oak green
    "xno": {"name": "Anglo-Norman", "color": "#1e1b18"},  # sable: the Black Prince
    "it": {"name": "Italian", "color": "#5a4a2c"},
    "pt": {"name": "Portuguese", "color": "#5a4a2c"},
    "es": {"name": "Spanish", "color": "#5a4a2c"},
    "oc": {"name": "Occitan", "color": "#5a4a2c"},
    "ang": {"name": "Old English", "color": "#5a4a2c"},
}
_DEFAULT_MOTIF = {"name": "", "color": "#5a4a2c"}


def cover_dimensions(trim, pages: int, paper: str = "white") -> tuple[float, float, float]:
    """Return (full_width_in, full_height_in, spine_in)."""
    tw, th = trim
    # KDP counts both sides of the last sheet when the manuscript ends on a recto.
    pages += pages % 2
    spine = max(0.06, pages * _PAPER_THICKNESS.get(paper, 0.002252))
    full_w = 2 * BLEED + 2 * tw + spine
    full_h = 2 * BLEED + th
    return full_w, full_h, spine


# --------------------------------------------------------------------------- #
# Language emblems (drawn centred at cx, cy within a box of height ~size)
# --------------------------------------------------------------------------- #
def _laurel(c, cx, cy, size, color):
    """Two laurel branches forming a wreath open at the top (Latin)."""
    c.setFillColor(color)
    c.setStrokeColor(color)
    R = size * 0.44
    leaf_l, leaf_w = size * 0.135, size * 0.044
    n = 9
    for side in (-1, 1):
        prev = None
        for t in range(n + 1):
            deg = -80 + (t / n) * 152              # sweep bottom -> top, gap at top
            a = math.radians(deg) if side == 1 else math.pi - math.radians(deg)
            px, py = cx + R * math.cos(a), cy + R * math.sin(a)
            if prev is not None:                   # thin branch arc
                c.setLineWidth(max(1.0, size * 0.014))
                c.line(prev[0], prev[1], px, py)
            prev = (px, py)
            if t == 0:
                continue
            c.saveState()                          # leaf radiating outward, fanned up
            c.translate(px, py)
            c.rotate(math.degrees(a) - 90 + side * 10)
            c.ellipse(-leaf_w, 0, leaf_w, leaf_l, fill=1, stroke=0)
            c.restoreState()
    for dx in (-0.045, 0.045):                     # berries where the branches meet
        c.circle(cx + dx * size, cy - R + size * 0.02, size * 0.02, fill=1, stroke=0)


def _meander(c, cx, cy, size, color):
    """A Greek key (meander) emblem — a square spiral (Greek)."""
    c.setStrokeColor(color)
    u = size / 6.0
    c.setLineWidth(max(1.4, u * 0.45))
    c.setLineJoin(0)
    # The path spans 0..4 units on both axes, so its centre is 2u in from
    # the origin -- offsetting by 2.5u left the key sitting up and to the
    # left of wherever it was asked to be drawn.
    x0, y0 = cx - 2.0 * u, cy - 2.0 * u
    pts = [(0, 4), (0, 0), (4, 0), (4, 4), (1, 4), (1, 1), (3, 1), (3, 3), (2, 3), (2, 2)]
    p = c.beginPath()
    p.moveTo(x0 + pts[0][0] * u, y0 + pts[0][1] * u)
    for gx, gy in pts[1:]:
        p.lineTo(x0 + gx * u, y0 + gy * u)
    c.drawPath(p, fill=0, stroke=1)


def _fleur(c, cx, cy, size, color):
    """A stylised fleur-de-lis (French)."""
    c.setFillColor(color)
    c.setStrokeColor(color)
    h, w = size, size * 0.72

    # central petal — full leaf rising to a point
    p = c.beginPath()
    p.moveTo(cx, cy + 0.02 * h)
    p.curveTo(cx + 0.18 * w, cy + 0.20 * h, cx + 0.10 * w, cy + 0.46 * h, cx, cy + 0.56 * h)
    p.curveTo(cx - 0.10 * w, cy + 0.46 * h, cx - 0.18 * w, cy + 0.20 * h, cx, cy + 0.02 * h)
    c.drawPath(p, fill=1, stroke=0)

    # side petals — tips splay UP and outward (the three-pronged crown)
    for s in (-1, 1):
        apex_x, apex_y = cx + s * 0.36 * w, cy + 0.42 * h
        p = c.beginPath()
        p.moveTo(cx, cy + 0.05 * h)
        p.curveTo(cx + s * 0.10 * w, cy + 0.28 * h,
                  cx + s * 0.28 * w, cy + 0.40 * h, apex_x, apex_y)
        p.curveTo(cx + s * 0.52 * w, cy + 0.18 * h,
                  cx + s * 0.36 * w, cy - 0.04 * h, cx + s * 0.07 * w, cy)
        c.drawPath(p, fill=1, stroke=0)

    # short flared foot below the band
    p = c.beginPath()
    p.moveTo(cx - 0.09 * w, cy)
    p.curveTo(cx - 0.12 * w, cy - 0.16 * h, cx - 0.07 * w, cy - 0.26 * h, cx, cy - 0.30 * h)
    p.curveTo(cx + 0.07 * w, cy - 0.26 * h, cx + 0.12 * w, cy - 0.16 * h, cx + 0.09 * w, cy)
    c.drawPath(p, fill=1, stroke=0)

    # horizontal tie band across the waist
    bw, bh = 0.52 * w, 0.08 * h
    c.roundRect(cx - bw / 2, cy - 0.05 * h, bw, bh, bh * 0.4, fill=1, stroke=0)


def _oak(c, cx, cy, size, color):
    """A single lobed oak leaf with two acorns at the base (German)."""
    c.setFillColor(color)
    c.setStrokeColor(color)
    H, maxw = size * 0.92, size * 0.30
    base_y, tip_y = cy - H * 0.42, cy + H * 0.58
    n = 48
    right = []
    for i in range(n + 1):
        f = i / n
        y = base_y + f * (tip_y - base_y)
        env = math.sin(math.pi * f) ** 0.6              # 0 at base & tip, full mid
        lobe = 0.5 + 0.5 * abs(math.cos(4 * math.pi * f))  # ~4 rounded lobes
        right.append((cx + maxw * env * lobe, y))
    p = c.beginPath()
    p.moveTo(cx, base_y)
    for x, y in right:
        p.lineTo(x, y)
    for x, y in reversed(right):
        p.lineTo(2 * cx - x, y)
    p.close()
    c.drawPath(p, fill=1, stroke=0)
    # short stem and two acorns at the base
    c.setLineWidth(max(1.4, size * 0.02))
    c.line(cx, base_y, cx, base_y - size * 0.14)
    for s in (-1, 1):
        ax, ay = cx + s * size * 0.13, base_y - size * 0.16
        c.ellipse(ax - size * 0.06, ay - size * 0.11, ax + size * 0.06, ay + size * 0.02,
                  fill=1, stroke=0)                       # nut
        c.ellipse(ax - size * 0.07, ay - size * 0.01, ax + size * 0.07, ay + size * 0.07,
                  fill=1, stroke=0)                       # cap


def _feather(c, x, y, length, angle, color, droop):
    """One ostrich feather, quill at (x, y), leaning `angle` degrees, its tip
    curling over to the right (droop 1) or the left (droop -1)."""
    L = length
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    c.scale(droop, 1)
    c.setStrokeColor(color)
    c.setLineWidth(max(0.6, L * 0.02))
    c.setLineCap(1)
    c.setLineJoin(1)
    # Quill, up the middle and over with the curl.
    p = c.beginPath()
    p.moveTo(0, 0)
    p.lineTo(0, 0.80 * L)
    p.curveTo(0, 0.92 * L, 0.06 * L, 0.98 * L, 0.14 * L, 0.93 * L)
    c.drawPath(p, fill=0, stroke=1)
    # Plume: tall and narrow, the top bending over into a small hook.
    p = c.beginPath()
    p.moveTo(0, 0.26 * L)
    p.curveTo(-0.12 * L, 0.40 * L, -0.12 * L, 0.72 * L, -0.07 * L, 0.90 * L)
    p.curveTo(-0.03 * L, 1.03 * L, 0.16 * L, 1.05 * L, 0.21 * L, 0.92 * L)
    p.curveTo(0.23 * L, 0.86 * L, 0.18 * L, 0.83 * L, 0.13 * L, 0.86 * L)
    p.curveTo(0.12 * L, 0.72 * L, 0.12 * L, 0.42 * L, 0, 0.26 * L)
    c.drawPath(p, fill=0, stroke=1)
    # A few barbs swept up from the quill: enough to say "feather" without
    # filling the plume, which at thumbnail size would turn it to a blot.
    c.setLineWidth(max(0.4, L * 0.011))
    for t in (0.40, 0.52, 0.64, 0.76):
        reach = 0.075 * L
        for sd in (-1, 1):
            c.line(0, t * L, sd * reach, (t + 0.06) * L)
    c.restoreState()


def _feathers(c, cx, cy, size, color):
    """Three ostrich feathers through a scroll: the Black Prince's badge,
    his "shield for peace" (Anglo-Norman)."""
    L = size * 0.80
    base_y = cy - 0.34 * size
    for angle, droop in ((20, -1), (-20, 1), (0, 1)):
        _feather(c, cx, base_y, L, angle, color, droop)
    # The scroll beneath, where "Ich dene" was written. Only outlined, and
    # below the quills rather than across them, so it reads on any ground --
    # the band style draws emblems reversed out of the accent.
    w, h = 0.62 * size, 0.09 * size
    y = base_y - h - 0.02 * size
    c.saveState()
    c.setStrokeColor(color)
    c.setLineWidth(max(0.6, size * 0.018))
    c.roundRect(cx - w / 2, y, w, h, h * 0.35, fill=0, stroke=1)
    for sd in (-1, 1):
        tip = cx + sd * (w / 2 + 0.08 * size)
        p = c.beginPath()
        p.moveTo(cx + sd * w / 2, y + h)
        p.lineTo(tip, y + h * 0.5)
        p.lineTo(tip - sd * 0.03 * size, y + h * 0.5)
        p.lineTo(tip, y - h * 0.3)
        p.lineTo(cx + sd * w / 2, y)
        c.drawPath(p, fill=0, stroke=1)
    c.restoreState()


def _jerusalem_cross(c, cx, cy, size, color):
    """A cross potent between four small crosses: the arms of the crusader
    Kingdom of Jerusalem (Tasso)."""
    c.setFillColor(color)
    u = size * 0.42 / 5.0                  # the device spans -5u..5u

    def bar(x0, y0, x1, y1):
        c.rect(cx + x0 * u, cy + y0 * u, (x1 - x0) * u, (y1 - y0) * u,
               fill=1, stroke=0)

    bar(-0.65, -5, 0.65, 5)                # the great cross
    bar(-5, -0.65, 5, 0.65)
    for s in (-1, 1):                      # its potent ends
        bar(-1.9, s * 5 - (s > 0) * 0.9, 1.9, s * 5 + (s < 0) * 0.9)
        bar(s * 5 - (s > 0) * 0.9, -1.9, s * 5 + (s < 0) * 0.9, 1.9)
    for qx in (-1, 1):                     # a small cross in each quarter
        for qy in (-1, 1):
            mx, my = qx * 2.85, qy * 2.85
            bar(mx - 0.3, my - 1.2, mx + 0.3, my + 1.2)
            bar(mx - 1.2, my - 0.3, mx + 1.2, my + 0.3)


def _armillary(c, cx, cy, size, color):
    """An armillary sphere, the emblem of Manuel I and of Portugal's arms:
    the age of the voyages (Portuguese)."""
    c.saveState()
    c.setStrokeColor(color)
    R = size * 0.40
    c.setLineWidth(max(1.0, size * 0.028))
    c.circle(cx, cy, R, stroke=1, fill=0)                    # the meridian
    c.setLineWidth(max(0.7, size * 0.016))
    c.ellipse(cx - R, cy - R * 0.22, cx + R, cy + R * 0.22)  # the equator
    c.ellipse(cx - R * 0.3, cy - R, cx + R * 0.3, cy + R)    # the colure
    c.line(cx, cy - R * 1.15, cx, cy + R * 1.15)             # the axis
    # The ecliptic: a broad band set aslant, which is what makes the sphere
    # read as one and not as a globe. Its edges are offset, not nested, so the
    # band keeps its width to the rim. The tropics are left out: at cover size
    # they turned the sphere to a ball of string.
    c.translate(cx, cy)
    c.rotate(-24)
    for d in (-0.07, 0.07):
        c.ellipse(-R * 0.93, R * (d - 0.24), R * 0.93, R * (d + 0.24))
    c.restoreState()


EMBLEM_ART_DIR = Path(__file__).resolve().parent.parent / "assets" / "emblems"


def _picture(name):
    """A picture in place of a drawn emblem: assets/emblems/<name>.jpg (written
    by fetch_cover_art.py), cut to a circle under a fine rule. Drawn in its own
    ink, so a style that reverses its emblem out of the accent leaves it as it
    is."""
    def draw(c, cx, cy, size, color):
        path = EMBLEM_ART_DIR / f"{name}.jpg"
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing: run python fetch_cover_art.py")
        # In the plate this falls just inside the roundel's inner ring, which
        # sits at size / 1.15 less four points; elsewhere the rule is its own.
        r = size * 0.80
        c.saveState()
        p = c.beginPath()
        p.circle(cx, cy, r)
        c.clipPath(p, stroke=0, fill=0)
        c.drawImage(str(path), cx - r, cy - r, 2 * r, 2 * r)
        c.restoreState()
        c.saveState()
        c.setStrokeColor(color)
        c.setLineWidth(0.8)
        c.circle(cx, cy, r + 1.2, stroke=1, fill=0)
        c.restoreState()
    return draw


_EMBLEMS = {"la": _laurel, "grc": _meander, "el": _meander, "fr": _fleur, "de": _oak,
            "xno": _feathers, "pt": _armillary}
# Emblems a book can ask for by name (cover: {emblem: ...}) when its language's
# own says nothing about it, or the language has none: the drawn ones, and
# every picture fetch_cover_art.py has written.
_DRAWN_EMBLEMS = {"laurel": _laurel, "meander": _meander, "fleur": _fleur, "oak": _oak,
                  "feathers": _feathers, "armillary": _armillary,
                  "jerusalem": _jerusalem_cross}
PICTURES = sorted(p.stem for p in EMBLEM_ART_DIR.glob("*.jpg"))
NAMED_EMBLEMS = {**_DRAWN_EMBLEMS, **{name: _picture(name) for name in PICTURES}}
# A picture's back cover carries a drawn emblem -- at that size and over the
# blurb a portrait crowds the text. The language's own, unless the book's
# subject has a better one.
_PICTURE_BACKS = {"godfrey": _jerusalem_cross}
# Codes other sources use for a language the tables know by another: Perseus
# tags its Latin "lat".
_LANG_ALIASES = {"lat": "la"}
# Which books carry which picture, by slug: assets/emblems/books.yaml.
_BOOK_EMBLEMS: dict | None = None


def emblem_for(slug: str | None) -> str | None:
    """The emblem assets/emblems/books.yaml gives this book, if any."""
    global _BOOK_EMBLEMS
    if _BOOK_EMBLEMS is None:
        import yaml
        path = EMBLEM_ART_DIR / "books.yaml"
        _BOOK_EMBLEMS = {}
        if path.exists():
            _BOOK_EMBLEMS = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return _BOOK_EMBLEMS.get(slug)


def _motif_for(src_lang: str, accent: str | None, emblem: str | None = None) -> dict:
    lang = _LANG_ALIASES.get(src_lang, src_lang)
    m = dict(_MOTIFS.get(lang, _DEFAULT_MOTIF))
    if accent:
        m["color"] = accent
    if emblem and emblem not in NAMED_EMBLEMS:
        raise ValueError(f"unknown cover emblem {emblem!r}; "
                         f"choose from {sorted(NAMED_EMBLEMS)}")
    m["emblem"] = NAMED_EMBLEMS[emblem] if emblem else _EMBLEMS.get(lang)
    m["back_emblem"] = m["emblem"]
    if emblem in PICTURES:
        m["back_emblem"] = _PICTURE_BACKS.get(emblem) or _EMBLEMS.get(lang)
    return m


def _draw_emblem(c, motif, cx, cy, size):
    fn = motif.get("emblem")
    if fn:
        c.saveState()
        fn(c, cx, cy, size, HexColor(motif["color"]))
        c.restoreState()


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
def _wrap(c, text, font, size, max_w):
    """Lines of text no wider than max_w, as even in length as they can be.

    Filling each line greedily leaves a title's last word alone on a line --
    "The Life of the Black / Prince" -- where "The Life of the / Black
    Prince" takes the same number of lines. So the greedy count is kept and
    the break is chosen that makes the longest line shortest.
    """
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if c.stringWidth(trial, font, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) < 2 or len(words) > 40:
        return lines
    width = lambda a, b: c.stringWidth(" ".join(words[a:b]), font, size)
    n, count = len(words), len(lines)
    # best[k][i]: the smallest possible longest line setting words[i:] in k lines.
    inf = float("inf")
    best = [[inf] * (n + 1) for _ in range(count + 1)]
    cut = [[n] * (n + 1) for _ in range(count + 1)]
    best[0][n] = 0.0
    for k in range(1, count + 1):
        for i in range(n - 1, -1, -1):
            for j in range(i + 1, n + 1):
                w = width(i, j)
                if w > max_w and j > i + 1:
                    break
                worst = max(w, best[k - 1][j])
                if worst < best[k][i]:
                    best[k][i], cut[k][i] = worst, j
    if best[count][0] == inf:
        return lines
    out, i = [], 0
    for k in range(count, 0, -1):
        j = cut[k][i]
        out.append(" ".join(words[i:j]))
        i = j
    return out


def _centered(c, text, font, size, cx, top_y, color, max_w, leading=None):
    leading = leading or size * 1.15
    c.setFont(font, size)
    c.setFillColor(color)
    y = top_y
    for line in _wrap(c, text, font, size, max_w):
        c.drawCentredString(cx, y, line)
        y -= leading
    return y


# --------------------------------------------------------------------------- #
# Panels
# --------------------------------------------------------------------------- #
def _ornament_frame(c, x0, y0, w, h, color, inset):
    c.saveState()
    c.setStrokeColor(color)
    c.setFillColor(color)
    left, bottom = x0 + inset, y0 + inset
    right, top = x0 + w - inset, y0 + h - inset
    c.setLineWidth(1.4)
    c.rect(left, bottom, right - left, top - bottom)
    c.setLineWidth(0.6)
    ip = 4
    c.rect(left - ip, bottom - ip, (right - left) + 2 * ip, (top - bottom) + 2 * ip)
    size = 0.32 * inch
    decorations._corner_motif(c, left, top, size, +1, -1)
    decorations._corner_motif(c, right, top, size, -1, -1)
    decorations._corner_motif(c, left, bottom, size, +1, +1)
    decorations._corner_motif(c, right, bottom, size, -1, +1)
    c.restoreState()


def _lang_label(motif, src_lang) -> str:
    """The source language as a cover names it -- nothing for an English book,
    which is the reader's own language, not an edition's selling point."""
    name = motif.get("name") or ("" if src_lang in ("en", "eng") else src_lang)
    return name.upper()


def _edition_label(src_lang, motif, edition_line):
    if edition_line:
        return edition_line.upper()
    lang = motif.get("name") or src_lang.upper()
    return f"{lang}–English Parallel Edition".upper()


def _fitted(c, text, font, big, small, max_w):
    """The larger size if the text fits on about two lines at it, else the
    smaller. A long title set at the display size would otherwise stack into
    four or five lines and collide with whatever sits under it."""
    return big if c.stringWidth(text, font, big) <= max_w * 1.8 else small


def _bottom_label(c, label, font, cx, y0, accent, max_w, size=11.5):
    """The edition line, wrapped up from a fixed baseline near the foot.

    Wrapped rather than drawn as one line: the default label is short, but a
    custom edition_line can be any length and would otherwise run off the
    panel edge.
    """
    # A label that would take three lines is set a little smaller to take
    # two: the third reached down into the plate style's frame.
    while size > 9.0 and len(_wrap(c, label, font, size, max_w)) > 2:
        size -= 0.5
    leading = size * 1.25
    n = len(_wrap(c, label, font, size, max_w))
    # Further lines go down, not up: wrapped upward, a two-line label rose
    # into the rule above it, and through the arch's base. Only a label long
    # enough to cross the half-inch safe margin is pushed up.
    top = y0 + 0.95 * inch
    top += max(0.0, (y0 + 0.5 * inch) - (top - (n - 1) * leading))
    _centered(c, label, font, size, cx, top, accent, max_w, leading=leading)


# --------------------------------------------------------------------------- #
# Front-cover styles
#
# Each draws the same four things -- title, author, emblem, edition line -- in
# a different register, because one house style cannot suit a scholastic Latin
# commentary and a book of Heine's love poems equally. They share the panel
# geometry so any of them can be dropped into the wraparound or rendered on
# its own as the ebook cover.
# --------------------------------------------------------------------------- #
def _front_ornament(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                    accent, ink, edition_line=None):
    """The original: ruled frame, title above a flourish, emblem centred."""
    _ornament_frame(c, x0, y0, tw, th, accent, 0.45 * inch)
    cx = x0 + tw / 2.0
    max_w = tw - 1.4 * inch

    title_top = y0 + th - 1.5 * inch
    size = _fitted(c, title, font[2], 34, 27, max_w)
    y = _centered(c, title, font[2], size, cx, title_top, ink, max_w,
                  leading=size * 1.12)

    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(accent)
    decorations._flourish_rule(c, cx, y - 8, tw * 0.5)
    c.restoreState()

    _centered(c, author, font[0], 16, cx, y - 34, ink, max_w)
    _draw_emblem(c, motif, cx, y0 + th * 0.40, 1.5 * inch)
    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, max_w)


def _front_plate(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                 accent, ink, edition_line=None):
    """An engraved plate: emblem in a roundel over a ruled title panel.

    The formal, scholarly one -- a title page treated as a frontispiece, which
    suits a critical edition better than a decorative border does.
    """
    cx = x0 + tw / 2.0
    max_w = tw - 1.7 * inch
    inset = 0.5 * inch

    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(2.2)
    c.rect(x0 + inset, y0 + inset, tw - 2 * inset, th - 2 * inset)
    c.setLineWidth(0.7)
    c.rect(x0 + inset + 5, y0 + inset + 5, tw - 2 * inset - 10, th - 2 * inset - 10)
    c.restoreState()

    # Roundel: the emblem sits in a ruled circle above the title. Placed a
    # little below the upper third so the whole group -- roundel, title,
    # author -- reads as centred rather than stranded at the top.
    medal_cy = y0 + th * 0.62
    radius = min(tw, th) * 0.155
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.1)
    c.circle(cx, medal_cy, radius, stroke=1, fill=0)
    c.setLineWidth(0.5)
    c.circle(cx, medal_cy, radius - 4, stroke=1, fill=0)
    c.restoreState()
    _draw_emblem(c, motif, cx, medal_cy, radius * 1.15)

    # Title panel below the roundel, between two rules.
    rule_y = medal_cy - radius - 0.45 * inch
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.0)
    c.line(cx - tw * 0.30, rule_y, cx + tw * 0.30, rule_y)
    c.restoreState()

    size = _fitted(c, title, font[2], 30, 23, max_w)
    y = _centered(c, title, font[2], size, cx, rule_y - size - 10, ink, max_w,
                  leading=size * 1.14)
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.0)
    c.line(cx - tw * 0.30, y + 2, cx + tw * 0.30, y + 2)
    c.restoreState()
    y = _centered(c, author, font[1], 15, cx, y - 26, ink, max_w)

    # A small flourish closes the group, so the space below it reads as margin
    # rather than as something missing.
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(accent)
    decorations._flourish_rule(c, cx, y - 0.34 * inch, tw * 0.30)
    c.restoreState()

    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, max_w)


def _front_typographic(c, x0, y0, tw, th, *, title, author, src_lang, motif,
                       font, accent, ink, edition_line=None):
    """Type only -- no emblem, no border. Rules and scale do the work.

    For titles that are their own decoration, and for source languages with no
    emblem of their own, where the ornamental styles fall back to a generic
    mark that says nothing.
    """
    cx = x0 + tw / 2.0
    max_w = tw - 1.3 * inch

    # A broad accent rule high on the panel, and the language above it.
    top_rule = y0 + th - 1.35 * inch
    lang = _lang_label(motif, src_lang)
    c.setFont(font[0], 11)
    c.setFillColor(accent)
    if lang:
        c.drawCentredString(cx, top_rule + 0.28 * inch, " ".join(lang))
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(3.0)
    c.line(x0 + 0.65 * inch, top_rule, x0 + tw - 0.65 * inch, top_rule)
    c.restoreState()

    size = _fitted(c, title, font[2], 46, 34, max_w)
    y = _centered(c, title, font[2], size, cx, y0 + th * 0.60, ink, max_w,
                  leading=size * 1.06)

    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.0)
    c.line(cx - tw * 0.16, y - 0.20 * inch, cx + tw * 0.16, y - 0.20 * inch)
    c.restoreState()
    _centered(c, author, font[1], 17, cx, y - 0.46 * inch, ink, max_w)

    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(3.0)
    c.line(x0 + 0.65 * inch, y0 + 1.35 * inch,
           x0 + tw - 0.65 * inch, y0 + 1.35 * inch)
    c.restoreState()
    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, max_w)


def _front_band(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                accent, ink, edition_line=None):
    """A solid accent band across the middle carrying the title, reversed out.

    The boldest of the four and the most legible as a thumbnail, which is how
    an ebook cover is actually seen most of the time.
    """
    cx = x0 + tw / 2.0
    max_w = tw - 1.5 * inch

    _draw_emblem(c, motif, cx, y0 + th * 0.79, 1.25 * inch)

    size = _fitted(c, title, font[2], 34, 26, max_w)
    lines = _wrap(c, title, font[2], size, max_w)
    leading = size * 1.14
    band_h = len(lines) * leading + 0.62 * inch
    band_top = y0 + th * 0.60
    band_bottom = band_top - band_h

    c.saveState()
    c.setFillColor(accent)
    c.rect(x0, band_bottom, tw, band_h, fill=1, stroke=0)
    c.restoreState()

    # Reversed out of the band. Paper white rather than the page background:
    # the band is a solid ink area, so the type has to be the lightest thing
    # available or it greys out at thumbnail size.
    paper = HexColor("#faf6ec")
    _centered(c, title, font[2], size, cx, band_top - 0.42 * inch, paper, max_w,
              leading=leading)

    _centered(c, author, font[1], 16, cx, band_bottom - 0.42 * inch, ink, max_w)
    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, max_w)


def _front_emblem(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                  accent, ink, edition_line=None):
    """The language emblem blown up as a pale ground, type over the lower half.

    The emblems are the most distinctive thing the generator has, and at
    1.5 inches they read as a small badge. At this size the laurel or the
    meander becomes the cover.
    """
    cx = x0 + tw / 2.0
    max_w = tw - 1.4 * inch

    # A washed-out copy of the accent, so type stays the darkest thing present.
    wash = Color(accent.red, accent.green, accent.blue, alpha=0.20)
    pale = dict(motif)
    pale["color"] = "#000000"          # unused: _draw_emblem re-reads the hex
    c.saveState()
    c.setFillColor(wash)
    c.setStrokeColor(wash)
    fn = motif.get("emblem")
    if fn:
        fn(c, cx, y0 + th * 0.60, min(tw, th) * 0.62, wash)
    c.restoreState()

    size = _fitted(c, title, font[2], 38, 29, max_w)
    y = _centered(c, title, font[2], size, cx, y0 + th * 0.34, ink, max_w,
                  leading=size * 1.10)
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.0)
    c.line(cx - tw * 0.18, y - 0.16 * inch, cx + tw * 0.18, y - 0.16 * inch)
    c.restoreState()
    _centered(c, author, font[1], 16, cx, y - 0.42 * inch, ink, max_w)
    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, max_w)


def _front_column(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                  accent, ink, edition_line=None):
    """A solid accent column down the spine edge carrying the language.

    Asymmetric, and the only style here that is: it gives a series a strong
    shelf presence, because the column is what shows when the book is upright
    among others.
    """
    col_w = tw * 0.22
    c.saveState()
    c.setFillColor(accent)
    c.rect(x0, y0, col_w, th, fill=1, stroke=0)
    c.restoreState()

    # The language, set vertically up the column and reversed out of it.
    paper = HexColor("#faf6ec")
    lang = _lang_label(motif, src_lang)
    c.saveState()
    c.translate(x0 + col_w * 0.62, y0 + th * 0.5)
    c.rotate(90)
    c.setFont(font[0], 13)
    c.setFillColor(paper)
    c.drawCentredString(0, 0, " ".join(lang))
    c.restoreState()
    # Reversed out of the column: the emblem's own accent colour on an
    # accent-filled column is invisible.
    _draw_emblem(c, {**motif, "color": "#faf6ec"},
                 x0 + col_w * 0.5, y0 + th * 0.10, col_w * 0.62)

    # Type ranges left in the remaining field, not centred on the whole panel.
    left = x0 + col_w + 0.45 * inch
    max_w = (x0 + tw - 0.5 * inch) - left
    cx = left + max_w / 2.0
    size = _fitted(c, title, font[2], 34, 26, max_w)
    y = _centered(c, title, font[2], size, cx, y0 + th * 0.72, ink, max_w,
                  leading=size * 1.10)
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.2)
    c.line(left, y - 0.18 * inch, left + max_w * 0.45, y - 0.18 * inch)
    c.restoreState()
    _centered(c, author, font[1], 16, cx, y - 0.44 * inch, ink, max_w)

    label = _edition_label(src_lang, motif, edition_line)
    _centered(c, label, font[0], 10.5, cx, y0 + 0.95 * inch, accent, max_w)


def _front_arch(c, x0, y0, tw, th, *, title, author, src_lang, motif, font,
                accent, ink, edition_line=None):
    """A temple front: two pilasters and an arch, the emblem in the tympanum."""
    cx = x0 + tw / 2.0
    inset = 0.7 * inch
    left, right = x0 + inset, x0 + tw - inset
    base = y0 + 1.25 * inch
    spring = y0 + th - 2.5 * inch          # where the arch springs
    max_w = (right - left) - 0.35 * inch

    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(1.3)
    c.line(left, base, left, spring)
    c.line(right, base, right, spring)
    p = c.beginPath()                      # semicircular head
    p.moveTo(left, spring)
    r = (right - left) / 2.0
    p.curveTo(left, spring + r * 0.62, cx - r * 0.62, spring + r,
              cx, spring + r)
    p.curveTo(cx + r * 0.62, spring + r, right, spring + r * 0.62,
              right, spring)
    c.drawPath(p, fill=0, stroke=1)
    c.setLineWidth(0.6)                    # a stylobate under the pilasters
    c.line(left - 10, base, right + 10, base)
    c.line(left - 10, base - 4, right + 10, base - 4)
    c.restoreState()

    _draw_emblem(c, motif, cx, spring + r * 0.44, r * 0.72)

    size = _fitted(c, title, font[2], 30, 24, max_w)
    y = _centered(c, title, font[2], size, cx, spring - 0.34 * inch, ink, max_w,
                  leading=size * 1.12)
    c.saveState()
    c.setStrokeColor(accent)
    c.setLineWidth(0.8)
    c.line(cx - max_w * 0.28, y - 0.16 * inch, cx + max_w * 0.28, y - 0.16 * inch)
    c.restoreState()
    _centered(c, author, font[1], 15, cx, y - 0.42 * inch, ink, max_w)
    _bottom_label(c, _edition_label(src_lang, motif, edition_line), font[0],
                  cx, y0, accent, tw - 1.4 * inch)


_FRONT_STYLES = {
    "ornament": _front_ornament,
    "plate": _front_plate,
    "typographic": _front_typographic,
    "band": _front_band,
    "emblem": _front_emblem,
    "column": _front_column,
    "arch": _front_arch,
}
ALL_COVER_STYLES = list(_FRONT_STYLES)
DEFAULT_COVER_STYLE = "ornament"

# What each looks like, for the UI's picker — the names alone say very little.
COVER_STYLE_LABELS = {
    "ornament": "Ornamental — ruled border, flourish, centred emblem",
    "plate": "Engraved plate — emblem in a roundel over a ruled title panel",
    "typographic": "Typographic — no emblem; rules and scale only",
    "band": "Banded — title reversed out of a solid accent band",
    "emblem": "Emblem — the language emblem enlarged as a pale ground",
    "column": "Column — a solid accent column down the spine edge",
    "arch": "Arch — a temple front, emblem in the tympanum",
}


def _draw_front(c, x0, y0, tw, th, *, title, author, src_lang, tgt_lang,
                motif, font, accent, ink, edition_line=None,
                style: str = DEFAULT_COVER_STYLE):
    draw = _FRONT_STYLES.get(style or DEFAULT_COVER_STYLE)
    if draw is None:
        raise ValueError(f"unknown cover style {style!r}; "
                         f"choose from {ALL_COVER_STYLES}")
    draw(c, x0, y0, tw, th, title=title, author=author, src_lang=src_lang,
         motif=motif, font=font, accent=accent, ink=ink,
         edition_line=edition_line)


# ---------------------------------------------------------------------------
# The signum: the publisher's monogram, stroked paths in an SVG
# ---------------------------------------------------------------------------
SIGNUM_DIR = Path(__file__).resolve().parent.parent / "assets" / "signum"
SIGNUM_VARIANTS = ("black", "gold", "white")
SPINE_LOGO_CHOICES = ("auto", "black", "gold", "white", "none")
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "Z": 0}
_svg_cache: dict[str, tuple] = {}


def _parse_svg_path(d: str) -> list[tuple[str, list[float]]]:
    """An SVG path as absolute ("M"|"L"|"C"|"Z", coords) segments.

    Supports M L H V C S Q Z in either case. Arcs are refused rather than drawn
    wrong; the signum has none.
    """
    toks = _TOKEN.findall(d)
    if re.search(r"[AaTt]", d):
        raise ValueError("SVG arcs are not supported in a signum path")
    out: list[tuple[str, list[float]]] = []
    i = 0
    cx = cy = sx = sy = 0.0
    last_c = None            # last cubic control point, for S
    cmd = ""
    while i < len(toks):
        if re.fullmatch(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                out.append(("Z", []))
                cx, cy = sx, sy
                last_c = None
                continue
        n = _ARGS[cmd.upper()]
        nums = [float(t) for t in toks[i:i + n]]
        if len(nums) != n:
            raise ValueError(f"truncated SVG path near {toks[i:i + 3]!r}")
        i += n
        rel = cmd.islower()
        k = cmd.upper()
        if k == "M":
            x, y = nums
            if rel:
                x, y = cx + x, cy + y
            out.append(("M", [x, y]))
            cx, cy, sx, sy = x, y, x, y
            cmd = "l" if rel else "L"             # further pairs are lineto
            last_c = None
        elif k in "LHV":
            if k == "L":
                x, y = nums
                if rel:
                    x, y = cx + x, cy + y
            elif k == "H":
                x, y = (cx + nums[0] if rel else nums[0]), cy
            else:
                x, y = cx, (cy + nums[0] if rel else nums[0])
            out.append(("L", [x, y]))
            cx, cy = x, y
            last_c = None
        elif k == "C":
            a = nums if not rel else [cx + nums[0], cy + nums[1], cx + nums[2],
                                      cy + nums[3], cx + nums[4], cy + nums[5]]
            out.append(("C", a))
            last_c = (a[2], a[3])
            cx, cy = a[4], a[5]
        elif k == "S":
            x2, y2, x, y = nums
            if rel:
                x2, y2, x, y = cx + x2, cy + y2, cx + x, cy + y
            x1, y1 = ((2 * cx - last_c[0], 2 * cy - last_c[1]) if last_c else (cx, cy))
            out.append(("C", [x1, y1, x2, y2, x, y]))
            last_c = (x2, y2)
            cx, cy = x, y
        else:                                      # Q: promote to a cubic
            qx, qy, x, y = nums
            if rel:
                qx, qy, x, y = cx + qx, cy + qy, cx + x, cy + y
            out.append(("C", [cx + 2 / 3 * (qx - cx), cy + 2 / 3 * (qy - cy),
                              x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y), x, y]))
            cx, cy = x, y
            last_c = None
    return out


def _load_svg(path: Path) -> tuple:
    """(viewbox, stroke colour, stroke width, [paths]) for a stroked-path SVG."""
    key = str(path)
    if key not in _svg_cache:
        text = path.read_text(encoding="utf-8")
        vb = re.search(r'viewBox="([^"]+)"', text)
        x, y, w, h = (float(v) for v in vb.group(1).replace(",", " ").split())
        color = re.search(r'stroke="(#[0-9A-Fa-f]{3,8})"', text)
        width = re.search(r'stroke-width="([\d.]+)"', text)
        paths = [_parse_svg_path(m) for m in re.findall(r'<path[^>]*\sd="([^"]+)"', text)]
        if not paths:
            raise ValueError(f"{path.name}: no <path> elements found")
        _svg_cache[key] = ((x, y, w, h), color.group(1) if color else "#111111",
                           float(width.group(1)) if width else 1.0, paths)
    return _svg_cache[key]


def signum_aspect(variant: str = "black") -> float:
    """Height over width of the signum artwork."""
    (_, _, w, h), _, _, _ = _load_svg(SIGNUM_DIR / f"signum-{variant}.svg")
    return h / w


def _draw_signum(c, cx, y_bottom, width, variant="black"):
    """Draw the signum `width` wide, centred on cx, its bottom at y_bottom."""
    (vx, vy, vw, vh), color, stroke_w, paths = _load_svg(
        SIGNUM_DIR / f"signum-{variant}.svg")
    s = width / vw
    left, top = cx - width / 2.0, y_bottom + vh * s

    def P(px, py):
        return left + (px - vx) * s, top - (py - vy) * s     # SVG y runs down

    c.saveState()
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(stroke_w * s)
    c.setLineCap(1)
    c.setLineJoin(1)
    for segs in paths:
        p = c.beginPath()
        for kind, a in segs:
            if kind == "M":
                p.moveTo(*P(a[0], a[1]))
            elif kind == "L":
                p.lineTo(*P(a[0], a[1]))
            elif kind == "C":
                p.curveTo(*P(a[0], a[1]), *P(a[2], a[3]), *P(a[4], a[5]))
            else:
                p.close()
        c.drawPath(p, stroke=1, fill=0)
    c.restoreState()


SIGNUM_MARK = "signum-spine"        # in a cover's PDF keywords once it carries one
_SIGNUM_FOOT = 0.45 * inch          # from the bottom trim edge to the signum
_SIGNUM_GAP = 0.12 * inch           # clear space above it, under the text
_SIGNUM_MIN = 0.14 * inch


def _signum_width(spine: float, room: float, aspect: float) -> float:
    """How wide the signum can be: the spine allows, the room above the foot
    permits, and never less than a legible mark (0 means leave it out)."""
    if room <= 0:
        return 0.0
    width = min(spine * 0.72, 0.9 * inch, room / aspect)
    return width if width >= _SIGNUM_MIN else 0.0


def _luminance(color) -> float:
    return 0.2126 * color.red + 0.7152 * color.green + 0.0722 * color.blue


def _signum_variant(choice: str | None, bg) -> str | None:
    """Which signum to print: black on a light spine, gold on a dark one, unless
    the book names one (or none)."""
    choice = (choice or "auto").lower()
    if choice == "none":
        return None
    if choice in SIGNUM_VARIANTS:
        return choice
    if choice != "auto":
        raise ValueError(f"unknown spine_logo {choice!r}; choose from {SPINE_LOGO_CHOICES}")
    return "gold" if _luminance(bg) < 0.45 else "black"


def _draw_spine(c, x0, y0, spine, th, *, title, author, motif, font, accent, ink, bg,
                logo: str | None = "auto"):
    if spine < 0.18 * inch:
        return
    cx = x0 + spine / 2.0
    c.saveState()
    c.translate(cx, y0 + th / 2.0)
    c.rotate(90)
    c.setFillColor(ink)
    # Title then author along the spine (KDP allows spine text at ~100+ pages).
    c.setFont(font[2], min(spine * 0.62 / inch * 18, 15))
    c.drawCentredString(th * 0.12, -spine * 0.16, title)
    c.setFont(font[0], min(spine * 0.5 / inch * 18, 12))
    c.drawCentredString(-th * 0.30, -spine * 0.16, author)
    c.restoreState()
    # tiny diamond near the top of the spine
    c.setFillColor(accent)
    decorations._diamond(c, cx, y0 + th - 0.5 * inch, max(1.5, spine * 0.12))

    # The publisher's signum at the foot of the spine, upright (as a publisher's
    # mark is), as wide as the spine allows and kept clear of the author's name,
    # which runs up the spine from just above it.
    variant = _signum_variant(logo, bg)
    if variant:
        bottom = y0 + _SIGNUM_FOOT
        a_size = min(spine * 0.5 / inch * 18, 12)
        author_low = y0 + th / 2.0 - th * 0.30 - stringWidth(author, font[0], a_size) / 2.0
        width = _signum_width(spine, author_low - _SIGNUM_GAP - bottom,
                              signum_aspect(variant))
        if width:
            _draw_signum(c, cx, bottom, width, variant)
            c.setKeywords(SIGNUM_MARK)


def stamp_signum(cover_pdf: str, interior_pdf: str, *, logo: str = "auto",
                 out_path: str | None = None, force: bool = False) -> dict:
    """Add the signum to the spine of a finished wraparound cover.

    The cover is not rebuilt: its spine width is read back from its own size
    and the interior's trim (`interior_pdf`'s page size), the existing spine
    text is found on the page and cleared, and the signum is stamped as a
    vector overlay. Returns what was done, with an "action" of stamped /
    skipped and a reason.
    """
    import os
    import fitz                                    # PyMuPDF

    res = {"cover": cover_pdf, "action": "skipped", "reason": ""}
    doc = fitz.open(cover_pdf)
    page = doc[0]
    if SIGNUM_MARK in (doc.metadata.get("keywords") or "") and not force:
        res["reason"] = "already has a signum"
        return res
    inner = fitz.open(interior_pdf)[0].rect
    tw, th = inner.width, inner.height
    bleed = BLEED * 72
    W, H = page.rect.width, page.rect.height
    if abs(H - (th + 2 * bleed)) > 3:
        res["reason"] = (f"cover height {H / 72:.2f} in does not match the interior's "
                         f"trim {th / 72:.2f} in + bleed")
        return res
    spine = W - 2 * bleed - 2 * tw
    res["spine_in"] = round(spine / 72, 3)
    if spine < 0.18 * 72:
        res["reason"] = f"spine {spine / 72:.2f} in is too thin"
        return res

    sx0 = bleed + tw
    zone = fitz.Rect(sx0, 0, sx0 + spine, H)
    # Lowest existing text on the spine (the author's name, which runs up it).
    low_text = 0.0
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                r = fitz.Rect(span["bbox"])
                if span["text"].strip() and zone.intersects(r):
                    low_text = max(low_text, r.y1)
    # y runs down in PyMuPDF, up in ReportLab.
    bottom = bleed + _SIGNUM_FOOT
    text_edge_up = (H - low_text) if low_text else (bleed + 0.2 * 72)
    room = text_edge_up - _SIGNUM_GAP - bottom

    # Light or dark spine: sampled from the page just beside the signum's place.
    probe = fitz.Rect(sx0 + 2, H - bleed - 0.9 * 72, sx0 + spine - 2, H - bleed - 0.2 * 72)
    pix = page.get_pixmap(matrix=fitz.Matrix(0.5, 0.5), clip=probe, colorspace=fitz.csRGB)
    s = pix.samples
    n = max(1, len(s) // 3)
    lum = sum(0.2126 * s[i] + 0.7152 * s[i + 1] + 0.0722 * s[i + 2]
              for i in range(0, len(s) - 2, 3)) / n / 255.0
    variant = _signum_variant(logo, Color(lum, lum, lum))
    if variant is None:
        res["reason"] = "spine_logo is none"
        return res
    width = _signum_width(spine, room, signum_aspect(variant))
    if not width:
        if spine * 0.72 < _SIGNUM_MIN:
            res["reason"] = f"spine {spine / 72:.2f} in is too thin for a legible signum"
        else:
            res["reason"] = (f"only {max(room, 0) / 72:.2f} in above the foot: the spine "
                             "text leaves no room for a legible signum")
        return res

    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="signum-")
    try:
        ov = os.path.join(tmp, "ov.pdf")
        c = canvas.Canvas(ov, pagesize=(W, H))
        _draw_signum(c, sx0 + spine / 2.0, bottom, width, variant)
        c.showPage()
        c.save()
        overlay = fitz.open(ov)
        page.show_pdf_page(page.rect, overlay, 0, overlay=True)
        overlay.close()                    # Windows holds the file until closed
        meta = dict(doc.metadata or {})
        kw = (meta.get("keywords") or "").strip()
        meta["keywords"] = (kw + " " + SIGNUM_MARK).strip()
        doc.set_metadata(meta)
        tmp_out = os.path.join(tmp, "out.pdf")
        doc.save(tmp_out, garbage=3, deflate=True)
        doc.close()
        shutil.copyfile(tmp_out, out_path or cover_pdf)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res.update(action="stamped", variant=variant, width_in=round(width / 72, 3),
               reason="")
    return res


def _draw_back(c, x0, y0, tw, th, *, blurb, motif, font, accent, ink, publisher):
    _ornament_frame(c, x0, y0, tw, th, accent, 0.45 * inch)
    cx = x0 + tw / 2.0
    _draw_emblem(c, {**motif, "emblem": motif.get("back_emblem")},
                 cx, y0 + th - 1.5 * inch, 0.95 * inch)
    if blurb:
        style = ParagraphStyle("blurb", fontName=font[0], fontSize=12.5,
                               leading=18, alignment=TA_CENTER, textColor=ink)
        fw, fh = tw - 1.6 * inch, th * 0.42
        frame = Frame(x0 + 0.8 * inch, y0 + th * 0.34, fw, fh, showBoundary=0)
        frame.addFromList([Paragraph(blurb, style)], c)
    # Publisher above the (reserved) barcode zone
    if publisher:
        c.setFont(font[0], 11)
        c.setFillColor(accent)
        c.drawCentredString(cx, y0 + 1.5 * inch, publisher)
    # Keep the bottom-right ~2x1.2in clear for the KDP barcode (no drawing there).


def render_cover(out_path: str, *, style: str = DEFAULT_COVER_STYLE,
                 title: str, author: str, src_lang: str,
                 tgt_lang: str, trim, pages: int, paper: str = "white",
                 font_spec: FontSpec | None = None, background: str = "#f4ead5",
                 accent: str | None = None, blurb: str = "",
                 publisher: str = "", edition_line: str | None = None,
                 spine_logo: str | None = "auto",
                 emblem: str | None = None) -> tuple[str, tuple]:
    full_w, full_h, spine = cover_dimensions(trim, pages, paper)
    W, H = full_w * inch, full_h * inch
    font = fonts.register(font_spec.family if font_spec else None,
                          {"regular": getattr(font_spec, "regular", None),
                           "italic": getattr(font_spec, "italic", None),
                           "bold": getattr(font_spec, "bold", None)} if font_spec else None)
    # Opened in the cover's own font: ReportLab otherwise writes Helvetica into
    # the page as its default, unembedded, and KDP rejects a cover for that.
    c = canvas.Canvas(out_path, pagesize=(W, H), initialFontName=font[0])
    motif = _motif_for(src_lang, accent, emblem)
    accent_color = HexColor(motif["color"])
    ink = HexColor("#241f1a")
    bg = HexColor(background)

    c.setFillColor(bg)
    c.rect(0, 0, W, H, fill=1, stroke=0)

    bleed = BLEED * inch
    tw, th = trim[0] * inch, trim[1] * inch
    spine_pt = spine * inch
    y0 = bleed
    back_x0 = bleed
    spine_x0 = bleed + tw
    front_x0 = bleed + tw + spine_pt

    _draw_back(c, back_x0, y0, tw, th, blurb=blurb, motif=motif, font=font,
               accent=accent_color, ink=ink, publisher=publisher)
    _draw_spine(c, spine_x0, y0, spine_pt, th, title=title, author=author,
                motif=motif, font=font, accent=accent_color, ink=ink, bg=bg,
                logo=spine_logo)
    _draw_front(c, front_x0, y0, tw, th, style=style, title=title, author=author,
                src_lang=src_lang, tgt_lang=tgt_lang, motif=motif, font=font,
                accent=accent_color, ink=ink, edition_line=edition_line)

    c.showPage()
    c.save()
    return out_path, (full_w, full_h, spine)


def render_ebook_cover(out_path: str, *, style: str = DEFAULT_COVER_STYLE,
                       title: str, author: str, src_lang: str,
                       tgt_lang: str, trim, font_spec: FontSpec | None = None,
                       background: str = "#f4ead5", accent: str | None = None,
                       dpi: int = 400, edition_line: str | None = None,
                       emblem: str | None = None) -> str:
    """Render just the front-cover panel (no spine/back/bleed) as a PNG, for EPUB.

    Reuses _draw_front so the ebook cover matches the print wraparound's
    per-language motif. Requires PyMuPDF (see requirements-epub.txt) to
    rasterize the single-page PDF.
    """
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError(
            "render_ebook_cover needs PyMuPDF: pip install -r requirements-epub.txt"
        ) from exc

    tw, th = trim[0] * inch, trim[1] * inch
    font = fonts.register(font_spec.family if font_spec else None,
                          {"regular": getattr(font_spec, "regular", None),
                           "italic": getattr(font_spec, "italic", None),
                           "bold": getattr(font_spec, "bold", None)} if font_spec else None)
    motif = _motif_for(src_lang, accent, emblem)
    accent_color = HexColor(motif["color"])
    ink = HexColor("#241f1a")
    bg = HexColor(background)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_pdf = str(Path(tmp) / "front.pdf")
        c = canvas.Canvas(tmp_pdf, pagesize=(tw, th), initialFontName=font[0])
        c.setFillColor(bg)
        c.rect(0, 0, tw, th, fill=1, stroke=0)
        _draw_front(c, 0, 0, tw, th, style=style, title=title, author=author,
                    src_lang=src_lang, tgt_lang=tgt_lang, motif=motif, font=font,
                    accent=accent_color, ink=ink, edition_line=edition_line)
        c.showPage()
        c.save()

        doc = fitz.open(tmp_pdf)
        pix = doc[0].get_pixmap(dpi=dpi)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        pix.save(out_path)
        doc.close()
    return out_path
