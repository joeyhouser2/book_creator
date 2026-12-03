"""Kudrun, second reading: Bartsch's text from the University of Toronto's copy.

fetch_kudrun.py reads Bartsch's 1865 scan with Tesseract and gets about half the
strophes with debris in them (stray marks, page furniture, a duplicated line, a
column of line numbers) and 57 not at all. archive.org's own OCR of the Toronto
copy of Bartsch's edition (item kudrunba00bartuoft, Brockhaus, with commentary)
reads the same poem far more cleanly, but it is a different printing, so it is
used as the *base* and the 1865 reading only repairs words the base got wrong.

How the strophes are found in the Toronto text: verse lines are the only lines
that have a run of four or more spaces (the caesura; commentary has two spaces
between words). Each strophe fetch_kudrun.py already numbered is matched to the
four consecutive verse lines that best resemble it (a monotone search, so a
strophe can never be matched to something earlier than the last one). A strophe
the first reading lost is filled from the lines that lie between its neighbours
when there are exactly four of them per missing strophe.

    from kudrun_toronto import improve
    strophes = improve(strophes)         # {n: [4 lines]} -> {n: [4 lines]}
"""
import html
import re
import sys
import unicodedata
import urllib.request
from collections import Counter
from pathlib import Path

from rapidfuzz import fuzz

URL = "https://archive.org/stream/kudrunba00bartuoft/kudrunba00bartuoft_djvu.txt"
CACHE = Path(__file__).parent / "cache" / "kudrun_toronto" / "djvu.txt"
LAST = 1705
GAP = "[strophe lost to OCR]"
WORD = re.compile(r"[A-Za-zÄÖÜäöüßÆæŒœ]+")
ACCENT = {0x0300, 0x0301, 0x0302}          # grave, acute, circumflex: the 1865 long-vowel marks


def fold(s: str) -> str:
    """Letters only, lower case, no diacritics: what two readings are compared on."""
    d = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in d if c.isalpha() and not unicodedata.combining(c))


def unaccent(s: str) -> str:
    d = unicodedata.normalize("NFD", s)
    return unicodedata.normalize("NFC", "".join(c for c in d if ord(c) not in ACCENT))


def source() -> list[str]:
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=120) as r:
            CACHE.write_bytes(r.read())
    return html.unescape(CACHE.read_text(encoding="utf-8", errors="replace")).splitlines()


def clean_part(p: str) -> str:
    p = re.sub(r"^\W*\d{1,4}\W*\s+(?=[A-Za-zÄÖÜäöü])", "", p.strip())
    # None of these marks is in the poem, so a word that has one is debris.
    # Digits and slashes are not in a verse line either (the strophe number is already gone).
    p = " ".join(t for t in p.split() if not re.search(r"[\^*~|<>{}\\_/■\d]", t))
    p = p.strip(" '\"`«»")
    p = re.sub(r"^[.,;:]+\s*", "", p)
    # Debris after the last word (',0 v/', a lone 'i'), but never the line's own punctuation.
    toks = p.split()
    while toks and len(fold(toks[-1])) <= 1 and not re.search(r"[A-Za-z]{2}", toks[-1]):
        toks.pop()
    return " ".join(toks)


def letters(p: str) -> float:
    return sum(c.isalpha() or c in " .,;:!?’'-" for c in p) / max(len(p), 1)


def verse_lines(lines: list[str]) -> list[tuple[str, int | None]]:
    """Every verse line of the poem as ('first half — second half', printed
    strophe number if the line opens with one), in order."""
    begin = next(i for i, l in enumerate(lines) if re.match(r"^1\s+Ez\s+wuohs\s+in\s+Irlande", l))
    out = []
    for l in lines[begin:]:
        if not re.search(r"\S\s{4,}\S", l):
            continue
        parts = [clean_part(p) for p in re.split(r"\s{4,}", l.strip())]
        parts = [p for p in parts if len(p) >= 4 and letters(p) > 0.8]
        if len(parts) >= 2:
            m = re.match(r"^\W{0,4}(\d{1,4})\s+(?=[A-Za-zÄÖÜäöü])", l)
            out.append((f"{parts[0]} — {parts[1]}", int(m.group(1)) if m else None))
    return out


def similar(a: str, b: str) -> float:
    return fuzz.ratio(fold(a), fold(b))


def best_start(cands: list[str], p: int, old: list[str], reach: int = 60):
    """The offset s in [p, p+reach] whose four lines best resemble `old`."""
    best, at = -1.0, -1
    olds = [fold(o) for o in old]
    for s in range(p, min(p + reach, len(cands) - 3)):
        sc = sum(max(fuzz.ratio(fold(cands[s + k]), o) for o in olds) for k in range(4)) / 4
        if sc > best:
            best, at = sc, s
    return best, at


def repair(base: str, other: list[str], vocab: Counter) -> str:
    """A base line with each unknown word replaced by the aligned word of the
    other reading when that one is known. Words are lined up by position, and
    only when both readings have the same number of words."""
    bw = base.split()
    cand = [fold(o) for o in other]
    best = max(other, key=lambda o: fuzz.ratio(fold(o), fold(base)), default="")
    ow = best.replace("—", " ").split()
    bw2 = base.replace("—", " ").split()
    if not best or len(ow) != len(bw2):
        return base
    out, k = [], 0
    for tok in base.split():
        if tok == "—":
            out.append(tok)
            continue
        o = ow[k]
        k += 1
        fb, fo = fold(tok), fold(o)
        if fb and fo and fb != fo and vocab[fb] < 2 <= vocab[fo]:
            m = WORD.search(o)
            tok = re.sub(WORD, lambda _m: unaccent(m.group(0)), tok, count=1) if m else tok
        out.append(tok)
    return " ".join(out)


def tidy_old(lines: list[str]) -> list[str]:
    """The first reading of a strophe the second could not place: debris words
    and lines out, a repeated line out, a wrapped tail joined, four lines at most."""
    out: list[str] = []
    for l in lines:
        l = clean_part(l.replace("—", " — "))
        l = re.sub(r"\s+", " ", l).replace(" — — ", " — ")
        if len(l) < 12 or letters(l) < 0.85:
            continue
        if any(fuzz.ratio(fold(l), fold(o)) > 85 for o in out):
            continue
        if out and "—" not in l and len(l) < 22:
            out[-1] += " " + l                       # the tail of a wrapped line
            continue
        out.append(l)
    return out[:4]


def improve(strophes: dict[int, list[str]]) -> dict[int, list[str]]:
    found = verse_lines(source())
    cands = [t for t, _ in found]
    printed = [n for _, n in found]
    vocab = Counter()
    for l in cands:
        vocab.update(fold(w) for w in WORD.findall(l))
    for b in strophes.values():
        for l in b:
            vocab.update(fold(w) for w in WORD.findall(l))
    got: dict[int, list[str]] = {}
    where: dict[int, int] = {}
    p = 0
    for n in range(1, LAST + 1):
        old = strophes.get(n)
        if not old or old == [GAP]:
            continue
        sc, at = best_start(cands, p, old)
        if at >= 0 and sc >= 62:
            got[n] = cands[at:at + 4]
            where[n] = at
            p = at + 4
    # Strophes the first reading never found: the lines between their neighbours.
    n = 1
    filled = 0
    while n <= LAST:
        if n in got:
            n += 1
            continue
        run_start = n
        while n <= LAST and n not in got:
            n += 1
        lo = where[run_start - 1] + 4 if run_start - 1 in where else 0
        hi = where[n] if n in where else len(cands)
        need = n - run_start
        if hi - lo == 4 * need:
            for k in range(need):
                got[run_start + k] = cands[lo + 4 * k: lo + 4 * k + 4]
                filled += 1
        else:
            # Extra or missing verse lines between the neighbours: trust the
            # strophe numbers printed in front of the lines, where they were read.
            for i in range(lo, hi):
                m = printed[i]
                if m is not None and run_start <= m < n and m not in got and i + 4 <= hi:
                    got[m] = cands[i:i + 4]
                    filled += 1
    out: dict[int, list[str]] = {}
    for n, lines in got.items():
        out[n] = [repair(l, strophes.get(n, []), vocab) for l in lines]
    kept = 0
    for n, b in strophes.items():
        if n not in out and b != [GAP]:
            out[n] = tidy_old(b)
            kept += 1
    print(f"{kept} strophes keep the first reading, tidied", file=sys.stderr)
    print(f"second reading: {len(got) - filled} strophes matched, {filled} filled from between neighbours, "
          f"{LAST - len(out)} still missing", file=sys.stderr)
    return out
