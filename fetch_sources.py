#!/usr/bin/env python
"""Fetch public-domain originals that Gutenberg does not have, into input/.

    python fetch_sources.py            # everything
    python fetch_sources.py henriade   # one source

Gutenberg covers almost none of the Franco-Germanic verse epics: of the obvious
candidates it has the Nibelungenlied's German beside three English translations
and then stops. The originals below come from elsewhere, and each one needed
something undoing before it could be built -- which is why this is a script and
not a note. Every quirk here cost a wrong book first:

* Bibliotheca Augustana serves UTF-8 but writes Middle High German diacritics as
  HTML entities (`&icirc;` for î), so a naive `apparent_encoding` guess mangles
  every long vowel. Its verse is in <h3> and its line numbers in <h6>, so the
  numbers come off cleanly rather than being glued to the verse ("5unverzaget").

* fr.wikisource's Henriade sets each chant's real heading in caps above the
  verse, with its own page title in mixed case ABOVE that -- anchoring on the
  word "Chant" finds the wrong one. Worse, chant 4's heading is scanned as
  "CHANR QUATRIÈME", so anchoring on the word at all silently drops a whole
  canto. Anchor on the metadata blob that ends the chrome instead. Voltaire's
  footnotes sit at the foot of each chant and only their FIRST line carries the
  ↑ backlink, so dropping ↑ lines alone leaves every continuation behind as
  apparent verse.

* zeno.org declares **iso-8859-1**. Decoding it as UTF-8 turns every umlaut into
  a replacement character -- "sündigen" becomes "s?ndigen" -- and the build logs
  nothing, so the first Messias came out corrupted and looked fine. Its
  bracketed numerals are two different things: [53] is the 1879 edition's
  running page number and [68] a footnote reference. Both are stripped
  everywhere, not just at line starts, or the footnote markers end up
  machine-translated as part of the hexameter.

The texts themselves are not committed (see .gitignore: source texts are inputs,
not code). Re-run this to get them back.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

from book_creator import corpus_jobs

# This script's whole job is non-ASCII text, and a Windows console defaults to
# cp1252 — which raised UnicodeEncodeError on the "✓" of the first success
# message, after the file had already been written, so the run died looking like
# a fetch failure. Reconfigure rather than drop the characters.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

OUT = Path("input")
AGENT = "book_creator/1.0 (personal public-domain text collection)"
ROMAN = ("I II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI XVII XVIII "
         "XIX XX").split()


# A tag, with quoted attribute values treated as opaque. The naive `<[^>]+>`
# stops at the first ">" INSIDE an attribute, which matters because Wikisource
# serves Parsoid markup whose data-mw attributes carry the page's raw wikitext --
# <ref> footnotes, {{templates}}, escaped newlines and all. With the naive
# pattern the tail of each attribute leaked out as if it were verse, doubling
# the Henriade and salting it with wikitext that still looked French.
# A line that is only a stanza number, in either numbering.
_NUM_ONLY = re.compile(r"^[\[(]?(?:\d{1,4}|[IVXLCDM]{1,7})[\])]?\.?$")
_TAG = re.compile(r"""<[a-zA-Z/!?][^>"']*(?:(?:"[^"]*"|'[^']*')[^>"']*)*>""")


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = AGENT
    return s


def _strip_tags(fragment: str, *, drop: str, split: str) -> list[str]:
    """Visible lines of an HTML fragment, entities resolved.

    `drop` and `split` are per-source on purpose. Unifying them into one shared
    set looked like tidying and silently broke the Henriade: adding <h4> to the
    dropped elements removed a line, which shifted the index of the metadata
    blob the chrome anchor counts from, so the chrome stayed in AND the footnote
    cut missed — a file twice the right size that still looked like French verse.
    These two strings are the ones each source was actually verified against.
    """
    fragment = re.sub(rf"(?is)<({drop}).*?</\1>", "", fragment)
    fragment = re.sub(rf"(?is){split}", "\n", fragment)
    text = html.unescape(_TAG.sub("", fragment))
    return [l.replace("\xa0", " ").strip() for l in text.splitlines() if l.strip()]


def _write(name: str, parts: list[str], label: str) -> None:
    text = "\n\n\n".join(parts) + "\n"
    path = OUT / name
    path.write_text(text, encoding="utf-8")
    lines = sum(1 for l in text.splitlines() if l.strip())
    print(f"✓ {label}: {lines:,} lines, {len(text):,} chars → {path}")


# --------------------------------------------------------------------------- #
def parzival() -> None:
    """Wolfram's Parzival, Middle High German, 16 books (Bibliotheca Augustana)."""
    s = _session()
    base = ("https://www.tha.de/~harsch/germanica/Chronologie/13Jh/Wolfram/"
            "wol_pa{:02d}.html")
    parts = []
    for n in range(1, 17):
        # Explicit utf-8: letting requests guess mangles every î/â/æ.
        page = s.get(base.format(n), timeout=90).content.decode("utf-8")
        # Verse is <h3>; the <h6> cells hold Lachmann's line numbers.
        verse = [html.unescape(re.sub(r"<[^>]+>", "", m)).strip()
                 for m in re.findall(r"(?s)<h3[^>]*>(.*?)</h3>", page)]
        parts.append(f"Buch {ROMAN[n - 1]}\n\n" + "\n".join(v for v in verse if v))
        time.sleep(0.4)
    _write("parzival_mhg.txt", parts, "Parzival (Middle High German)")


def henriade() -> None:
    """Voltaire's La Henriade, French, 10 chants (fr.wikisource)."""
    s = _session()
    parts = []
    for n in range(1, 11):
        r = s.get(f"https://fr.wikisource.org/wiki/La_Henriade/Chant_{n}", timeout=60)
        r.encoding = "utf-8"
        m = (re.search(r'(?s)<div class="prp-pages-output"[^>]*>(.*?)<div class="printfooter"', r.text)
             or re.search(r'(?s)<div class="mw-parser-output">(.*?)<div class="printfooter"', r.text))
        lines = _strip_tags(m.group(1), drop="script|style|table|sup",
                            split=r"<br\s*/?>|</p>|</div>|</dd>|</li>")
        blob = next(i for i, l in enumerate(lines) if "djvu" in l)
        body = lines[blob + 2:]                 # +2 also drops the heading line
        cut = next((i for i, l in enumerate(body) if l.startswith("↑")), len(body))
        body = [l for l in body[:cut] if not re.match(r"(?i)^(variantes|◄|►)", l)]
        # Wikisource's own slips: chant 1's "ARGUMENT." carries a stop none of the
        # others have (so it is translated as a sentence -- "It's been a long
        # time."), and chant 3's summary says "Chartes IX".
        body = ["ARGUMENT" if l == "ARGUMENT." else l.replace("Chartes IX", "Charles IX")
                for l in body]
        parts.append(f"Chant {ROMAN[n - 1]}\n\n" + "\n".join(body))
        time.sleep(0.4)
    _write("henriade_fr.txt", parts, "La Henriade (French)")


def messias() -> None:
    """Klopstock's Der Messias, German, 20 cantos (zeno.org, Berlin 1879)."""
    s = _session()
    root = ("http://www.zeno.org/Literatur/M/Klopstock,+Friedrich+Gottlieb/"
            "Gedichte/Der+Messias")

    def get(url: str) -> str:
        return s.get(url, timeout=90).content.decode("iso-8859-1")

    links, seen = [], set()
    for href in re.findall(r'href="(/Literatur/M/Klopstock[^"]*Gesang[^"]*)"', get(root)):
        if href not in seen:
            seen.add(href)
            links.append(href)
    if len(links) != 20:
        raise SystemExit(f"expected 20 cantos, found {len(links)} — site changed?")

    bracket = re.compile(r"\[\d+\]")     # page numbers AND footnote references
    parts = []
    for n, href in enumerate(links, 1):
        page = get("http://www.zeno.org" + href)
        m = (re.search(r'(?s)<div class="zenoCOMain">(.*?)</div>\s*<div', page)
             or re.search(r"(?s)<body[^>]*>(.*?)</body>", page))
        body = []
        for line in _strip_tags(m.group(1), drop="script|style|h4|table",
                                split=r"<br\s*/?>|</p>|</div>|</li>"):
            line = re.sub(r"\s{2,}", " ", bracket.sub("", line)).strip()
            if (line and "zeno.org" not in line.lower()
                    and not line.startswith("Klopstock:")
                    and not re.fullmatch(r"\w+ Gesang", line)):
                body.append(line)
        parts.append(f"Gesang {ROMAN[n - 1]}\n\n" + "\n".join(body))
        time.sleep(0.45)
    _write("messias_de.txt", parts, "Der Messias (German)")


def lusiadas_en() -> None:
    """Burton's Lusiads, English, 10 cantos (Gutenberg 77660 + 77661).

    Assembled rather than used as fetched. Burton's two volumes interleave each
    canto's verse with its prose argument and its endnotes, all three titled
    "CANTO N.", so the verse bodies are not a contiguous range and --tgt-range
    cannot isolate them. For each canto the LARGEST division with that title is
    the verse -- the argument runs about 1,300 characters against the verse's
    40,000 -- which also sidesteps picking the right one by position.

    Worth the trouble because Burton kept Camoes' ottava rima, 8 lines to the
    stanza, so this pairs stanza for stanza against the Portuguese. Mickle's
    translation (32528) is one clean file but renders the whole poem in running
    heroic couplets, which can only pair canto against canto.
    """
    from book_creator import fetch, segment

    want = re.compile(r"^CANTO\s+([IVX]+)\.?$", re.I)
    best: dict[int, str] = {}
    for gid in (77660, 77661):
        text = fetch.strip_gutenberg_boilerplate(fetch.fetch_gutenberg(gid))
        for title, body in segment.detect_chapters(text, mode="verse"):
            m = want.match(title.strip())
            if not m:
                continue
            n = ROMAN.index(m.group(1).upper()) + 1
            if len(body) > len(best.get(n, "")):
                best[n] = body
    if sorted(best) != list(range(1, 11)):
        raise SystemExit(f"expected cantos 1-10, found {sorted(best)}")
    parts = [f"Canto {ROMAN[n - 1]}\n\n" + best[n].strip() for n in range(1, 11)]
    _write("lusiadas_en.txt", parts, "Os Lusiadas, Burton's English")


def gerusalemme() -> None:
    """Tasso's Gerusalemme Liberata: Italian (it.wikisource) and Fairfax's
    English (Gutenberg 392), both as 20 cantos.

    Both sides are assembled rather than used as fetched. Fairfax numbers every
    one of his ~1,900 stanzas with a bare roman numeral on its own line, which
    the division detector reads as a chapter marker -- the file comes through as
    1,925 divisions instead of 20. And his ARGUMENT is a verse summary he wrote
    himself, with no counterpart in Tasso, so leaving it in would offset every
    stanza pairing in the canto.

    Worth it because Fairfax translated into Tasso's own ottava rima, so the two
    sides pair stanza for stanza.
    """
    from book_creator import fetch

    # Italian. The index links are absolute URLs, not /wiki/ paths.
    s = _session()
    idx = s.get("https://it.wikisource.org/wiki/Gerusalemme_liberata", timeout=60)
    idx.encoding = "utf-8"
    links = []
    for href in re.findall(r'href="(https://it\.wikisource\.org/wiki/'
                           r'Gerusalemme_liberata/Canto_[^"#]+)"', idx.text):
        if href not in links:
            links.append(href)
    if len(links) != 20:
        raise SystemExit(f"expected 20 cantos, found {len(links)} - site changed?")

    it_parts = []
    for n, href in enumerate(links, 1):
        r = s.get(href, timeout=60)
        r.encoding = "utf-8"
        # Each ottava is its own <div class="poem">, its lines separated by
        # <br/>. Matching those divs with a non-greedy </div> does not work --
        # they contain nested divs and spans, so the match ends early and most
        # stanzas come back as a line or two. Instead the DIV END becomes a
        # blank line, which is exactly the stanza boundary segment.stanzas()
        # looks for. Without it a whole canto reads as one 1,200-line stanza.
        m = (re.search(r'(?s)<div class="prp-pages-output"[^>]*>(.*?)<div class="printfooter"', r.text)
             or re.search(r'(?s)<div class="mw-parser-output">(.*?)<div class="printfooter"', r.text))
        frag = re.sub(r"(?is)<(script|style|table|sup).*?</\1>", "", m.group(1))
        frag = re.sub(r"(?is)</div>", "\n\n", frag)
        frag = re.sub(r"(?is)<br\s*/?>|</p>|</dd>|</li>", "\n", frag)
        text = html.unescape(_TAG.sub("", frag))
        stanzas, cur = [], []
        for raw in text.splitlines():
            line = raw.replace("\xa0", " ").strip()
            if not line:
                if len(cur) >= 2:
                    stanzas.append("\n".join(cur))
                cur = []
                continue
            if (_NUM_ONLY.match(line)
                    or re.match(r"(?i)^(canto\b|gerusalemme|torquato|indice)", line)
                    or "djvu" in line):
                continue
            # Wikisource's every-fourth-line numbering ({{R|20}}) renders hard
            # against the first word, so the verse arrives as "20I più schivi".
            # Only strip a number that runs straight into a capital: a digit
            # followed by a space could be the poet's own.
            line = re.sub(r"^\d{1,4}(?=[A-ZÀ-Þ])", "", line)
            cur.append(line)
        if len(cur) >= 2:
            stanzas.append("\n".join(cur))
        if len(stanzas) < 50:
            raise SystemExit(f"canto {n}: only {len(stanzas)} stanzas found")
        it_parts.append(f"Canto {ROMAN[n - 1]}" + "\n\n" + "\n\n".join(stanzas))
        time.sleep(0.4)
    _write("gerusalemme_it.txt", it_parts, "Gerusalemme Liberata (Italian)")

    # English: split Fairfax on "<ORDINAL> BOOK", dropping each argument.
    b = fetch.strip_gutenberg_boilerplate(fetch.fetch_gutenberg(392))
    marks = list(re.finditer(r"(?m)^[ \t]*([A-Z]+)\s+BOOK[ \t]*$", b))
    if len(marks) != 20:
        raise SystemExit(f"expected 20 Fairfax books, found {len(marks)}")
    en_parts = []
    for k, m in enumerate(marks):
        body = b[m.end(): marks[k + 1].start() if k + 1 < len(marks) else len(b)]
        a = re.search(r"(?mi)^\s*THE ARGUMENT\.?\s*$", body)
        if a:
            after = body[a.end():]
            n = re.search(r"(?m)^\s*[IVXLCDM]{1,7}\.?\s*$", after)
            body = after[n.start():] if n else after
        # Fairfax's bare roman stanza numbers read as 1,904 chapter headings
        # otherwise, because a line that is only a roman numeral is exactly how
        # some editions DO mark a division.
        kept = [l for l in body.splitlines() if not _NUM_ONLY.match(l.strip())]
        en_parts.append(f"Canto {ROMAN[k]}" + "\n\n" + "\n".join(kept).strip())
    _write("gerusalemme_en.txt", en_parts, "Gerusalemme Liberata (Fairfax's English)")


def _bright(page: str, expect: int) -> list[str]:
    """One poem's Old English from Bright's Anglo-Saxon Reader on en.wikisource.

    The verse is bounded by lines carrying Old English letters, but lines
    INSIDE it may carry none (Maldon's "folc and foldan; feallan sceolon"), so
    the letters locate the region and everything within it is kept. Maldon
    survives without its opening, which Bright marks "[...] brocen wurde;" --
    that is the first line, and it sits just outside the lettered region.
    """
    # The naive tag regex leaks Parsoid's data-mw attribute, which carries the
    # page's whole wikitext -- see _TAG.
    r = _session().get(f"https://en.wikisource.org/wiki/Bright%27s_Anglo-Saxon_Reader/{page}",
                       timeout=60)
    r.encoding = "utf-8"
    m = re.search(r'(?s)<div[^>]*id="mw-content-text".*?>(.*?)<div class="printfooter"', r.text)
    frag = re.sub(r"(?is)<(script|style|table|sup).*?</\1>", "", m.group(1))
    frag = re.sub(r"(?is)<br\s*/?>|</p>|</div>|</li>", "\n", frag)
    # A zero-width space marks where Bright's pages turned, and two verse lines
    # either side of a turn come out joined on one line.
    lines = [p.replace("\xa0", " ").strip()
             for l in html.unescape(_TAG.sub("", frag)).splitlines()
             for p in l.split("​")]
    lines = [l for l in lines if l]
    # The page's navigation names the neighbouring poems ("Cædmon's Genesis"),
    # and carries the letters too; the verse begins after the poem's own
    # heading.
    head = [i for i, l in enumerate(lines) if re.fullmatch(r"THE BATTLE OF [A-Z]+\.?", l)]
    if head:
        lines = lines[head[-1] + 1:]
    letters = re.compile(r"[þðæāēīōūȳǣ]")
    first = next(i for i, l in enumerate(lines) if letters.search(l))
    last = len(lines) - 1 - next(i for i, l in enumerate(reversed(lines))
                                 if letters.search(l))
    opening = first - 1
    if opening >= 0 and lines[opening].startswith("[..."):
        first = opening
    # Bright's line numbers, every fifth line: "[5]" at the end, and the bare
    # figure the page sets in its margin ("15ofer brāde brimu").
    oe = [re.sub(r"\s{2,}", "   ", re.sub(r"^\[\.\.\.\]\s*|\[\d+\]$|^\d+(?=\D)", "", l)).strip()
          for l in lines[first:last + 1]]
    if abs(len(oe) - expect) > 5:
        raise SystemExit(f"{page}: expected ~{expect} Old English lines, got {len(oe)}")
    return oe


def _garnett(heading: str, expect: int, argument: bool = False) -> list[str]:
    """One poem from Garnett's line-for-line English (Gutenberg 15879).

    His volume prints five poems, and its contents list repeats every title,
    so a heading matches more than once before the poem itself: the text runs
    from the last match to his numbered notes, which are not verse. Maldon
    opens with a prose argument, skipped up to the asterisks that stand for
    its lost beginning. Every fifth line carries his line number at the
    right margin, and words carry note marks ("lief[1] hawk", "Dyng[5][?]");
    both go, while his own editorial brackets ("[they were]") stay.
    """
    from book_creator import fetch

    b = fetch.strip_gutenberg_boilerplate(fetch.fetch_gutenberg(15879))
    start = list(re.finditer(rf"(?m)^[ \t]*{heading}\.?\s*$", b))[-1].end()
    en, seen_verse = [], not argument
    for raw in b[start:].splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^\[\d+\]", line) or re.match(r"^[A-Z ,.]{12,}$", line):
            break                            # his notes, or the next poem
        if not seen_verse:
            if line.startswith("*"):
                seen_verse = True
            else:
                continue
        line = re.sub(r"\[(?:\d+|\?)\]", "", line)
        line = re.sub(r"\s+\d+$", "", line)
        line = re.sub(r"\bAE(?=[a-z])", "Æ", line)
        line = re.sub(r"\baeth", "æth", line)
        en.append(re.sub(r"\s{2,}", " ", line))
    if abs(len(en) - expect) > 5:
        raise SystemExit(f"{heading}: expected ~{expect} English lines, got {len(en)}")
    return en


def maldon() -> None:
    """The Battle of Maldon: Old English (Bright's Reader) and Garnett's
    line-for-line English. The poem survives without its opening, which is
    why both sides begin mid-sentence ("brocen wurde" / "was broken")."""
    _write("maldon_ang.txt",
           ["The Battle of Maldon" + "\n\n" + "\n".join(_bright("The_Battle_of_Maldon", 325))],
           "The Battle of Maldon (Old English)")
    _write("maldon_en.txt",
           ["The Battle of Maldon" + "\n\n" + "\n".join(_garnett("THE FIGHT AT MALDON", 325, True))],
           "The Battle of Maldon (Garnett's English)")


def battles() -> None:
    """The two Old English battle poems in one book, in the order fought:
    Brunanburh (937), from the Anglo-Saxon Chronicle, then Maldon (991). Both
    are Bright's text and Garnett's English, so one translator's line-for-line
    crib serves the whole volume. Each title stands two blank lines clear on
    either side, which is how a verse file marks an unnumbered poem's title
    (segment._is_isolated_title)."""
    poems = [("The Battle of Brunanburh", "The_Battle_of_Brunanburh", 73,
              "THE FIGHT AT BRUNANBURH", False),
             ("The Battle of Maldon", "The_Battle_of_Maldon", 325,
              "THE FIGHT AT MALDON", True)]
    _write("battles_ang.txt",
           [f"{title}\n\n\n" + "\n".join(_bright(page, n)) for title, page, n, _, _ in poems],
           "Brunanburh and Maldon (Old English)")
    _write("battles_en.txt",
           [f"{title}\n\n\n" + "\n".join(_garnett(head, n, arg))
            for title, _, n, head, arg in poems],
           "Brunanburh and Maldon (Garnett's English)")


def africa() -> None:
    """Petrarch's Africa, Latin, 9 books (poetiditalia.it, Festa's text).

    The poem Petrarch was crowned laureate for, and the one almost nobody
    reads. No English translation is in the public domain -- Bergin and
    Wilson's 1977 Yale version is still in copyright -- so this is the
    original alone, for the machine-translation path to face.

    Each verse line is its own <p class="c_v">, which is as clean as these
    sources get: no stanza numbering to strip and no apparatus mixed into the
    verse.
    """
    s = _session()
    parts = []
    for n in range(1, 10):
        r = s.get(f"https://www.poetiditalia.it/texts/PETRARCA|afri|{n:03d}", timeout=60)
        r.encoding = "utf-8"
        lines = [html.unescape(_TAG.sub("", m)).replace("\xa0", " ").strip()
                 for m in re.findall(r'(?s)<p class="c_v">(.*?)</p>', r.text)]
        lines = [l for l in lines if l]
        if len(lines) < 100:
            raise SystemExit(f"book {n}: only {len(lines)} verse lines found")
        parts.append(f"Liber {ROMAN[n - 1]}" + "\n\n" + "\n".join(lines))
        time.sleep(0.4)
    _write("africa_la.txt", parts, "Petrarch's Africa (Latin)")


# Pontano's poetry at poetiditalia, by the site's own work codes. His prose
# De bello Neapolitano -- the title usually cited, and often miscatalogued as
# verse -- exists only as Google Books scans; these are the actual poems.
PONTANO_WORKS = {
    "uran": "Urania",
    "part": "Parthenopeus",
    "hesp": "De hortis Hesperidum",
}


def pontano() -> None:
    """Giovanni Pontano's Latin poetry (poetiditalia.it), one file per work.

    Each work is walked book by book until a page yields no verse, since the
    site gives no index of how many books a poem has and guessing a count would
    either truncate the poem or stop on a spurious empty page.
    """
    s = _session()
    for code, name in PONTANO_WORKS.items():
        parts, total = [], 0
        for n in range(1, 30):
            r = s.get(f"https://www.poetiditalia.it/texts/PONTANO|{code}|{n:03d}",
                      timeout=60)
            r.encoding = "utf-8"
            lines = [html.unescape(_TAG.sub("", m)).replace("\xa0", " ").strip()
                     for m in re.findall(r'(?s)<p class="c_v">(.*?)</p>', r.text)]
            lines = [l for l in lines if l]
            if not lines:
                break
            parts.append(f"Liber {ROMAN[n - 1]}" + "\n\n" + "\n".join(lines))
            total += len(lines)
            time.sleep(0.4)
        if not parts:
            raise SystemExit(f"PONTANO|{code}: no verse found - site changed?")
        slug = {"uran": "urania", "part": "parthenopeus", "hesp": "hesperidum"}[code]
        _write(f"pontano_{slug}_la.txt", parts, f"Pontano, {name}")


def ocland() -> None:
    """Ocland's Anglorum Praelia (1580), Latin, from the EEBO scan on archive.org.

    The Philological Museum has this with a facing English translation, but that
    translation is Dana Sutton's own and in copyright. His introduction explains
    why he did not use the obvious public-domain alternative: he meant to print
    Sharrock's 1585 version "but the copy of it employed in the Early English
    Books microfilm series and its on-line equivalent is of such poor quality
    (many pages are out of order or missing altogether) that this proved
    impossible".

    That holds up. The Sharrock scan is on archive.org too, and its OCR is
    blackletter wreckage -- "Appꝛoching vzawes,the pong man ſhunnes". So the
    Latin comes from the 1580 first edition and the English is made here.

    The 1580 Latin is set in roman type and survives its OCR far better than a
    1513 page does: 78% of its words are in the corpus vocabulary as fetched,
    and 87% after ocr_correct has expanded the long s and fixed what one edit
    can reach.
    """
    import subprocess

    from book_creator import ocr_correct

    repo = corpus_jobs.find_repo()
    python = corpus_jobs.find_python(repo)
    ident = ("bim_early-english-books-1475-1640_anglorum-prlia-ab-anno_"
             "ockland-christopher_1580")
    # Fetched through the latin repo's own connector, under its venv: it knows
    # that /download/<id>/<id>_djvu.txt redirects to raw OCR while /stream/
    # serves an HTML wrapper.
    bridge = (
        "import sys, json; sys.path.insert(0, '.')\n"
        "from ingest.archive_org import ArchiveOrgConnector\n"
        f"meta, parts = ArchiveOrgConnector().fetch({ident!r})\n"
        "t = parts[0][1] if isinstance(parts[0], tuple) else str(parts[0])\n"
        "sys.stdout.write('\\n===TEXT===\\n'); sys.stdout.write(t)\n")
    # The child's stdout must be UTF-8 or it dies on the first long s: the text
    # is full of them, and a Windows console defaults to cp1252.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run([str(python), "-c", bridge], cwd=str(repo), env=env,
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0 or "\n===TEXT===\n" not in proc.stdout:
        raise SystemExit("archive.org fetch failed: "
                         + (proc.stderr or proc.stdout)[-300:])
    raw = proc.stdout.split("\n===TEXT===\n", 1)[1]

    repaired = ocr_correct.repair(raw, ocr_correct.load_vocab())
    print(f"  ocr_correct: {repaired.summary}")
    lines = [l.strip() for l in repaired.text.splitlines() if l.strip()]
    _write("ocland_la.txt", ["Anglorum Praelia" + "\n\n" + "\n".join(lines)],
           "Ocland, Anglorum Praelia (Latin)")


def nibelungen() -> None:
    """The Nibelungenlied: Middle High German (Gutenberg 48888) and Needler's
    1904 English (Gutenberg 7321), cut into the same 39 âventiuren, and the
    pairing of their strophes.

    The book built until now paired Needler with Gutenberg 14915, which is
    Simrock's 1827 *modern* German translation -- a translation beside a
    translation. 48888 is Simrock's 1892 edition of the poem itself: Lachmann's
    A text with the strophes the B and C manuscripts add printed in their
    places, 2,496 strophes to Needler's 2,379 (Bartsch's B). Its sigla sit in
    both margins ("A.19" at the right, "B. C." before a strophe A lacks, "II.138"
    for Lachmann's songs) and come off here, as do the ~emphasis~ tildes and the
    variant strophes printed after the poem's end.

    The pairing is not left to the aligner. LaBSE cannot read Middle High German
    well enough: it paired only 401 of ~2,400 strophes one to one and merged the
    rest into shifted 2-1 and 1-2 groups. The margin says which strophes B lacks
    instead -- a right-hand "C." or "b." marks one only C or the b manuscript
    has -- and every other strophe pairs with Needler's next, in order. That
    matches his count exactly in 35 of the 39 âventiuren; the other four are
    NOT_IN_B and IN_B below, each checked by reading both sides. The result is
    written to input/nibelungen_pairs.json for config/nibelungenlied.yaml.

    Each division's first line is its own title ("von den Nibelungen." /
    "Kriemhild's Dream"), so the titles pair as a one-line stanza of their own.
    Needler's strophe numbers and his two footnotes are dropped.
    """
    import json

    from book_creator import fetch

    def gutenberg(gid: int) -> str:
        # fetch caches resp.text, already CRLF, through a newline-translating
        # write, so on Windows the file holds \r\r\n and reads back with every
        # line double-spaced -- which hides the stanza breaks this cut relies on.
        fetch.fetch_gutenberg(gid)
        raw = (fetch.CACHE_DIR / f"pg{gid}.txt").read_bytes().decode("utf-8")
        return fetch.strip_gutenberg_boilerplate(re.sub(r"\r+\n", "\n", raw))

    # (âventiure, 0-based strophe) exceptions to the margin rule.
    NOT_IN_B = {(2, 1)}      # "Ich sage iu von dem degene": Needler goes 20, then 22
    IN_B = {(8, 44),         # "Dô welt si ir gesindes": "Trusty knights two thousand"
            (9, 42),         # "Ûf dem hove wâren": "Within the court the heroes"
            (27, 66)}        # "Dô diu küneginne vernam": "Within a lofty casement"

    mhg = gutenberg(48888)
    mhg = mhg[mhg.index("\nÂventiure\n"):]
    mhg = mhg[:mhg.index("*       *       *")]
    sigla = r"(?:[A-Da-d]\.\s?)+"
    parts, in_b = [], []
    for n, chunk in enumerate(re.split(r"(?m)^Âventiure\n", mhg)[1:], 1):
        blocks = [b for b in re.split(r"\n\s*\n", chunk) if b.strip()]
        title, strophes = blocks[0], blocks[1:]
        kept, member = [], []
        for k, st in enumerate(strophes):
            first = st.strip("\n").splitlines()[0]
            m = re.search(r"\s{4,}(\S.*?)\s*$", first)
            tag = m.group(1) if m else ""
            b = not (tag in ("C.", "b.") or tag.startswith("C."))
            member.append((b or (n, k) in IN_B) and (n, k) not in NOT_IN_B)
            lines = []
            for raw in st.strip("\n").splitlines():
                # "II.138" is Lachmann's song number, at the strophe opening each.
                line = re.sub(rf"\s{{4,}}(?:[IVXL]+a?\.)?(?:{sigla})?\d*\s*$", "",
                              raw.rstrip())
                # A siglum closing a line within a strophe sits one space off.
                line = re.sub(r"(?:\s+[A-D]\.)+$", "", line)
                line = re.sub(rf"^\s*{sigla}(?=\S)", "", line.strip()).replace("~", "")
                # One siglum sits mid-line, "(b)"; Simrock's bracketed words stay.
                lines.append(line.replace(" (b)", ""))
            kept.append("\n".join(lines))
        in_b.append(member)
        # Without the circumflex: segment's heading detector does not take
        # "Âventiure" as a division word, and the poem became one chapter.
        parts.append(f"Aventiure {n}\n\n{title.strip()}\n\n" + "\n\n".join(kept))
    if len(parts) != 39:
        raise RuntimeError(f"expected 39 âventiuren in Gutenberg 48888, got {len(parts)}")
    _write("nibelungen_mhg.txt", parts, "Nibelungenlied (Middle High German)")

    en = gutenberg(7321)
    heads = list(re.finditer(r"(?m)^[A-Z-]+ ADVENTURE\.?$", en))
    if len(heads) != 39:
        raise RuntimeError(f"expected 39 adventures in Gutenberg 7321, got {len(heads)}")
    parts, en_counts = [], []
    for n, h in enumerate(heads, 1):
        end = heads[n].start() if n < 39 else len(en)
        body = en[h.end():end]
        body = re.sub(r"(?ms)^\[\d+\].*?(?=\n\s*\n)", "", body)   # footnote text
        body = re.sub(r"\[\d+\]", "", body)                       # its marker
        kept = [l.rstrip() for l in body.splitlines() if not _NUM_ONLY.match(l.strip())]
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
        en_counts.append(len([b for b in re.split(r"\n\s*\n", body) if b.strip()]) - 1)
        parts.append(f"Adventure {n}\n\n{body}")
    _write("nibelungen_needler_en.txt", parts, "Nibelungenlied (Needler's English)")

    # Stanza 1 on each side is the title; a strophe B lacks stands alone.
    pairs = {}
    for n, (member, n_en) in enumerate(zip(in_b, en_counts), 1):
        if sum(member) != n_en:
            raise RuntimeError(f"âventiure {n}: {sum(member)} strophes in B, "
                               f"Needler has {n_en} -- recheck NOT_IN_B / IN_B")
        group, t = [[1, 1]], 1
        for s, b in enumerate(member, 2):
            if b:
                t += 1
            group.append([s, t if b else None])
        pairs[str(n)] = group
    path = OUT / "nibelungen_pairs.json"
    path.write_text(json.dumps(pairs), encoding="utf-8")
    alone = sum(1 for m in in_b for b in m if not b)
    print(f"✓ Strophe pairing: {sum(en_counts):,} pairs, {alone} German strophes "
          f"without English → {path}")


def _sid_text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub("", fragment))
                  .replace("\xa0", " ")).strip()


def _sid_latin(page: str) -> list[dict]:
    """The Latin Library's letters: "EPISTULA IV", the salutation, then
    paragraphs that open "1.", "2." ... A paragraph with no number (verse quoted
    in a letter) belongs to the section before it. Angle brackets are the
    editor's supplements; the word stays, the brackets go."""
    page = page[page.find("<body"):]
    letters: list[dict] = []
    for raw in re.findall(r"(?is)<p[^>]*>(.*?)(?=<p|</body)", page):
        p = _sid_text(raw)
        if not p:
            continue
        m = re.fullmatch(r"EPISTULA\s+([IVXLC]+)\.?", p)
        if m:
            letters.append({"num": m.group(1), "head": "", "secs": {}})
            continue
        if not letters:
            continue
        p = re.sub(r"<([^<>]*)>", r"\1", p)
        cur = letters[-1]
        m = re.match(r"(\d+)\.\s+(.*)", p)
        if m:
            cur["secs"][int(m.group(1))] = m.group(2)
            cur["last"] = int(m.group(1))
        elif not cur["secs"]:
            cur["head"] = f"{cur['head']} {p}".strip()
        else:
            cur["secs"][cur["last"]] += "\n" + p
    return letters


def _sid_english(page: str) -> list[dict]:
    """Roger Pearse's transcription of Dalton (tertullian.org): each letter
    opens on a `chapterno` span, then the addressee and date, then sections
    marked `[n]` in `verse` spans. Note calls are <SUP>, Dalton's page numbers
    are `pb` spans; both go, as does the `*` that flags a note on a name."""
    page = page[page.find("<h3"):page.rfind("<hr>")]
    page = re.sub(r"(?is)<sup>.*?</sup>", "", page)
    page = re.sub(r"(?is)<span class=pb>.*?</span>", "", page)
    letters = []
    for chunk in re.split(r'(?is)<SPAN class="chapterno">', page)[1:]:
        end = chunk.find("</SPAN>")
        num = _sid_text(chunk[:end]).rstrip(".")
        parts = re.split(r'(?is)<SPAN class="verse"><A NAME="\d+_(\d+)"></A>\[\d+\]</SPAN>',
                         chunk[end + 7:])
        head = [_sid_text(x).replace("*", "")
                for x in re.split(r"(?is)<br\s*/?>", parts[0])]
        head = [h for h in head if h]
        secs = {}
        # A letter of one section has no "[1]": its text runs on after the
        # date, opening on Dalton's capitalised first word ("A.D. 473 THE
        # bearer is ..."). Cut it off the heading and make it section 1.
        body = ""
        for j, h in enumerate(head[1:], 1):
            m = re.match(r"(.*?)\s+([A-Z][A-Z']+\b.*)", h)
            if m and len(h) > 60:
                head, body = head[:j] + [m.group(1)], " ".join([m.group(2)] + head[j + 1:])
                break
        for i in range(1, len(parts), 2):
            paras = re.split(r"(?is)</P>\s*<P[^>]*>", parts[i + 1])
            secs[int(parts[i])] = "\n".join(
                t for t in (_dalton_text(x) for x in paras)
                if t and not _DALTON_NOTE.match(t))
        if body and 1 not in secs:
            rest = re.split(r"(?is)</P>\s*<P[^>]*>", parts[0])[1:] if len(parts) == 1 else []
            secs[1] = "\n".join([_DALTON_TAIL.sub("", body)] + [t for t in (_dalton_text(x)
                                                      for x in rest)
                                          if t and not _DALTON_NOTE.match(t)])
        letters.append({"num": num, "head": head, "secs": secs})
    return letters


def _dalton_text(fragment: str) -> str:
    return _DALTON_TAIL.sub("", _sid_text(fragment).replace("*", ""))


# Dalton's note on who else has translated a letter. The transcription runs
# it on after the letter's "Farewell." ("Translated by Hodgkin, ii. 352"), or
# sets it as a paragraph of its own. Not part of the letter: cut it to the end
# of its paragraph.
_DALTON_TAIL = re.compile(r"(?<=[.!?])\s+(?:The \w+ part |Most of this letter is |"
                          r"Part of this letter is |The poem (?:partly |is )?|Partly |Also )?"
                          r"[Tt]ranslated (?:by|into|in) .*$")
_DALTON_NOTE = re.compile(r"\W*(?:The first part |Most of this letter is |Part of this letter is |"
                          r"Partly |Also )?(?:translated|Translated) (?:by|in) ")


def _cap(t: str) -> str:
    """The Latin Library lowercases a section's first word; a printed page
    capitalises the opening of a paragraph."""
    return t[:1].upper() + t[1:]


# English titles for the 24 Carmina: plain descriptions of what each poem is,
# written for this edition. XXIV's Latin title is set from the poem itself
# (the Latin Library's page repeats "PANEGYRICUS." above it by mistake).
_SID_POEMS = [
    "Preface to the Panegyric on Anthemius", "Panegyric on Anthemius",
    "To His Book", "Preface to the Panegyric on Majorian", "Panegyric on Majorian",
    "Preface to the Panegyric on Avitus", "Panegyric on Avitus",
    "To Priscus Valerianus", "To Felix",
    "Preface to the Epithalamium for Ruricius and Iberia",
    "Epithalamium for Ruricius and Iberia", "To Catullinus",
    "To the Emperor Majorian", "To Polemius",
    "Epithalamium for Polemius and Araneola", "Thanksgiving to Bishop Faustus",
    "To Ommatius", "The Baths of His Villa", "The Pool",
    "To His Brother-in-Law Ecdicius", "Fish Caught by Night",
    "The Castle of Pontius Leontius", "To Consentius", "Farewell to His Book",
]


SID_POEM_CORRECTIONS = {
    "fortis eui laeva regebat": "fortis cui laeva regebat",
    "constantis Iuli 115\n": "constantis Iuli\n",
    "Phoebigenam sese gaudebat haberi, 125\n": "Phoebigenam sese gaudebat haberi,\n",
    "caesis milibus ante cum ducentis 35\n": "caesis milibus ante cum ducentis\n",
    "â\x80\x93": "–",
    "Grraecia, ni pudor est: repÃ¤ratis": "Graecia, ni pudor est: reparatis",
    "pÅ\x8dnte sub ipso": "ponte sub ipso",
    "orbem sÃ¤t potuit": "orbem sat potuit",
    "BÃ¼rge, tibi": "Burge, tibi",
    "Ã¤st haec Teutonicas": "ast haec Teutonicas",
}


def _sid_poems(page: str) -> list[dict]:
    """The Latin Library's Carmina: one `<a name="n">` anchor per poem, a bold
    title, then stanzas as <p> with <br> between lines and every fifth line's
    number in <FONT Size=2>. XIV and XXII open with a prose letter whose
    paragraphs are numbered "1.", "2." like the Epistulae; those stay prose."""
    page = re.sub(r"(?is)<font size=2>\s*\d+\s*</font>", "", page)
    chunks = re.split(r'(?is)<a name="(\d+)">(?:\s*</a>)?\s*(?:<b>)?\s*CARMEN\s+[IVXL]+', page)
    poems = []
    for i in range(1, len(chunks), 2):
        n, body = int(chunks[i]), chunks[i + 1]
        # The page's own navigation follows the last poem.
        body = re.split(r"(?is)<p class=border|</body", body, maxsplit=1)[0]
        title_end = body.lower().find("</b>")
        title_lines = [_sid_text(x) for x in
                       re.split(r"(?is)<br\s*/?>", body[:title_end])]
        title_lines = [t for t in title_lines if t]
        sections = []
        for raw in re.findall(r"(?is)<p[^>]*>(.*?)(?=<p|$)", body[title_end + 4:]):
            lines = [_sid_text(x) for x in re.split(r"(?is)<br\s*/?>", raw)]
            lines = [re.sub(r"<([^<>]*)>", r"\1", l) for l in lines if l]
            if not lines:
                continue
            m = re.match(r"\d+\.\s+(.*)", lines[0])
            if m:
                # A prose preface: its later section numbers run inline
                # ("... patriam. 2. habes igitur ...").
                prose = re.sub(r"(\w)-\s+(\w)", r"\1\2",
                               " ".join([m.group(1)] + lines[1:]))
                prose = re.sub(r"(?<=[.;:?!])\s+\d+\.\s+(\w)",
                               lambda g: " " + g.group(1).upper(), prose)
                sections.append({"src": _cap(prose)})
            else:
                verse = "\n".join(lines)
                for damaged, corrected in SID_POEM_CORRECTIONS.items():
                    verse = verse.replace(damaged, corrected)
                sections.append({"src": verse, "verse": True})
        if not title_lines and sections:
            # XXII: the bold closes straight after "CARMEN XXII"; its title,
            # the salutation, is the paragraph that follows.
            title_lines = [sections.pop(0)["src"]]
        if len(title_lines) > 1:
            # IX: "AD FELICEM." and then a three-line dedication in capitals,
            # which is verse (hendecasyllables) and belongs to the poem.
            dedication = [ln[:1] + ln[1:].lower() for ln in title_lines[1:]]
            dedication = [re.sub(r"\b(sollius|apollinaris|felici|sidonius)\b",
                                 lambda g: g.group(1).capitalize(), ln)
                          for ln in dedication]
            sections.insert(0, {"src": "\n".join(dedication), "verse": True})
        title = title_lines[0] if title_lines else ""
        if n == 24:
            # The page heads it "PANEGYRICUS." by mistake and sets the real
            # title as the first line of the verse.
            title = "PROPEMPTICON AD LIBELLUM."
            first = sections[0]["src"].split("\n")
            if first[0].startswith("PROPEMPTICON"):
                sections[0]["src"] = "\n".join(first[1:])
        poems.append({"num": n, "title": title, "sections": sections})
    return poems


def sidonius() -> None:
    """Sidonius: the nine books of letters, then the 24 poems, as pre-paired
    sections (BookSpec.pairs_path).

    Latin: The Latin Library (Luetjohann's text). English for the letters:
    O. M. Dalton, The Letters of Sidonius (Oxford, 1915), as transcribed by
    Roger Pearse on tertullian.org. Both number every letter and every section,
    so the pairing is exact wherever the section numbers agree (130 of the 147
    letters). Where they do not -- one side merges two sections or leaves them
    unnumbered -- the whole letter is handed to the aligner as one section.

    The poems have no public-domain English (Anderson's Loeb, 1936, may well
    still be in copyright), so their chapters are marked `translate` and the
    build renders them with the latin repo's model."""
    s = _session()
    chapters, whole = [], []
    for book in range(1, 10):
        la = _sid_latin(s.get(f"https://www.thelatinlibrary.com/sidonius{book}.html",
                              timeout=60).text)
        en = _sid_english(s.get("https://www.tertullian.org/fathers/"
                                f"sidonius_letters_0{book}book{book}.htm", timeout=60).text)
        if [l["num"] for l in la] != [e["num"] for e in en]:
            raise SystemExit(f"Book {book}: letters do not line up "
                             f"({len(la)} Latin, {len(en)} English).")
        sections = []
        for l, e in zip(la, en):
            to = e["head"][0] if e["head"] else ""
            date = " ".join(e["head"][1:])
            sections.append({"heading": True, "src": f"{l['num']}. {l['head']}",
                             "tgt": f"{e['num']}. {to}" + (f" — {date}" if date else "")})
            if set(l["secs"]) == set(e["secs"]):
                sections += [{"src": _cap(l["secs"][k]), "tgt": e["secs"][k]}
                             for k in sorted(l["secs"])]
            else:
                whole.append(f"{book}.{l['num']}")
                sections.append({"src": "\n".join(_cap(l["secs"][k]) for k in sorted(l["secs"])),
                                 "tgt": "\n".join(e["secs"][k] for k in sorted(e["secs"]))})
        chapters.append({"title": f"Letters, Book {ROMAN[book - 1]}", "sections": sections})
        time.sleep(1)
    n_letters = sum(1 for c in chapters for x in c["sections"] if x.get("heading"))

    poems = _sid_poems(s.get("https://www.thelatinlibrary.com/sidoniuscarmina.html",
                             timeout=60).text)
    if [p["num"] for p in poems] != list(range(1, 25)):
        raise SystemExit(f"Carmina: expected poems 1-24, found {[p['num'] for p in poems]}")
    # Two poems follow a prose letter with a title of their own, set in
    # capitals at the head of the verse. They are headings, not lines to translate.
    subtitles = {"PRAEFATIO EPITHALAMII POLEMIO ET ARANEOLAE DICTI.":
                 "Preface to the Epithalamium for Polemius and Araneola",
                 "BURGUS PONTII LEONTII.": "The Castle of Pontius Leontius"}
    for p in poems:
        out = []
        for sec in p["sections"]:
            first, _, rest = sec["src"].partition("\n")
            if sec.get("verse") and first in subtitles:
                out.append({"heading": True, "src": first, "tgt": subtitles[first]})
                sec = {**sec, "src": rest}
            out.append(sec)
        p["sections"] = out
    for p, en_title in zip(poems, _SID_POEMS):
        roman = _roman(p["num"])
        chapters.append({
            "title": f"Poem {roman}: {en_title}", "translate": True,
            "sections": [{"heading": True, "src": f"CARMEN {roman}. {p['title']}",
                          "tgt": f"Poem {roman}. {en_title}"}] + p["sections"]})
    lines = sum(x["src"].count("\n") + 1 for p in poems for x in p["sections"] if x.get("verse"))

    path = OUT / "sidonius.json"
    path.write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    print(f"✓ Sidonius: {n_letters} letters in 9 books, 24 poems ({lines:,} lines of verse) → {path}")
    print(f"  {len(whole)} letter(s) paired whole (section numbers differ): {', '.join(whole)}")


def _roman(n: int) -> str:
    out = ""
    for v, s in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + s, n - v
    return out


SOURCES = {"parzival": parzival, "henriade": henriade, "messias": messias,
           "sidonius": sidonius,
           "nibelungen": nibelungen,
           "lusiadas_en": lusiadas_en,
           "gerusalemme": gerusalemme,
           "maldon": maldon,
           "battles": battles,
           "africa": africa,
           "pontano": pontano,
           "ocland": ocland}


def main(argv: list[str]) -> int:
    OUT.mkdir(exist_ok=True)
    wanted = argv or list(SOURCES)
    unknown = [w for w in wanted if w not in SOURCES]
    if unknown:
        print(f"Unknown source(s): {', '.join(unknown)}. "
              f"Known: {', '.join(SOURCES)}.", file=sys.stderr)
        return 2
    for name in wanted:
        print(f"• Fetching {name}…")
        SOURCES[name]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
