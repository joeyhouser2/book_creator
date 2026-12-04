"""Clean the OCR of Ocland's Latin (1580) before it is paired with Sharrock.

The scan's text (long s already expanded by fetch_sources.py) is a stream of
hexameters with the page's other furniture mixed in: running heads ("PRALIA",
"ANGLORVM"), page and line numbers, marginal notes, and the fragments of
ornamental capitals ("{ arolus" for "Carolus"). This keeps verse lines and
repairs what can be repaired safely; it never "corrects" a word it cannot
identify, because humanist Latin (hec, michi, queque, Suffolcus) is not
classical Latin and a classical word list would damage it.

    from clean_ocland import clean
    lines = clean(lines)
"""
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
LEXICON = ROOT / "cache" / "latin_lexicon.txt"
WORD = re.compile(r"[A-Za-z]+")
HEADS = re.compile(r"^\W*(?:PR\w{0,2}LIA|ANGLORVM|ANGLORUM|LIBER\s+\w+|[A-Z]\s?\d?%?|[IVXLC]+)\W*$")
# What a scan makes of a letter, both ways; only these substitutions are tried.
# The long s is the one that matters: f for s ("eftu", "geftis"). Letter pairs
# that look alike (p/r, n/u, l/t) are NOT tried: they turned one real word into
# another ("ciuei" -> "cinei") as often as they fixed one.
CONFUSIONS = [("ft", "st"), ("fl", "st"), ("f", "s"), ("ii", "u"), ("ii", "n"),
              ("rn", "m"), ("li", "h")]

_lex: set[str] | None = None


def norm(w: str) -> str:
    return w.lower().replace("v", "u").replace("j", "i")


def lex() -> set[str]:
    global _lex
    if _lex is None:
        _lex = {norm(w) for w in LEXICON.read_text(encoding="utf-8").split()}
    return _lex


def known(w: str) -> bool:
    return norm(w) in lex() or bool(re.fullmatch(r"[IVXLCDMivxlcdm]+", w))


def repair_word(w: str) -> str:
    """One scan-shaped substitution that makes a lower-case non-word a word,
    and only when exactly one does. Capitalised words (names) are left alone."""
    if known(w) or len(w) < 3 or not w.islower():
        return w
    found = set()
    for a, b in CONFUSIONS:
        for m in re.finditer(a, w):
            cand = w[:m.start()] + b + w[m.end():]
            if norm(cand) in lex():
                found.add(cand)
    return next(iter(found)) if len(found) == 1 else w


def drop_cap(line: str) -> str:
    """'{ arolus hanc orat' -> 'Carolus hanc orat': an ornamental capital the
    scan lost or turned into a bracket. Restored only when one capital makes a
    word."""
    m = re.match(r"^[\{\(\[\|<«\s]+([a-z]{3,})\b", line)
    if not m:
        return line
    frag = m.group(1)
    forms = {frag, frag.replace("ft", "st"), frag.replace("f", "s")}
    hits = [c for c in "ABCDEFGHILMNOPQRSTVU" if any(norm(c + f) in lex() for f in forms)]
    if len(hits) == 1:
        f = next(f for f in forms if norm(hits[0] + f) in lex())
        return hits[0] + f + line[m.end():]
    if len(hits) == 1:
        return hits[0] + frag + line[m.end():]
    return line[m.start(1):]


def is_verse(line: str) -> bool:
    letters = sum(c.isalpha() for c in line)
    if letters < 22 or HEADS.match(line):
        return False
    if letters / max(len(line), 1) < 0.65:
        return False
    words = WORD.findall(line)
    # A hexameter has words of ordinary length; marginal notes are abbreviated.
    return len(words) >= 4 and sum(known(w) for w in words) / len(words) >= 0.4


def tidy(line: str) -> str:
    line = line.strip()
    # A marginal note run into the start of the line: its last word ends in a hyphen.
    line = re.sub(r"^(?:\S+\s+){0,2}[A-Za-z]{2,}-\s+(?=[A-Z])", "", line)
    line = re.sub(r"^[\s\-—–*>«»·•:]+", "", line)
    line = re.sub(r"\s+\d{1,3}\s*$", "", line)                 # a line count in the margin
    line = re.sub(r"\s+[|\\/]+\s*\w{0,2}\s*$", "", line)
    line = WORD.sub(lambda m: repair_word(m.group(0)), line)
    return drop_cap(line).strip()


def clean(lines: list[str]) -> list[str]:
    kept = [tidy(l) for l in lines]
    out = [l for l in kept if is_verse(l)]
    print(f"clean_ocland: {len(lines)} lines in, {len(out)} verse lines out", file=sys.stderr)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    src = [l for l in (ROOT / "input" / "ocland_la_poem.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    new = clean(src)
    dropped = Counter(l for l in src if not is_verse(tidy(l)))
    print("--- sample dropped")
    for l in list(dropped)[:70]:
        print("x", l)
    print("--- sample changed")
    k = 0
    for l in src:
        t = tidy(l)
        if is_verse(t) and t != l and k < 70:
            print("-", l, "\n+", t)
            k += 1
