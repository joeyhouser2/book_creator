"""The English of Der letzte Ritter: John Osborne Sargent's verse translation (1871).

Source: archive.org `cu31924026169460`, Cornell University Library's copy of "The
Last Knight: a romance-cycle by Anastasius Gruen, translated, with notes, by John
Osborne Sargent" (Boston: Ticknor and Fields, 1871), read by archive.org's OCR.
(The Boston Public Library copy, `lastknightromanc00grun`, reads worse and is
kept only as a cross-check.) The book prints the verse, then the translator's
notes. This keeps the verse of the eighteen romances Sargent translated (Gruen's
Romanzen 3-20), drops the contents, page heads, running titles, sub-headings,
dates, notes and the OCR's debris, rejoins verse lines the page broke in two, and
writes input/letzte_ritter_en.txt with a "Kapitel N. Title" heading per romance, N
being the German's number so the two sides pair one to one.

Sargent abridged: he gives about half of Gruen's stanzas, in order. The verse
preface (Kapitel 1) and dedication (Kapitel 2) are not in his book at all.

    python fetch_letzte_ritter_en.py            # fetch (cached) and write
    python fetch_letzte_ritter_en.py --report   # also list per-romance line counts
    python fetch_letzte_ritter_en.py --openings # also list each romance/part opening as repaired
"""
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
IDENT = "cu31924026169460"
CACHE = ROOT / "cache" / "letzte_ritter_en" / "cornell.txt"
OUT = ROOT / "input" / "letzte_ritter_en.txt"

# German chapter number, Sargent's title, and the line of the OCR (1-based) where the
# romance's date or first sub-heading sits, just below its title.
SECTIONS = [
    (3, "The Ruler's Cradle", 381),
    (4, "The Young Prince", 559),
    (5, "Austria and Burgundy", 649),
    (6, "The Eagle and the Lily", 1103),
    (7, "Love's Parting", 1547),
    (8, "Max and Flanders", 1753),
    (9, "Maximilian, Roman King", 1997),
    (10, "Throne and Tripod", 2065),
    (11, "St. Martin's Wall", 2640),
    (12, "Max before Vienna", 2802),
    (13, "German Usage", 3042),
    (14, "Knights and Freemen", 3181),
    (15, "The Fight at the Grave", 3825),
    (16, "The Last Victory", 4296),
    (17, "Max in Augsburg", 4663),
    (18, "The Prince", 4937),
    (19, "Return Home", 5067),
    (20, "Knight Venturesome", 5566),
]
END = 5690     # NOTES AND ILLUSTRATIONS begins at 5694

# The first verse line of a romance and of each numbered part opens with an
# ornamental capital the OCR dropped or smeared ("HITHER," for "Whither,"). What
# the OCR read, up to and including the first words (found within the first 16
# characters) -> what the line starts with. Written by reading the scan against
# the sense of the verse and, where the English alone left doubt, the German.
OPENINGS = {
    "HITHER,": "Whither,",
    "VINE-DRESSER": "A vine-dresser",
    "Treves there sit^": "At Trèves there sit",
    "HE moon": "The moon",
    "AX alone": "Max alone",
    "HE feather'd": "The feather'd",
    "T Bruges": "At Bruges",
    "HILE here": "While here",
    "ORSOOTH,": "Forsooth,",
    "VERY morning": "Every morning",
    "HERE is a Northland": "There is a Northland",
    "N the market-place": "In the market-place",
    "HEN spring": "When spring",
    "HE night": "The night",
    "HE royal": "The royal",
    "ITH a smiling": "With a smiling",
    "HY sounds": "Why sounds",
    "GOLDEN crown": "A golden crown",
    "HE guild-masters": "The guild-masters",
    "IES yet": "Lies yet",
    "IR COPPENOLL": "Sir Coppenoll",
    "URIED once": "Buried once",
    "AX look'd": "Max look'd",
    "ELCOME, master": "Welcome, master",
    "AX on": "Max on",
    "ELCOME, ye hearts": "Welcome, ye hearts",
    "N a hill-side": "On a hill-side",
    "HERE where the Kaiser's": "There where the Kaiser's",
    "IN the grave": "In the grave",
    "HIS rush": "This rush",
    "ITANDS graved": "Stands graved",
    "N the field in front": "On the field in front",
    "N Switzerland": "In Switzerland",
    "HO is it": "Who is it",
    "HE Duke George": "The Duke George",
    "R0M Kuffstein": "From Kuffstein",
    "T Cologne": "At Cologne",
    "WO allied": "Two allied",
    "HERE stood": "There stood",
    "STATELY castle": "A stately castle",
    "HE heart of everj'- mortal": "The heart of every mortal",
    "RINCE, soldier-lad": "Prince, soldier-lad",
    "THAX would": "Max would",
    "IGH on the ridge": "High on the ridge",
    "IGH over the vale": "High over the vale",
    "BOAT was": "A boat was",
    "T Wels,": "At Wels,",
    "HE early dawn": "The early dawn",
}
OPENING_LOG: list[str] | None = None


def text() -> list[str]:
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://archive.org/download/{IDENT}/{IDENT}_djvu.txt"
        CACHE.write_bytes(urllib.request.urlopen(url, timeout=120).read())
    return CACHE.read_text(encoding="utf-8", errors="replace").splitlines()


def letters(s: str) -> str:
    return re.sub(r"[^A-Za-z]", "", s)


def is_debris(l: str) -> bool:
    """A page head, running title, sub-heading, date, plate mark or stray scrap."""
    a = letters(l)
    if len(a) < 3:
        return True
    if re.match(r"^\(?[\dIiSl]{3,4}\W*[\dIiSl]{0,4}\W*\)?\W*$", l):      # (1459.)  (1503-1505.)  (IS 1 8.)
        return True
    if re.match(r"^\(.*\b\d{4}\W*\)?$", l):                              # (February to May, 1488.)
        return True
    if re.match(r"^\s*\d{1,3}\b", l) and len(l) <= 48:                   # 14 AUSTRIA AND BURGUNDY.
        return True
    if re.search(r"\s\d{1,3}\W*$", l) and sum(c.isupper() for c in a) >= 0.6 * len(a) and len(l) <= 48:
        return True                                                      # THE KRANENBURG. 65
    if re.match(r"^[IVXLil1]{1,5}[.,]\s+\S", l) and sum(c.isupper() for c in a) >= 0.6 * len(a):
        return True                                                      # II. CHARLES'S DEATH.
    if len(l) <= 50 and sum(c.isupper() for c in a) >= 0.7 * len(a) and len(a) >= 5 and not re.search(r"[,;:!?]$", l):
        return True                                                      # a running title
    return False


def tidy(l: str) -> str:
    l = l.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    l = re.sub(r"\s*[|¦\\]+\s*$", "", l)                            # a page-edge bar after the line
    l = re.sub(r"\s+[|¦]+\s+", " ", l)
    l = re.sub(r"[«»§¶©®°¬�]+", "", l)
    l = re.sub(r"^[\s_.~*—-]+(?=[A-Za-z\"'(])", "", l)              # a smear before the line
    l = re.sub(r"\s[~$*]+$", "", l)                                      # a smear after it
    l = re.sub(r"\s\^+(?=\s)", "", l)                                    # a caret between words
    l = re.sub(r"^T([ft])\b", r"I\1", l)                                 # "Tf now" for "If now"
    l = re.sub(r"(?<=[\"'])T([ft])\b", r"I\1", l)
    l = re.sub(r"\b(with|such|in|of|for|on|at|as|by|to|from)a\b", r"\1 a", l)
    l = re.sub(r"\s+", " ", l).strip()
    return l


# Word-level repairs. FIXES are explicit; CONFUSIONS are letter groups the OCR swaps,
# tried one at a time, and a repair is accepted only for a word the word list lacks and
# only if exactly one candidate is in it.
FIXES = {
    "IVIax": "Max", "IVIax's": "Max's", "Hke": "like", "T'he": "The", "th6": "the", "lov6": "love",
    "Cr^vecceur": "Crevecoeur", "Crfevecceur": "Crevecoeur", "Crevecceur": "Crevecoeur",
    "CoppenoU": "Coppenoll", "CoppenoU's": "Coppenoll's", "Emershofif": "Emershoff", "Kufistein's": "Kuffstein's",
    "Idng": "King", "Lthe": "the", "Ienceforth": "Henceforth", "Wheredo": "Where do",
    "'You'il": "You'll", "You'il": "You'll", "joked": "joked", "arm^d": "arm'd",
}
CONFUSIONS = [("li", "h"), ("lj", "h"), ("Ji", "h"), ("H", "ll"), ("H", "li"), ("U", "ll"), ("6", "e"),
              ("6", "o"), ("rn", "m"), ("ii", "u"), ("ji", "n"), ("il", "d"), ("tj", "d"), ("j", "y"),
              ("fi", "ti"), ("ff", "ft"), ("^", ""), ("^", "e")]
REPAIRS: list[tuple[str, str]] = []
LEX: set[str] | None = None


def lexicon() -> set[str]:
    global LEX
    if LEX is None:
        words = (ROOT / "cache" / "english_lexicon.txt").read_text(encoding="utf-8").splitlines()
        LEX = {w.split("	")[0].lower() for w in words if w.strip()}
    return LEX


def repair_words(l: str) -> str:
    lex = lexicon()

    def fix(m: re.Match) -> str:
        w = m.group(0)
        if w in FIXES:
            return FIXES[w]
        core = w.strip("'-")
        if not core or core.lower() in lex or all(p.lower() in lex for p in core.split("-")):
            return w
        if core.lower().endswith(("'s", "'d")) and core.lower()[:-2] in lex:
            return w
        hits = set()
        for a, b in CONFUSIONS:
            start = 0
            while (i := w.find(a, start)) >= 0:
                cand = w[:i] + b + w[i + len(a):]
                if cand.strip("'-").lower() in lex:
                    hits.add(cand)
                start = i + 1
        if len(hits) == 1:
            new = next(iter(hits))
            REPAIRS.append((w, new))
            return new
        return w
    return re.sub(r"[A-Za-z0-9^][A-Za-z0-9'^\-]*", fix, l)


SECOND = ROOT / "cache" / "letzte_ritter_en" / "sargent.txt"
SECOND_PAIRS: list[tuple[str, str]] = []
_second: list[str] | None = None


def unknown(w: str) -> bool:
    core = w.strip("'-.,;:!?\"()")
    lex = lexicon()
    if len(core) < 2 or not core.isalpha() or core[0].isupper() and not core.isupper():
        return False
    return core.lower() not in lex and not all(p.lower() in lex for p in core.split("-"))


def second_reading(l: str) -> str:
    """For a line with a word the list lacks, look for the same line in the other scan
    (Boston Public Library's, which reads differently) and take its word where that
    one is in the list and ours is not."""
    global _second
    import difflib
    toks = l.split()
    if not any(unknown(t) for t in toks):
        return l
    if _second is None:
        _second = [tidy(x) for x in SECOND.read_text(encoding="utf-8", errors="replace").splitlines()[330:7700]]
        _second = [x for x in _second if len(x) > 20]
    m = difflib.get_close_matches(l, _second, n=1, cutoff=0.72)
    if not m:
        return l
    theirs = m[0].split()
    sm = difflib.SequenceMatcher(None, toks, theirs, autojunk=False)
    lex = lexicon()
    out = list(toks)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                a, b = toks[i1 + k], theirs[j1 + k]
                bc = b.strip("'-.,;:!?\"()")
                if unknown(a) and bc.isalpha() and bc.lower() in lex:
                    pre = re.match(r"^\W*", a).group(0)
                    post = re.search(r"\W*$", a).group(0)
                    out[i1 + k] = pre + bc + post
                    SECOND_PAIRS.append((a, pre + bc + post))
    return " ".join(out)


def fix_opening(l: str) -> str:
    for old, new in OPENINGS.items():
        i = l.find(old)
        if 0 <= i <= 16:
            return new + l[i + len(old):]
    return l


def verse_lines(raw: list[str]) -> list[str]:
    """Verse lines of one romance, with each wrapped line joined to its tail. The
    first verse line of the romance and of each numbered part goes through fix_opening()."""
    out: list[str] = []
    gaps: list[bool] = []          # a wide blank gap (a stanza break) before out[i]
    blanks = 0
    fresh = True
    for r in raw:
        l = tidy(r)
        if not l:
            if not r.strip():
                blanks += 1
            continue
        if is_debris(l):
            if re.match(r"^[IVXLil1]{1,5}[.,]\s", l) or re.match(r"^\(", l):
                fresh = True
            continue
        if len(l) < 34 and not l[0].islower():
            toks = [t for t in re.findall(r"[A-Za-z']+", l)]
            if toks and sum(1 for t in toks if t.lower() not in lexicon()) * 2 >= len(toks):
                continue                                   # a title the OCR read as scraps
        if fresh:
            if len(l) < 32:
                continue                                   # a sub-heading the OCR read as scraps
            fresh = False
            l = fix_opening(l)
            if OPENING_LOG is not None:
                OPENING_LOG.append(l)
        # The tail of a verse line too long for the page: short, no capital to open a
        # verse, and the line before it did not end like a verse.
        elif out and len(l) <= 44 and l[0].islower():
            # The tail of a verse line too long for the page: Sargent's verse lines all
            # open with a capital, so a short line that opens with a small letter is the
            # rest of the line before it.
            l = repair_words(l)
            if out[-1].endswith("-"):
                out[-1] = out[-1][:-1] + l
            else:
                out[-1] = out[-1] + " " + l
            continue
        out.append(second_reading(repair_words(l)))
        gaps.append(blanks >= 2)
        blanks = 0
    return out, gaps


def stanzas(lines: list[str], gaps: list[bool]) -> list[list[str]]:
    """Sargent's stanzas are four lines. The scan sets them off with a wide gap, but
    a page break also leaves one, and a dropped line breaks the count of four; so
    a stanza ends at four lines, or at a wide gap once it has three."""
    out: list[list[str]] = []
    cur: list[str] = []
    for l, g in zip(lines, gaps):
        if cur and (len(cur) == 4 or (g and len(cur) >= 3)):
            out.append(cur)
            cur = []
        cur.append(l)
    if cur:
        out.append(cur)
    return out


def main() -> int:
    global OPENING_LOG
    if "--openings" in sys.argv:
        OPENING_LOG = []
    lines = text()
    out: list[str] = []
    report: list[str] = []
    starts = [s[2] for s in SECTIONS] + [END]
    for k, (n, title, start) in enumerate(SECTIONS):
        v, gaps = verse_lines(lines[start - 1:starts[k + 1] - 1])
        st = stanzas(v, gaps)
        out.append(f"Kapitel {n}. {title}\n\n" + "\n\n".join("\n".join(s) for s in st))
        report.append(f"Kapitel {n:2d}  {title:28s} {len(v):4d} lines  ({len(v) / 4:.0f} stanzas)")
    OUT.write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {OUT}", file=sys.stderr)
    if OPENING_LOG is not None:
        print("\n".join(OPENING_LOG), file=sys.stderr)
        print("repairs:", ", ".join(f"{a}->{b}" for a, b in REPAIRS), file=sys.stderr)
        print("second reading:", ", ".join(f"{a}->{b}" for a, b in SECOND_PAIRS), file=sys.stderr)
    if "--report" in sys.argv:
        print("\n".join(report), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
