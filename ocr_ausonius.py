#!/usr/bin/env python
"""Ausonius (and Paulinus of Pella) from H. G. Evelyn-White's Loeb, 1919/1921.

Both volumes are on archive.org from the University of Toronto's copies:
`deciausonius01ausouoft` (Books I-XVII) and `ausoniuswithengl02ausouoft`
(Books XVIII-XX, the doubtful pieces, and Paulinus' Eucharisticus). A Loeb
prints the Latin on the left-hand page and the English facing it, and both
sides number every piece ("III. -- ORATIO" / "III. -- THE PRAYER"), so the
pairing here is exact by page and by piece; the aligner only works inside one
piece, as with Sidonius.

The item's own text layer reads the English well and the Latin badly ("quern"
for quem, "nee" for nec, "boiiarum"), so the Latin pages are read again with
Tesseract's Latin model. That reading is better on body text and worse on
small capitals, headings and line numbers, so the two are merged a word at a
time: where the two disagree, the one that is a Latin word (in a word list
made from the classical and late-antique Latin of the sibling `latin` repo's
corpus) wins, and the text layer otherwise. Page structure -- running heads,
footnotes, headings -- always comes from the text layer's line boxes.

    python ocr_ausonius.py            # fetch, OCR (cached), write input/ausonius.json
    python ocr_ausonius.py --report   # the same, and print what the merge changed

Downloads go to cache/ausonius/, OCR to cache/ausonius/ocr/<item>/.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import statistics
import subprocess
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "ausonius"
TESSDATA = ROOT / "cache" / "tessdata"
CORPUS = ROOT.parent / "latin" / "data" / "corpus.db"
LEXICON = ROOT / "cache" / "latin_lexicon.txt"
EN_LEXICON = ROOT / "cache" / "english_lexicon.txt"
OUT = ROOT / "input" / "ausonius.json"

# (item, first Latin leaf, last Latin leaf). Leaves are the 1-based page
# objects of the item's _djvu.xml, which are also the numbers of its JP2
# files; the Latin is on every even leaf of the range and the English on the
# odd leaf after it.
ITEMS = [
    ("deciausonius01ausouoft", 52, 430),
    ("ausoniuswithengl02ausouoft", 12, 300),
    ("ausoniuswithengl02ausouoft", 314, 360),
]


# --- fetching ---------------------------------------------------------------

def fetch(item: str) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in (f"{item}_djvu.xml", f"{item}_jp2.zip"):
        dst = CACHE / name
        if dst.exists():
            continue
        part = dst.with_suffix(".part")
        subprocess.run(["curl", "-sL", "-m", "3600", "-o", str(part),
                        f"https://archive.org/download/{item}/{name}"], check=True)
        part.rename(dst)


# --- the text layer ---------------------------------------------------------

@dataclass
class Line:
    words: list[str]
    h: float        # median word height
    top: int
    bottom: int
    left: int
    right: int

    @property
    def text(self) -> str:
        return " ".join(self.words)


def xml_pages(item: str) -> list[list[Line]]:
    out: list[list[Line]] = []
    for _, el in ET.iterparse(CACHE / f"{item}_djvu.xml", events=("end",)):
        if el.tag != "OBJECT":
            continue
        lines = []
        for ln in el.iter("LINE"):
            ws = [w for w in ln.iter("WORD") if (w.text or "").strip()]
            if not ws:
                continue
            boxes = [tuple(map(int, w.get("coords").split(",")[:4])) for w in ws]
            # coords are left, bottom, right, top
            lines.append(Line(words=[w.text.strip() for w in ws],
                              h=statistics.median(b[1] - b[3] for b in boxes),
                              top=min(b[3] for b in boxes), bottom=max(b[1] for b in boxes),
                              left=min(b[0] for b in boxes), right=max(b[2] for b in boxes)))
        out.append(lines)
        el.clear()
    return out


# --- the second reading ------------------------------------------------------

def page_png(item: str, leaf: int) -> Path:
    dst = CACHE / "pages" / item / f"p{leaf:04d}.png"
    if not dst.exists():
        from PIL import Image
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(CACHE / f"{item}_jp2.zip") as z:
            data = z.read(f"{item}_jp2/{item}_{leaf:04d}.jp2")
        tmp = dst.with_suffix(".tmp")
        Image.open(io.BytesIO(data)).convert("L").save(tmp, format="PNG")
        tmp.rename(dst)
    return dst


def tsv_path(item: str, leaf: int, lang: str) -> Path:
    return CACHE / "ocr" / item / ("" if lang == "lat" else lang) / f"p{leaf:04d}.tsv"


def ocr_leaf(item: str, leaf: int, lang: str, exe: str) -> None:
    dst = tsv_path(item, leaf, lang)
    if dst.exists() and dst.stat().st_size > 0:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    img = page_png(item, leaf)
    # `-c tessedit_create_tsv=1` rather than the `tsv` config, which lives in
    # the stock tessdata folder that --tessdata-dir hides.
    r = subprocess.run([exe, str(img), "stdout", "--tessdata-dir", str(TESSDATA),
                        "-l", lang, "--psm", "4", "-c", "tessedit_create_tsv=1"],
                       capture_output=True)
    dst.write_text(r.stdout.decode("utf-8"), encoding="utf-8")


def run_ocr() -> None:
    from book_creator import ocr
    exe = ocr.tesseract_exe()
    if not exe:
        raise SystemExit("tesseract not found")
    todo = [(item, leaf + side, lang) for item, a, b in ITEMS for leaf in range(a, b + 1, 2)
            for side, lang in ((0, "lat"), (1, "eng"))]
    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for _ in ex.map(lambda t: ocr_leaf(t[0], t[1], t[2], exe), todo):
            done += 1
            if done % 100 == 0:
                print(f"ocr {done}/{len(todo)}", file=sys.stderr, flush=True)


@dataclass
class TLine:
    words: list[str]
    top: int
    bottom: int


def tess_lines(item: str, leaf: int, lang: str) -> list[TLine]:
    path = tsv_path(item, leaf, lang)
    if not path.exists() or path.stat().st_size == 0:
        return []
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8")),
                               delimiter="\t", quoting=csv.QUOTE_NONE))
    lines: dict[tuple, TLine] = {}
    for r in rows:
        if r["level"] != "5" or not (r["text"] or "").strip():
            continue
        key = (r["block_num"], r["par_num"], r["line_num"])
        top, h = int(r["top"]), int(r["height"])
        tl = lines.setdefault(key, TLine([], top, top + h))
        tl.words.append(r["text"].strip())
        tl.top, tl.bottom = min(tl.top, top), max(tl.bottom, top + h)
    return list(lines.values())


# --- Latin word list --------------------------------------------------------

def norm(w: str) -> str:
    w = re.sub(r"[^a-zA-Z]", "", w).lower()
    return w.replace("v", "u").replace("j", "i")


def lexicon() -> Counter:
    """How often each (u/i-normalised) word form occurs in the latin repo's
    corpus, every period of it: medieval OCR has its own errors, but a misreading
    is always far rarer there than the word it stands for ("nee" 5k, "nec" 190k)."""
    if not LEXICON.exists():
        c = sqlite3.connect(f"file:{CORPUS}?mode=ro", uri=True)
        counts: Counter = Counter()
        for (t,) in c.execute("select latin_text from segments"):
            counts.update(norm(w) for w in re.findall(r"[A-Za-z]+", t or ""))
        LEXICON.parent.mkdir(parents=True, exist_ok=True)
        LEXICON.write_text("\n".join(f"{w}\t{n}" for w, n in counts.items() if n >= 2 and w),
                           encoding="utf-8")
    return _read_counts(LEXICON)


def norm_en(w: str) -> str:
    return re.sub(r"[^a-zA-Z]", "", w).lower()


def english_lexicon() -> Counter:
    """The same for English, from the corpus' English side."""
    if not EN_LEXICON.exists():
        c = sqlite3.connect(f"file:{CORPUS}?mode=ro", uri=True)
        counts: Counter = Counter()
        for (t,) in c.execute("select english_text from segments where english_text is not null"):
            counts.update(norm_en(w) for w in re.findall(r"[A-Za-z]+", t))
        EN_LEXICON.write_text("\n".join(f"{w}\t{n}" for w, n in counts.items() if n >= 2 and w),
                              encoding="utf-8")
    return _read_counts(EN_LEXICON)


def _read_counts(path: Path) -> Counter:
    out: Counter = Counter()
    for ln in path.read_text(encoding="utf-8").splitlines():
        w, n = ln.split("\t")
        out[w] = int(n)
    return out


# --- merging the two readings of a Latin line --------------------------------

CHANGES: Counter = Counter()


def merge_line(xml_words: list[str], tess: list[str], lex: Counter, nf=norm) -> list[str]:
    a = [nf(w) for w in xml_words]
    b = [nf(w) for w in tess]
    out = list(xml_words)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace" or i2 - i1 != j2 - j1:
            continue
        for i, j in zip(range(i1, i2), range(j1, j2)):
            x, y = a[i], b[j]
            # Tesseract's word wins only when it is far the commoner Latin.
            if not x or not y or x == y or lex[y] < 20 * lex[x] + 5:
                continue
            # A misreading of the same word, not another word or a fragment.
            if len(y) < 2 or re.search(r"\d", tess[j]) \
                    or SequenceMatcher(None, x, y).ratio() < 0.5:
                continue
            # Same word, read differently: keep the text layer's punctuation
            # around the letters Tesseract read.
            m = re.match(r"^(\W*)(.*?)(\W*)$", xml_words[i])
            core = re.sub(r"^\W+|\W+$", "", tess[j])
            first = m.group(2)[:1]
            if first in "l1|" and core[:1].isupper():
                pass  # "lulius" was Iulius: the l is a misread capital I
            elif first.isalpha():
                core = (core[:1].upper() if first.isupper() else core[:1].lower()) + core[1:]
            out[i] = m.group(1) + core + m.group(3)
            CHANGES[(xml_words[i], out[i])] += 1
    return out


def merged(item: str, leaf: int, lines: list[Line], lex: Counter, lang: str) -> list[Line]:
    """The text layer's lines, with the words Tesseract read better put in."""
    tl = tess_lines(item, leaf, lang)
    nf = norm if lang == "lat" else norm_en
    grc: list[TLine] | None = None
    out = []
    for ln in lines:
        words = ln.words
        best = overlapping(ln, tl)
        if best is not None:
            words = merge_line(ln.words, best.words, lex, nf)
        if lang == "lat" and looks_greek(words, lex):
            # Ausonius writes some letters and epigrams in Greek, which both
            # Latin readings turn to garbage: read that page with the Greek
            # model too, and take its line where it has Greek letters.
            if grc is None:
                from book_creator import ocr
                ocr_leaf(item, leaf, "grc+lat", ocr.tesseract_exe())
                grc = tess_lines(item, leaf, "grc+lat")
            g = overlapping(ln, grc)
            if g is not None and sum(1 for c in " ".join(g.words) if "Ͱ" <= c <= "Ͽ"
                                     or "ἀ" <= c <= "῿") >= 5:
                words = g.words
        out.append(Line(words, ln.h, ln.top, ln.bottom, ln.left, ln.right))
    return out


def overlapping(ln: Line, tl: list[TLine]) -> TLine | None:
    best, ov = None, 0
    for t in tl:
        o = min(ln.bottom, t.bottom) - max(ln.top, t.top)
        if o > ov:
            best, ov = t, o
    return best if best is not None and ov > 0.4 * (ln.bottom - ln.top) else None


def looks_greek(words: list[str], lex: Counter) -> bool:
    """A line neither reading makes into Latin, with the marks Greek letters
    are misread as (/ \\ ( ) € ^ and odd capitals inside words)."""
    ws = [norm(w) for w in words]
    ws = [w for w in ws if len(w) > 1]
    if len(ws) < 3:
        return False
    known = sum(lex[w] >= 5 for w in ws) / len(ws)
    marks = sum(1 for w in words for c in w if c in "/\\()€^{}<>@$") + \
        sum(1 for w in words if re.search(r"[a-z][A-Z]", w))
    return known < 0.5 and marks >= 2


# --- page structure ----------------------------------------------------------

ROMAN = r"[IVXLC][IVXLCl1]*"
HEAD = re.compile(rf"^\W{{0,3}}({ROMAN})\s*[.,^]?\s*[—–-]+\s*(\S.*)$")
# The number misread ("in." for III., "v.-" for V.) or with no dash: only
# taken when the line is set centred.
HEADX = re.compile(r"^\W{0,3}([IVXLCivxlc][IVXLCivxlcl1|]*)\s*[.,^']?\s*[—–-]+\s*(\S.*)$")
HEAD2 = re.compile(rf"^\W{{0,3}}({ROMAN})\.\s+([A-Z<].*)$")
BOOK = re.compile(r"^\s*(LIBER|BOOK)\s+([IVXLC1l]+)\b", re.I)


def is_caps(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) >= 0.7 * len(letters)


EN_WORDS = set("the and of to that with his for was which this by from as he it be are or "
               "see literally i.e. cp. e.g. ed. sc. lit. viz. probably".split())
LA_WORDS = set("et est non ad cum quae qui quod nec sed per ut atque tibi mihi te me iam quam "
               "quem sic nunc hic haec tu ego".split())


def english_tail(lines: list[Line]) -> list[Line]:
    """A Latin page's footnotes are in English: what is left of them after
    strip_page (a note set at body size, or run over from the page before)
    is cut from the first English line in the lower half of the page."""
    for i in range(len(lines) // 2, len(lines)):
        ws = [w.lower().strip(".,;:()\"'") for w in lines[i].words]
        en = sum(w in EN_WORDS for w in ws)
        la = sum(w in LA_WORDS for w in ws)
        if en >= 2 and en > 2 * la:
            return lines[:i]
        # A textual note ("1 fama, MSS. (and Peiper)."): a line of verse
        # never opens on a number.
        if re.match(r"^[\d*†]{1,2}\s+\S", lines[i].text) and i > 0:
            return lines[:i]
        # Or one whose number was lost, by the editors it cites.
        if re.search(r"\b(?:MSS?|Peiper|Scaliger|Avantius|Toll|Vinet|Ugoletus|Accursius)\b",
                     lines[i].text):
            return lines[:i]
    return lines


def strip_page(lines: list[Line]) -> list[Line]:
    """Drop the running head, the page number and signature at the foot, and
    the footnotes."""
    if not lines:
        return lines
    body_h = statistics.median(l.h for l in lines) if lines else 0
    # Running head: the first line, in capitals, when it is not a heading.
    if lines and is_caps(lines[0].text) and not HEAD.match(lines[0].text) \
            and not BOOK.match(lines[0].text):
        lines = lines[1:]
    # Foot of the page: page number, signature ("VOL. I. c"), stray marks.
    while lines and (re.fullmatch(r"[\W\d*]{1,6}", lines[-1].text.replace(" ", ""))
                     or re.match(r"^VOL\.?\s", lines[-1].text, re.I)):
        lines = lines[:-1]
    # Footnotes: the last run of small lines, opening on a note number.
    if len(lines) > 2:
        hs = [l.h for l in lines]
        body_h = statistics.median(hs)
        cut = None
        for i in range(len(lines) - 1, max(len(lines) - 14, 0), -1):
            if lines[i].h > 0.93 * body_h:
                break
            if re.match(r"^[\d*†‡§ilI]{1,2}\b|^\d", lines[i].text) and lines[i].h <= 0.9 * body_h:
                cut = i
        if cut is not None:
            lines = lines[:cut]
    # Footnotes the line heights miss (the OCR boxes are too noisy to show the
    # smaller type): a block below a wider gap than the page's line spacing,
    # that opens on a note number or is set closer than the text.
    if len(lines) > 4:
        pitch = statistics.median(b.top - a.top for a, b in zip(lines, lines[1:])
                                  if b.top > a.top)
        dens = statistics.median(_density(l) for l in lines)
        cut = None
        for i in range(len(lines) - 1, len(lines) // 3, -1):
            if lines[i].top - lines[i - 1].top <= 1.3 * pitch:
                continue
            below = lines[i:cut]
            noted = re.match(r"^[\d*†‡§]{1,2}\s+\S", below[0].text)
            dense = statistics.mean(_density(l) for l in below) > 1.12 * dens
            if noted or dense:
                cut = i
            else:
                break
        if cut is not None:
            lines = lines[:cut]
    return lines


def _density(ln: Line) -> float:
    return 1000 * len(ln.text) / max(1, ln.right - ln.left)


@dataclass
class Part:
    """What one page contributes: lines before its first heading (they carry
    on the piece from the page before), then each heading with its lines."""
    book: list[str] | None = None        # title lines of a new book, if it opens here
    lead: list[Line] = field(default_factory=list)
    pieces: list[tuple[str, list[Line]]] = field(default_factory=list)


def centred(ln: Line, lo: int, hi: int) -> bool:
    """Set in the middle of the measure: indented well in, and by about as
    much on the right as on the left (an indented pentameter is not)."""
    if not ln.right or hi <= lo:
        return False
    left, right = ln.left - lo, hi - ln.right
    return left > 80 and right > 80 and abs(left - right) < 0.15 * (hi - lo)


def is_head(ln: Line, lo: int = 0, hi: int = 0) -> bool:
    """A piece's heading: its number and a dash, then a title with a word in
    capitals ("VI. -- Locus ORDINANDI COQUI") or set centred, as the second
    volume's small capitals are ("II. -- AusoNius TO Symmachus"); or, centred,
    a number with no dash ("II. AUSONIUS SyM MACHO")."""
    s = ln.text
    if len(s) >= 100:
        return False
    if HEAD.match(s):
        return True
    return bool(HEADX.match(s) or HEAD2.match(s)) and centred(ln, lo, hi)


def parse_page(lines: list[Line]) -> Part:
    part = Part()
    if not lines:
        return part
    lefts = sorted(l.left for l in lines)
    # The measure's right edge, from lines that do not end on a line number.
    rights = [l.right for l in lines if not re.search(r"\d$", l.text)] or [l.right for l in lines]
    lo, hi = lefts[len(lefts) // 4], max(rights)
    i = 0
    # A book's opening page: LIBER II / EPHEMERIS / ID EST / ...
    while i < len(lines) and not BOOK.match(lines[i].text) and i < 4 and is_caps(lines[i].text) \
            and not HEAD.match(lines[i].text):
        i += 1  # "D. MAGNI AUSONII OPUSCULA" and the like
    if i < len(lines) and BOOK.match(lines[i].text):
        m = BOOK.match(lines[i].text)
        title = [m.group(2)]
        i += 1
        # The title block, and the unnumbered headings under it ("PREFACE
        # IN PROSE", "AUSONIUS TO HIS SON GREGORIUS, GREETING"): left out.
        while i < len(lines) and is_caps(lines[i].text) and not is_head(lines[i], lo, hi):
            title.append(lines[i].text)
            i += 1
        part.book = title
    else:
        i = 0
    cur: list[Line] = part.lead
    while i < len(lines):
        ln = lines[i]
        if is_head(ln, lo, hi):
            head = ln.text
            # A heading set on two or three lines: the rest centred too.
            while i + 1 < len(lines) and not is_head(lines[i + 1], lo, hi) \
                    and len(lines[i + 1].text) > 3 \
                    and (centred(lines[i + 1], lo, hi) and centred(ln, lo, hi)
                         or is_caps(lines[i + 1].text) and head.rstrip().endswith(("-", ","))):
                i += 1
                head = head.rstrip("-") + ("" if head.endswith("-") else " ") + lines[i].text
            cur = []
            part.pieces.append((head, cur))
        else:
            cur.append(ln)
        i += 1
    return part


# --- text cleanup ------------------------------------------------------------

def clean_tokens(s: str) -> str:
    # Note numbers: a digit glued to a word or punctuation, or standing alone.
    s = re.sub(r"(?<=[A-Za-z.,;:!?\"'’”)])[\d]{1,2}(?=\s|$)", "", s)
    s = re.sub(r"(?<=\s)[\d]{1,3}(?=\s|$)", "", s)
    s = re.sub(r"(?<=\s)[*†‡§](?=\s|$)", "", s)
    s = s.replace("„", ",")
    # Marks from the scan: a carat or a stray slash before a note number.
    s = re.sub(r"/\d{1,2}\b|[\^]", "", s)
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def is_prose(lines: list[Line]) -> bool:
    """Prose is set justified and breaks words at the line's end; a line of
    verse never ends in a hyphen. (Flush right edges do not tell them apart:
    hexameters fill the measure too.)"""
    hyph = sum(1 for l in lines if re.search(r"[a-z]-$", l.text.rstrip()))
    return hyph >= max(1, 0.04 * len(lines))


def stray_head(s: str) -> bool:
    """A heading neither side could pair, or a note reference ("ix. 18."),
    left among the lines of a piece."""
    return bool(HEAD.match(s) or HEADX.match(s)
                or re.match(r"^\W{0,3}[a-zA-Z]?[IVXL\\'|]{2,}\.\s*[—–-]", s)
                or re.fullmatch(r"\W*[ivxlc]+\.\s*\d+\.?\W*", s.strip()))


def drop_stray_heads(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    skip_caps = False
    for l in lines:
        if stray_head(l.text):
            skip_caps = True
            continue
        if skip_caps and is_caps(l.text) and len(l.text) < 60:
            continue  # the rest of that heading, on a second line
        skip_caps = False
        out.append(l)
    return out


def drop_lead_caps(s: str) -> str:
    """The end of an unpaired heading left before the text ("BEEN CAUGHT As
    lazy a scribe..."): a run of two or more words in capitals before a
    capitalised word. A Loeb sets only the first word of a piece in capitals."""
    m = re.match(r"^((?:[A-Z][A-Z'’,.;:-]+\s+){2,})(?=[A-Z][a-z])", s)
    return s[m.end():] if m else s


def latin_text(lines: list[Line]) -> tuple[str, bool]:
    lines = drop_stray_heads(lines)
    if not lines:
        return "", False
    prose = is_prose(lines)
    txt = [clean_tokens(l.text) for l in lines]
    txt = [t for t in txt if t]
    if prose:
        s = "\n".join(txt)
        s = re.sub(r"(\w)-\n(\w)", r"\1\2", s)
        return re.sub(r"\s*\n\s*", " ", s), False
    return "\n".join(txt), True


def english_text(lines: list[Line]) -> str:
    lines = drop_stray_heads(lines)
    if not lines:
        return ""
    lefts = sorted(l.left for l in lines)
    margin = lefts[len(lefts) // 4]
    paras: list[list[str]] = [[]]
    for l in lines:
        t = l.text
        # A new paragraph: indented, after a line that ended a sentence (a
        # line after a broken word is sometimes read as indented).
        prev = paras[-1][-1].rstrip() if paras[-1] else ""
        opens = l.left > margin + 30 and (not prev or re.search(r"[.!?:;\"'”’)\]]$", prev))
        if opens and paras[-1]:
            paras.append([])
        # A paragraph opens on the number of the Latin line it renders.
        t = re.sub(r"^\d{1,3}\s+(?=\S)", "", t) if opens or not paras[-1] else t
        paras[-1].append(t)
    out = []
    for p in paras:
        s = "\n".join(p)
        s = re.sub(r"(\w)-\n(\w)", r"\1\2", s)
        s = re.sub(r"\s*\n\s*", " ", s)
        s = clean_tokens(s)
        if s:
            out.append(s)
    return "\n\n".join(out)


SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or",
         "the", "to", "upon", "with", "his", "her", "et", "ad", "de", "in", "ex", "cum", "est"}


def title_case(s: str, num: str = "") -> str:
    """A heading in capitals or small capitals, in title case, numbered with
    `num` (the piece number both sides agreed on) in place of its own."""
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    m = HEAD.match(s) or HEADX.match(s) or HEAD2.match(s)
    rest = m.group(2) if m else s
    num = num or (piece_num(s) if m else "")
    # Note numbers and marks from the scan.
    rest = re.sub(r"[\^*\\|<>{}_~]", "", rest)
    rest = re.sub(r"(?<=[A-Za-z,.;:])\d{1,2}\b", "", rest)
    rest = re.sub(r"\s+([,.;:])", r"\1", rest).strip(" -—,")
    words = []
    for i, w in enumerate(rest.split(" ")):
        lw = w.lower()
        if re.fullmatch(r"[IVXLC]+\.?", w) and i > 0:
            words.append(w)
        elif i and lw in SMALL:
            words.append(lw)
        else:
            words.append(lw[:1].upper() + lw[1:])
    t = " ".join(words)
    return f"{num}. {t}" if num else t


# --- assembling the book -----------------------------------------------------

# Chapter titles. The books' own title blocks run on into subtitles and
# dedications, so the titles are given here; Evelyn-White's numbering.
BOOKS = {
    "I": ("Praefatiunculae", "Prefatory Pieces"),
    "II": ("Ephemeris", "The Daily Round"),
    "III": ("Domestica", "Personal Poems"),
    "IV": ("Parentalia", "Parentalia"),
    "V": ("Commemoratio Professorum Burdigalensium", "The Professors of Bordeaux"),
    "VI": ("Epitaphia Heroum qui Bello Troico Interfuerunt",
           "Epitaphs on the Heroes of the Trojan War"),
    "VII": ("Eclogarum Liber", "The Eclogues"),
    "VIII": ("Cupido Cruciatur", "Cupid Crucified"),
    "IX": ("Bissula", "Bissula"),
    "X": ("Mosella", "The Moselle"),
    "XI": ("Ordo Urbium Nobilium", "The Order of Famous Cities"),
    "XII": ("Technopaegnion", "The Technopaegnion"),
    "XIII": ("Ludus Septem Sapientum", "The Masque of the Seven Sages"),
    "XIV": ("De XII Caesaribus", "The Twelve Caesars"),
    "XV": ("Libri de Fastis Conclusio", "Conclusion of the Book of Annals"),
    "XVI": ("Griphus Ternarii Numeri", "A Riddle of the Number Three"),
    "XVII": ("Cento Nuptialis", "A Nuptial Cento"),
    "XVIII": ("Epistularum Liber", "The Epistles"),
    "XIX": ("Epigrammata de Diversis Rebus", "Epigrams on Various Matters"),
    "XX": ("Gratiarum Actio pro Consulatu", "The Thanksgiving for his Consulship"),
    "APP": ("Appendix Ausoniana", "Appendix: Pieces Ascribed to Ausonius"),
    "PAUL": ("Paulini Pellaei Eucharisticos", "Paulinus of Pella: The Eucharisticus"),
}
# Leaves where a part opens without a LIBER/BOOK line.
FORCED = {("ausoniuswithengl02ausouoft", 282): "APP",
          ("ausoniuswithengl02ausouoft", 314): "PAUL"}


def roman(s: str) -> str:
    return s.upper().replace("L", "L").replace("1", "I").replace("|", "I")


def piece_num(h: str) -> str:
    n = (HEAD.match(h) or HEADX.match(h) or HEAD2.match(h)).group(1)
    return n.upper().replace("1", "I").replace("|", "I")


@dataclass
class Side:
    """One side of one book: the text before its first numbered piece, then
    the pieces in order."""
    key: str
    lead: list[Line] = field(default_factory=list)
    pieces: list[tuple[str, list[Line]]] = field(default_factory=list)


def gather(parts: list[tuple[str | None, Part]]) -> list[Side]:
    books: list[Side] = []
    for key, part in parts:
        if key is not None or not books:
            books.append(Side(key or "?"))
        bk = books[-1]
        (bk.pieces[-1][1] if bk.pieces else bk.lead).extend(part.lead)
        bk.pieces.extend((h, list(ls)) for h, ls in part.pieces)
    return books


def pair_pieces(la: Side, en: Side, log: list[str]) -> list[tuple]:
    """Pair the two sides' pieces by their numbers, in order. A piece numbered
    on one side only is run into the piece before it on that side, without
    its heading (which has nothing to face)."""
    a = [piece_num(h) for h, _ in la.pieces]
    b = [piece_num(h) for h, _ in en.pieces]
    sm = SequenceMatcher(None, a, b, autojunk=False)
    keep_a, keep_b = set(), set()
    for blk in sm.get_matching_blocks():
        keep_a.update(range(blk.a, blk.a + blk.size))
        keep_b.update(range(blk.b, blk.b + blk.size))
    if len(keep_a) < len(a) or len(keep_b) < len(b):
        log.append(f"book {la.key}: unpaired Latin {[a[i] for i in range(len(a)) if i not in keep_a]}"
                   f", English {[b[i] for i in range(len(b)) if i not in keep_b]}")

    def fold(side: Side, keep: set[int]) -> tuple[list[Line], list[tuple[str, list[Line]]]]:
        lead = list(side.lead)
        out: list[tuple[str, list[Line]]] = []
        for i, (h, ls) in enumerate(side.pieces):
            if i in keep:
                out.append((h, list(ls)))
            else:
                (out[-1][1] if out else lead).extend(ls)
        return lead, out

    la_lead, la_p = fold(la, keep_a)
    en_lead, en_p = fold(en, keep_b)
    return [(None, la_lead, None, en_lead)] + [(lh, ll, eh, el) for (lh, ll), (eh, el)
                                               in zip(la_p, en_p)]


def build(report: bool = False) -> dict:
    lex, en_lex = lexicon(), english_lexicon()
    log: list[str] = []
    la_parts: list[tuple[str | None, Part]] = []
    en_parts: list[tuple[str | None, Part]] = []
    loaded: dict[str, list[list[Line]]] = {}
    for item, a, b in ITEMS:
        if item not in loaded:
            loaded[item] = xml_pages(item)
        pages = loaded[item]
        for leaf in range(a, b + 1, 2):
            la = parse_page(english_tail(strip_page(merged(item, leaf, pages[leaf - 1], lex, "lat"))))
            en = parse_page(strip_page(merged(item, leaf + 1, pages[leaf], en_lex, "eng")))
            forced = FORCED.get((item, leaf))
            la_key = forced or (roman(la.book[0]) if la.book else None)
            en_key = forced or (roman(en.book[0]) if en.book else None)
            if la_key != en_key:
                log.append(f"{item} leaf {leaf}: book opens as {la_key!r} / {en_key!r}")
                la_key = en_key = la_key or en_key
            la_parts.append((la_key, la))
            en_parts.append((en_key, en))
    la_books, en_books = gather(la_parts), gather(en_parts)
    assert [s.key for s in la_books] == [s.key for s in en_books]

    chapters: list[dict] = []
    for la, en in zip(la_books, en_books):
        la_title, en_title = BOOKS.get(la.key, ("", la.key))
        prefix = ("Liber " + la.key + ". ", "Book " + la.key + ". ") \
            if la.key not in ("APP", "PAUL") else ("", "")
        ch = {"title": (f"Book {la.key}: " if prefix[1] else "") + en_title,
              "sections": [{"src": prefix[0] + la_title, "tgt": prefix[1] + en_title,
                            "heading": True}]}
        for lh, ll, eh, el in pair_pieces(la, en, log):
            if lh is not None:
                ch["sections"].append({"src": title_case(lh), "tgt": title_case(eh),
                                       "heading": True})
            src, verse = latin_text(ll)
            src, tgt = drop_lead_caps(src), drop_lead_caps(english_text(el))
            if src or tgt:
                sec = {"src": src, "tgt": tgt}
                if verse:
                    sec["verse"] = True
                ch["sections"].append(sec)
        chapters.append(ch)
    if report:
        for line in log:
            print(line)
        print("most common merge changes:")
        for (x, y), n in CHANGES.most_common(80):
            print(f"  {n:4d}  {x} -> {y}")
    return {"chapters": chapters}



def main() -> int:
    report = "--report" in sys.argv
    for item in dict.fromkeys(i for i, _, _ in ITEMS):
        fetch(item)
    run_ocr()
    data = build(report)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(c["sections"]) for c in data["chapters"])
    print(f"{len(data['chapters'])} chapters, {n} sections -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
