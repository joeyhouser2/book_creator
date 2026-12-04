#!/usr/bin/env python
"""M. R. James, The Apocryphal New Testament (Oxford: Clarendon Press, 1924).

Volume V of the late-antique set: English only.

Text: Wikisource's page-by-page transcription of the 1924 printing
(Index:The Apocryphal New Testament (1924).djvu, a scan of archive.org
apocryphalnewtes0000unse_b9n3, public domain). Wikisource has proofread most of
it; for the pages it has not transcribed yet (most of the Acts, part of the
Assumption) the scan's own text layer is used, re-read with Tesseract and merged
word by word the way ocr_ausonius.py does it.

The book's contents pages give the chapters: one per part or major work, with
James's sub-titles as headings inside. His small-type introductions and notes
are kept and printed small. The indexes cite the 1924 page numbers and are left
out, as is the bibliography.

    python fetch_apocrypha.py fetch     # Wikisource pages -> cache/apocrypha/pages.json
    python fetch_apocrypha.py ocr       # page images + Tesseract for the untranscribed pages
    python fetch_apocrypha.py build     # -> input/apocrypha.json
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "apocrypha"
PAGES = CACHE / "pages.json"
OUT = ROOT / "input" / "apocrypha.json"
API = "https://en.wikisource.org/w/api.php"
PREFIX = "The Apocryphal New Testament (1924).djvu/"
ITEM = "apocryphalnewtes0000unse_b9n3"
UA = {"User-Agent": "book-creator/1.0 (offline book typesetting)"}

# Scan page = printed page + 38. The preface is scan 17-33 (xi-xxvii).
OFFSET = 38
PREFACE = range(17, 34)
BODY = range(1 + OFFSET, 568 + OFFSET + 1)

# (title, first printed page, the heading on that page the chapter opens at)
CHAPTERS = [
    ("Fragments of Early Gospels", 1, "FRAGMENTS OF EARLY GOSPELS"),
    ("Lost Heretical Books, and the Lists of Apocrypha", 19, "LOST HERETICAL BOOKS"),
    ("Gospel Fragments from Manuscripts Found in Recent Years", 25, "FRAGMENTS OF GOSPELS"),
    ("Agrapha: Sayings Ascribed to Jesus", 33, "AGRAPHA"),
    ("Infancy Gospels", 38, "INFANCY GOSPELS"),
    ("The Gospel of Peter", 90, "PASSION GOSPELS"),
    ("The Gospel of Nicodemus, or Acts of Pilate", 94, "GOSPEL OF NICODEMUS"),
    ("The Gospel of Bartholomew", 166, "GOSPEL OF BARTHOLOMEW"),
    ("The Book of John the Evangelist", 187, "BOOK OF JOHN"),
    ("The Assumption of the Virgin", 194, "ASSUMPTION OF THE VIRGIN"),
    ("The Acts of John", 228, "ACTS OF JOHN"),
    ("The Acts of Paul", 270, "ACTS OF PAUL"),
    ("The Acts of Peter", 300, "ACTS OF PETER"),
    ("The Acts of Andrew", 337, "ACTS OF ANDREW"),
    ("The Acts of Thomas", 364, "ACTS OF THOMAS"),
    ("The Secondary Acts", 438, "SECONDARY ACTS"),
    ("Notices of Minor Acts", 469, "MINOR ACTS"),
    ("Epistles", 476, "EPISTLES"),
    ("The Epistle of the Apostles", 485, "EPISTLE OF THE APOSTLES"),
    ("The Apocalypse of Peter", 504, "APOCALYPSES"),
    ("The Apocalypse of Paul", 525, "APOCALYPSE OF PAUL"),
    ("Later Apocalypses: Thomas, the Virgin, Stephen", 555, "APOCALYPSE OF THOMAS"),
]


# --- Wikisource ------------------------------------------------------------------

def api(**params) -> dict:
    # requests, not urllib: Wikimedia answers urllib's client with a 429, and
    # the system certificate store has an expired root for it.
    import requests
    params = {"format": "json", "formatversion": "2", **params}
    for attempt in range(5):
        r = requests.get(API, params=params, headers=UA, timeout=60)
        if r.status_code == 200:
            return r.json()
        time.sleep(5 + 10 * attempt)
    r.raise_for_status()


def titles() -> list[str]:
    out, cont = [], {}
    while True:
        d = api(action="query", list="allpages", apnamespace=104,
                apprefix=PREFIX.replace(" ", "_"), aplimit=500, **cont)
        out += [p["title"] for p in d["query"]["allpages"]]
        if "continue" not in d:
            return out
        cont = {"apcontinue": d["continue"]["apcontinue"]}


def fetch() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    have = json.loads(PAGES.read_text(encoding="utf-8")) if PAGES.exists() else {}
    todo = [t for t in titles() if t not in have]
    print(f"{len(have)} cached, {len(todo)} to fetch")
    for i in range(0, len(todo), 50):
        d = api(action="query", prop="revisions|proofread", rvprop="content",
                rvslots="main", titles="|".join(todo[i:i + 50]))
        for p in d["query"]["pages"]:
            rev = (p.get("revisions") or [{}])[0]
            text = rev.get("slots", {}).get("main", {}).get("content", "")
            have[p["title"]] = {"n": int(p["title"].rsplit("/", 1)[1]),
                                "q": (p.get("proofread") or {}).get("quality"),
                                "text": text}
        PAGES.write_text(json.dumps(have, ensure_ascii=False), encoding="utf-8")
        print(f"  {min(i + 50, len(todo))}/{len(todo)}", flush=True)
        time.sleep(1)


def ws_pages() -> dict[int, dict]:
    return {v["n"]: v for v in json.loads(PAGES.read_text(encoding="utf-8")).values()}


def transcribed(v: dict | None) -> bool:
    """A page Wikisource has text for: proofread (3, 4), or not yet (1, 2)."""
    return bool(v) and v["q"] in (1, 2, 3, 4) and len(v["text"]) > 200


# A block is (kind, text): head1 (a part), head2 (a work), head3 (a section or
# chapter number), para, note (James's small type and footnotes), verse.
Block = tuple[str, str]

SIMPLE = {"…": "…", "longdash": "——", "gap": " ", "—": "—", "'": "’", "=": "=",
          "ditto": "〃", "***": "", "separator": "", "hr": "", "dhr": "", "nop": "",
          "nopt": "", "anchor": "", "brace2": "", "a+": ""}


def _template(m: re.Match) -> str:
    parts = [p.strip() for p in m.group(1).split("|")]
    name, args = parts[0].lower(), [a for a in parts[1:] if "=" not in a or a.startswith("'")]
    if name in ("overfloat left", "left sidenote", "anchor", "ts", "rh", "rvh"):
        return ""
    if name == "fine":
        return "\x02" + (args[-1] if args else "") + "\x03"
    if name == "fine block/s":
        return "\x02"
    if name == "fine block/e":
        return "\x03"
    if name.endswith("/s") or name.endswith("/e"):
        return ""
    if name == "sic":
        return args[0] if args else ""
    if name in SIMPLE and not args:
        return SIMPLE[name]
    return args[-1] if args else SIMPLE.get(name, "")


def _head_level(inner: str) -> int:
    if re.search(r"\{\{\s*(xxl|xxxl|xxxxl)\b", inner):
        return 1
    if re.search(r"\{\{\s*(xl|x-larger|larger)\b", inner):
        return 2
    return 3


def wikitext_blocks(text: str) -> list[Block]:
    t = re.sub(r"(?s)<noinclude>.*?</noinclude>", "", text)
    t = re.sub(r"<section[^>]*/>", "", t)
    # Footnotes: printed small, after the paragraph that cites them.
    notes: list[str] = []

    def ref(m):
        notes.append(m.group(1))
        return f"\x01{len(notes) - 1}\x01"
    t = re.sub(r"(?s)<ref[^>/]*>(.*?)</ref>", ref, t)
    # Headings: a line that is one centred template.
    t = re.sub(r"(?m)^[ \t]*(\{\{\s*(?:xl|xxl|xxxl|larger|x-larger)\s*\|)?"
               r"\{\{\s*(?:c|center)\s*\|(.+?)\}\}(?(1)\}\})[ \t]*$",
               lambda m: f"\n\n\x06{_head_level(m.group(0))}{m.group(2)}\n\n", t)
    t = re.sub(r"(?s)<poem>(.*?)</poem>", lambda m: "\n\n\x07" + m.group(1).strip()
               .replace("\n", "\x08") + "\n\n", t)
    t = re.sub(r"(?s)\{\|.*?\|\}", "", t)          # tables (the contents pages)
    t = _inline(t)
    # Small type can run across paragraphs: cut the text where it starts and stops.
    out: list[Block] = []
    small = False
    for piece in re.split(r"([\x02\x03])", t):
        if piece == "\x02":
            small = True
            continue
        if piece == "\x03":
            small = False
            continue
        for para in re.split(r"\n\s*\n", piece):
            para = para.strip()
            if not para:
                continue
            if para.startswith("\x06"):
                out.append((f"head{para[1]}", _join_lines(para[2:])))
                continue
            if para.startswith("\x07"):
                out.append(("verse", "\n".join(ln.strip() for ln in para[1:].split("\x08")
                                               if ln.strip())))
                continue
            cited = [int(n) for n in re.findall(r"\x01(\d+)\x01", para)]
            para = _join_lines(re.sub(r"\x01\d+\x01", "*", para))
            if para:
                out.append(("note" if small else "para", para))
            for n in cited:
                note = re.sub(r"[\x02\x03]", "", _inline(notes[n]))
                out.append(("note", "* " + _join_lines(note)))
    return out


def _inline(t: str) -> str:
    """Templates, links, bold and italic resolved to plain text."""
    for _ in range(6):                              # innermost templates first
        t2 = re.sub(r"\{\{([^{}]*)\}\}", _template, t)
        if t2 == t:
            break
        t = t2
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"'''?", "", t)
    t = re.sub(r"<br\s*/?>", "\n", t)
    t = re.sub(r"</?(span|small|blockquote|ul|li|div)[^>]*>", "", t)
    import html
    return html.unescape(t.replace("&nbsp;", " "))


def _join_lines(s: str) -> str:
    """A paragraph's lines as one, mending words a hard line-break hyphenated."""
    s = re.sub(r"(\w)-\s*\n\s*(\w)", lambda m: m.group(1) + "\x09" + m.group(2), s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"(\w+)\x09(\w+)", _dehyphen, s)


def _dehyphen(m: re.Match) -> str:
    a, b = m.group(1), m.group(2)
    lex = _english()
    joined = (a + b).lower()
    if lex[joined] >= max(3, lex[a.lower()] // 50) or (lex[joined] and not lex[b.lower()]):
        return a + b
    return a + "-" + b


_LEX: Counter | None = None


def _english() -> Counter:
    global _LEX
    if _LEX is None:
        import ocr_ausonius
        _LEX = ocr_ausonius.english_lexicon()
    return _LEX


# --- the scan's text layer, for the pages Wikisource has not done --------------

def _oa():
    import ocr_ausonius as oa
    oa.CACHE = CACHE          # its helpers read and write under CACHE
    return oa


def ocr_pages() -> list[int]:
    ws = ws_pages()
    return [n for n in list(PREFACE) + list(BODY) if not transcribed(ws.get(n))]


def run_ocr() -> None:
    oa = _oa()
    oa.fetch(ITEM)
    from book_creator import ocr
    exe = ocr.tesseract_exe()
    todo = ocr_pages()
    print(f"{len(todo)} pages to read")
    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for _ in ex.map(lambda n: oa.ocr_leaf(ITEM, leaf(n), "eng", exe), todo):
            done += 1
            if done % 25 == 0:
                print(f"ocr {done}/{len(todo)}", flush=True)


def leaf(n: int) -> int:
    """The page image for scan page n (djvu pages and jp2 files share numbers)."""
    return n


def _density(ln) -> float:
    """Characters per 1000 px: small type packs more into a line."""
    return 1000 * len(" ".join(ln.words)) / max(1, ln.right - ln.left)


def body_norms(pages) -> tuple[float, float, float]:
    """The text type's line height, line pitch and density across the scan."""
    hs, ps, ds = [], [], []
    for lines in pages:
        for a, b in zip(lines, lines[1:]):
            if b.top > a.top and len(a.words) >= 6:
                hs.append(a.h)
                ps.append(b.top - a.top)
                ds.append(_density(a))
    return statistics.median(hs), statistics.median(ps), statistics.median(ds)


def ocr_blocks(lines, norms) -> list[Block]:
    """A scanned page's lines as blocks, read from their size and position.

    Lines are grouped into paragraphs by indent and spacing first; then each
    paragraph is judged text or small type as a whole, against the scan's own
    text type (`norms`): small type is shorter, closer set and denser."""
    if not lines:
        return []
    H, P, D = norms
    # The running head: the top line, short, with a page number or in capitals.
    first = " ".join(lines[0].words)
    if len(lines[0].words) <= 9 and lines[0].h < 1.15 * H and \
            (re.search(r"\d", first) or first.upper() == first):
        lines = lines[1:]
    # The printer's signature mark at the foot of a gathering ("870 Bb").
    # (Sometimes followed by a speck read as a word.)
    while lines and len(lines[-1].words) <= 3 and (
            re.fullmatch(r"\d{3,4}\s+\S{1,3}\s*\S{0,3}", " ".join(lines[-1].words))
            or (len(lines[-1].words) == 1 and len(lines[-1].words[0]) <= 3
                and len(lines) > 1 and lines[-2].words[0] == "870")):
        lines = lines[:-1]
    if not lines:
        return []
    left = sorted(ln.left for ln in lines)[len(lines) // 10]
    right = sorted(ln.right for ln in lines)[-(len(lines) // 10) - 1]
    groups: list[tuple[str, list]] = []      # ("head<n>" | "body", lines)
    prev = None
    for ln in lines:
        text = " ".join(ln.words).strip()
        gl, gr = ln.left - left, right - ln.right
        centred = gl > 2 * H and gr > 2 * H and abs(gl - gr) < 1.5 * H
        letters = [c for c in text if c.isalpha()]
        caps = bool(letters) and sum(c.isupper() for c in letters) >= 0.7 * len(letters)
        if centred and (caps or len(text) < 40):
            level = 1 if ln.h > 1.2 * H else 2 if caps and len(letters) > 3 else 3
            if groups and groups[-1][0] == f"head{level}":
                groups[-1][1].append(ln)
            else:
                groups.append((f"head{level}", [ln]))
            prev = ln
            continue
        indent = ln.left - left > 0.8 * H
        gap = prev is not None and ln.top - prev.top > 1.45 * P
        if not groups or groups[-1][0] != "body" or indent or gap:
            groups.append(("body", [ln]))
        else:
            groups[-1][1].append(ln)
        prev = ln
    judged: list[tuple[str, str, int]] = []     # (kind, text, votes for small type)
    for kind, ls in groups:
        text = "\n".join(" ".join(ln.words) for ln in ls)
        if kind != "body":
            judged.append((kind, re.sub(r"\s+", " ", text).strip(), 0))
            continue
        h = statistics.mean(ln.h for ln in ls)
        full = [ln for ln in ls if ln.right - ln.left > 0.8 * (right - left)] or ls
        d = statistics.mean(_density(ln) for ln in full)
        pitches = [b.top - a.top for a, b in zip(ls, ls[1:]) if b.top > a.top]
        p = statistics.mean(pitches) if pitches else P
        votes = (h < 0.955 * H) + (d > 1.06 * D) + (p < 0.94 * P)
        small = votes >= 2 if pitches else (h < 0.94 * H and d > 1.04 * D)
        judged.append(("note" if small else "para", text, votes))
    # Footnotes at the foot of the page, numbered or starred and set at least a
    # little smaller than the text: walk up from the bottom.
    for i in range(len(judged) - 1, -1, -1):
        kind, text, votes = judged[i]
        if kind == "note":
            continue
        if kind == "para" and re.match(r"[\d*†‡§]\s", text) and votes >= 1:
            judged[i] = ("note", text, votes)
            continue
        break
    out: list[Block] = []
    for kind, text, _ in judged:
        if kind.startswith("head"):
            out.append((kind, text))
            continue
        if out and out[-1][0] in ("para", "note") and not END.search(out[-1][1]) \
                and text[:1].islower():
            # A false break (a short line, a stray indent) in mid-sentence.
            out[-1] = (out[-1][0], _join_lines(out[-1][1] + "\n" + text))
            continue
        out.append((kind, _join_lines(text)))
    return out


# Letters this scan's print and both OCR engines confuse: "Jobn", "tet",
# "himseif". Both readings agree on them, so the merge cannot help.
CONFUSIONS = [("b", "h"), ("h", "b"), ("t", "l"), ("l", "t"), ("i", "l"), ("l", "i"),
              ("c", "e"), ("e", "c"), ("rn", "m"), ("m", "rn"), ("f", "t"), ("t", "f"),
              ("u", "n"), ("n", "u"), ("K", "E"), ("p", "b"), ("1", "l"), ("I", "l")]
FIXED: Counter = Counter()


def fix_confusions(text: str) -> str:
    text = text.replace("son oi Carpianus", "son of Carpianus")
    lex = _english()

    def fix(m: re.Match) -> str:
        w = m.group(0)
        n = lex[w.lower()]
        if len(w) < 3 or n > 5 or re.search(r"[a-z][A-Z]", w):
            return w
        best, bc = w, 0
        for a, b in CONFUSIONS:
            i = w.find(a)
            while i >= 0:
                c = w[:i] + b + w[i + len(a):]
                cc = lex[c.lower()]
                if cc >= 1000 and cc >= 500 * (n + 1) and cc > bc:
                    best, bc = c, cc
                i = w.find(a, i + 1)
        if best != w:
            FIXED[(w, best)] += 1
        return best
    text = re.sub(r"[A-Za-z1]+", fix, text)

    # A word the text layer split where a line-end hyphen was lost
    # ("com mandment", "resur rection"): one piece is no word, the two are.
    def join(m: re.Match) -> str:
        a, b = m.group(1), m.group(2)
        if len(a) >= 2 and lex[(a + b).lower()] >= 3 and (lex[a.lower()] < 2 or lex[b] < 2):
            FIXED[(f"{a} {b}", a + b)] += 1
            return a + b
        return m.group(0)
    return re.sub(r"\b([A-Za-z]+) ([a-z]+)\b", join, text)


# --- the whole book ------------------------------------------------------------

# Read against the scan of James's printed page 442.
OCR_PAGE_CORRECTIONS = {
    442: {
        "high-priestly _ robe": "high-priestly robe",
        "that day. f": "that day.",
        "like you. 81": "like you. 31",
        "82 And John was there": "32 And John was there",
        "onandall": "on and all",
        "a-sore disease": "a sore disease",
        "have Tnot": "have I not",
    },
}


def page_blocks() -> dict[int, list[Block]]:
    ws = ws_pages()
    need = ocr_pages()
    xml = None
    lex = None
    out: dict[int, list[Block]] = {}
    for n in list(PREFACE) + list(BODY):
        if n not in need:
            out[n] = wikitext_blocks(ws[n]["text"])
            continue
        oa = _oa()
        if xml is None:
            xml = oa.xml_pages(ITEM)
            lex = oa.english_lexicon()
            norms = body_norms([xml[k - 1] for k in need])
        lines = xml[n - 1]
        if oa.tsv_path(ITEM, leaf(n), "eng").exists():
            lines = oa.merged(ITEM, leaf(n), lines, lex, "eng")
        out[n] = [(k, fix_confusions(t)) for k, t in ocr_blocks(lines, norms)]
        for old, new in OCR_PAGE_CORRECTIONS.get(n - OFFSET, {}).items():
            out[n] = [(kind, text.replace(old, new)) for kind, text in out[n]]
    return out


END = re.compile(r"[.!?:;’'\")\]]$")


def join_pages(pages: dict[int, list[Block]], order: list[int]) -> list[tuple[int, Block]]:
    """All blocks in order, a paragraph broken by a page turn put back together."""
    flat: list[tuple[int, Block]] = []
    for n in order:
        for i, (kind, text) in enumerate(pages[n]):
            if i == 0 and flat and kind in ("para", "note"):
                # The paragraph the page turn broke: the last one before the
                # previous page's footnotes, which print at its foot.
                j = len(flat) - 1
                while j > 0 and flat[j][1][0] == "note" and re.match(r"[\d*†‡§]+\s",
                                                                     flat[j][1][1]) \
                        and flat[j][0] == flat[-1][0] and kind == "para":
                    j -= 1
                pk, pt = flat[j][1]
                if pk in ("para", "note") and pt.endswith("-"):
                    kind = pk                  # a word broken over the page: one kind
                if pk == kind:
                    if pt.endswith("-"):
                        joined = re.sub(r"(\w+)-$", lambda m: m.group(1) + "\x09", pt) + text
                        flat[j] = (flat[j][0], (kind, re.sub(r"(\w+)\x09(\w+)", _dehyphen,
                                                             joined)))
                        continue
                    if not END.search(pt) or text[:1].islower():
                        flat[j] = (flat[j][0], (kind, pt + " " + text))
                        continue
            flat.append((n, (kind, text)))
    return flat


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z ]", "", s.upper().replace("THE ", "")).strip()


def title_case(s: str) -> str:
    small = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on",
             "or", "the", "to", "with"}
    if s.upper() != s:
        return s
    words = s.lower().split()
    return " ".join(w if i and w in small else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def build() -> None:
    pages = page_blocks()
    print(f"  {sum(FIXED.values())} OCR confusions corrected, e.g. "
          + ", ".join(f"{a}→{b}" for (a, b), _ in FIXED.most_common(25)))
    body = join_pages(pages, list(BODY))
    preface = join_pages(pages, list(PREFACE))
    chapters = [{"title": "Preface", "blocks": [b for _, b in preface
                                                if not (b[0].startswith("head")
                                                        and "PREFACE" in b[1].upper())]}]
    # Where each chapter opens: the first heading on its page that names it.
    starts = []
    for title, page, key in CHAPTERS:
        n = page + OFFSET
        idx = [i for i, (p, b) in enumerate(body) if p == n]
        hit = next((i for i in idx if body[i][1][0].startswith("head")
                    and _norm(key) in _norm(body[i][1][1])), None)
        if hit is None:
            hit = next((i for i in idx if body[i][1][0].startswith("head")), idx[0] if idx else None)
            print(f"  ! {title}: no heading '{key}' on p. {page}; opening at "
                  f"{body[hit][1] if hit is not None else '?'}")
        starts.append(hit)
    for (title, _, key), a, b in zip(CHAPTERS, starts, starts[1:] + [len(body)]):
        blocks = [blk for _, blk in body[a:b]]
        # The part heading the chapter opens with is its title.
        while blocks and blocks[0][0] in ("head1", "head2") and \
                (_norm(key) in _norm(blocks[0][1]) or blocks[0][0] == "head1"):
            blocks = blocks[1:]
        chapters.append({"title": title, "blocks": blocks})
    out = {"chapters": []}
    for ch in chapters:
        secs = []
        for kind, text in ch["blocks"]:
            text = text.strip()
            if not text:
                continue
            if kind.startswith("head"):
                secs.append({"heading": True, "src": "", "tgt": title_case(text)})
            elif kind == "verse":
                secs.append({"src": "", "tgt": text, "tgt_verse": True, "verse": True})
            elif kind == "note":
                secs.append({"src": "", "tgt": text, "note": True})
            else:
                secs.append({"src": "", "tgt": text})
        out["chapters"].append({"title": ch["title"], "sections": secs})
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(c["sections"]) for c in out["chapters"])
    words = sum(len(s["tgt"].split()) for c in out["chapters"] for s in c["sections"])
    print(f"{len(out['chapters'])} chapters, {n} sections, {words:,} words -> {OUT}")


if __name__ == "__main__":
    {"fetch": fetch, "ocr": run_ocr, "build": build}[sys.argv[1] if len(sys.argv) > 1 else "fetch"]()
