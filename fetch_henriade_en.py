"""The English of La Henriade: the 1797 rhymed translation (anonymous, Burton and Co.).

Source: archive.org `henriadeanepicp00voltgoog`, Google's scan, read by Google's
OCR. The book prints each canto's verse, then that canto's notes. This keeps the
verse of each canto, drops the Argument, notes, footnotes, page heads and the
line numbers printed every fifth line (which the OCR garbles: "345", "lo", "30Q"),
and writes input/henriade_en.txt with a "Canto N" heading per canto, one verse
line per line, in the shape make_book.py reads as tgt_path.

The English is a free rhymed version (a few passages added, a few sentiments
dropped), so it pairs with Voltaire's French by passage, not line for line.

    python fetch_henriade_en.py            # fetch (cached) and write
    python fetch_henriade_en.py --report   # also print per-canto line counts
"""
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
IDENT = "henriadeanepicp00voltgoog"
CACHE = ROOT / "cache" / "henriade_en" / f"{IDENT}.txt"
OUT = ROOT / "input" / "henriade_en.txt"
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]
MARK = re.compile(r"^\W{0,2}[*†‡♦•§¶]|^\(\w{1,2}\)|^\W*[a-z]\W{0,3}\)")
HEAD = re.compile(r"(?i)\bhenriade\b|^\W*[A-Z]\s?\d?\W*$|^\W*\d+\s*$|\bnotes?\b")
NOTE_WORDS = re.compile(r"(?i)translator|the original|note|ibid|see canto|author|our author")
NUMBER = re.compile(r"([,;:.!?)}\]'\"’])\s+(\S{1,4})$")


def text() -> list[str]:
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://archive.org/download/{IDENT}/{IDENT}_djvu.txt"
        CACHE.write_bytes(urllib.request.urlopen(url, timeout=120).read())
    return CACHE.read_text(encoding="utf-8", errors="replace").splitlines()


def bodies(lines: list[str]) -> list[list[str]]:
    """The verse region of each canto: from its 'CANTO N.' after the Argument to the
    first bare 'NOTES' line after it."""
    # A canto's verse is the long stretch between a "CANTO ..." heading and the next
    # bare "NOTES" line; the headings inside the notes sections are short stretches.
    seen: dict[int, int] = {}
    for i, l in enumerate(lines):
        if not re.match(r"^\s*CANTO\b[^a-z]{0,10}$", l):
            continue
        end = next((j for j in range(i + 1, len(lines)) if lines[j].strip() in ("NOTES", "NOTES.")), None)
        if end is None or end - i < 300:
            continue
        if any("ARGUMENT" in x for x in lines[i + 1:i + 60]):
            continue                      # the heading above the Argument, not the verse
        seen[end] = i                         # the last such heading before a NOTES is the verse's
    return [lines[i + 1:end] for end, i in sorted(seen.items())]


def verse(body: list[str]) -> list[str]:
    out = []
    for raw in body:
        l = raw.strip()
        if not l or HEAD.search(l):
            continue
        # The margin number after the line's punctuation, however the OCR read it.
        m = NUMBER.search(l)
        if m and (any(c.isdigit() for c in m.group(2)) or len(m.group(2)) <= 2):
            l = l[:m.start(2)].rstrip()
        # An opening quote the OCR turned into marks ("•*", "^*") is not a footnote mark:
        # a footnote line is long prose, which the length test below drops.
        l = re.sub(r"^[\^}«»•*♦†.]+\s*", "", l)
        if not (24 <= len(l) <= 62) or NOTE_WORDS.search(l):
            continue
        # Verse lines open with a capital or a quote; a lower-case start is allowed only
        # if the line ends like a verse (OCR makes "I" into "i").
        if not re.match(r"^[\"'“‘(A-Z]", l) and not re.search(r"[,;:.!?]$", l):
            continue
        out.append(l)
    return out


LEX = None
JUNK = "^*$}{~|"


def tidy(l: str) -> str:
    """Debris the OCR leaves in a verse line: marks where punctuation was, and a
    mark or digit inside a word, repaired only where one letter makes it a word."""
    global LEX
    if LEX is None:
        LEX = {w.lower() for w in (ROOT / "cache" / "english_lexicon.txt").read_text(encoding="utf-8").split()}
    l = re.sub(r"[%s]+\s*$" % re.escape(JUNK), "", l).rstrip()
    l = re.sub(r"[\s«»]*\d[\d\s]{0,4}$", "", l)   # a margin number the first pass missed
    l = re.sub(r"\s[%s]+\s" % re.escape(JUNK), " ", l)
    l = re.sub(r"\s\((?:\d{1,2}|[ivxl]{1,4}|[a-z])\)(?=\s|[,;:.!?]|$)", "", l)   # a note's reference mark

    def fix(m):
        w = m.group(0)
        if "'" in w or not re.search(r"[%s0-9]" % re.escape(JUNK), w):
            return w
        letters = re.sub(r"[%s0-9]" % re.escape(JUNK), "", w)
        if letters.lower() in LEX:
            return letters
        hits = set()
        for i, c in enumerate(w):
            if c in JUNK or c.isdigit():
                for x in "abcdefghilmnorstuwy":
                    cand = w[:i] + x + w[i + 1:]
                    if re.sub(r"[%s0-9]" % re.escape(JUNK), "", cand).lower() in LEX:
                        hits.add(re.sub(r"[%s0-9]" % re.escape(JUNK), "", cand))
        return next(iter(hits)) if len(hits) == 1 else letters
    return re.sub(r"[A-Za-z%s0-9']*[A-Za-z][A-Za-z%s0-9']*" % (re.escape(JUNK), re.escape(JUNK)), fix, l)


# Lines before a canto's first verse that are the tail of the notes before it.
DROP_FIRST = {7: 3}


def main() -> int:
    cantos = [[tidy(x) for x in verse(b)] for b in bodies(text())]
    for n, k in DROP_FIRST.items():
        cantos[n - 1] = cantos[n - 1][k:]
    if len(cantos) != 10:
        sys.exit(f"found {len(cantos)} cantos, expected 10")
    OUT.write_text("\n\n".join(f"Canto {ROMAN[i]}\n\n" + "\n".join(c) for i, c in enumerate(cantos)) + "\n",
                   encoding="utf-8")
    print(f"wrote {OUT}: {sum(map(len, cantos))} lines", file=sys.stderr)
    if "--report" in sys.argv:
        fr = (ROOT / "input" / "henriade_fr.txt").read_text(encoding="utf-8").split("\nChant ")
        for i, c in enumerate(cantos):
            print(f"Canto {ROMAN[i]:5} English {len(c):4d}   (first: {c[0][:50]})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
