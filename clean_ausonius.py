"""Tidy the Latin of input/ausonius.json after ocr_ausonius.py has written it.

The merged Latin reading is mostly good (about 2.5% of its words are not Latin
words, and many of those are rare names), but it keeps debris a reader sees:
bracket and bar marks where a line number or margin sign was, and single words
the OCR broke ("eflfugiensque", "illjtnens"). Two safe passes:

  1. marks that are in no Latin line are removed ("})per", "(|quod", "l)ono");
  2. a word that is not a Latin word is replaced by the one Latin word one edit
     away from it, when there is exactly one, it is not a capitalised name and
     the book uses it once. Anything ambiguous is left alone.

Idempotent, and it prints every change so they can be read. Run after
ocr_ausonius.py (which rewrites the file from its cache):

    python clean_ausonius.py            # apply
    python clean_ausonius.py --dry-run  # only list
"""
import json
import re
import string
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
PATH = ROOT / "input" / "ausonius.json"
LEXICON = ROOT / "cache" / "latin_lexicon.txt"
WORD = re.compile(r"[A-Za-z]+")
ALPHA = string.ascii_lowercase


def norm(w: str) -> str:
    """The lexicon spells u for v and i for j."""
    return w.lower().replace("v", "u").replace("j", "i")


def edits1(w: str):
    sp = [(w[:i], w[i:]) for i in range(len(w) + 1)]
    for a, b in sp:
        if b:
            yield a + b[1:]                          # delete
        if len(b) > 1:
            yield a + b[1] + b[0] + b[2:]            # swap
        for c in ALPHA:
            if b:
                yield a + c + b[1:]                  # replace
            yield a + c + b                          # insert


# What the scan does to letters: a pair read as one, one as a pair.
CONFUSIONS = [("ii", "u"), ("ii", "n"), ("rn", "m"), ("li", "h"), ("fl", "ff"), ("fi", "ff"),
              ("ln", "m"), ("cl", "d"), ("lj", "ll"), ("jl", "ll"), ("ii", "ll")]


def debris(line: str) -> str:
    # Marks where a margin number was. A leading "(" or "[" is real (a
    # parenthesis, an editor's bracket), so only combinations no line has.
    line = re.sub(r"^(?:\}\)|\)\)|\(\||\|\)|l\)|\}\}|\||!)\s*(?=[A-Za-z])", "", line)
    line = re.sub(r"(?<=[a-z])\}\)(?=[a-z])", "p", line)     # a p the scan read as a bracket pair
    return re.sub(r"\s+[\|\}\{]+\s*$", "", line)


LAT_WORDS = set("et cum non est ut in quod nec ad sed quae qui quam si per ab ex de aut atque nam tibi mihi sit esse".split())
EN_WORDS = set("the of and is to a in that for with his he as it you was by on be not are from at which".split())
# A footnote begins with a call mark and an abbreviation or a reference: "* cp. Hor. ...".
NOTE_START = re.compile(r"^[*•'`‘’\"]?\s*(?:cp\.|Cp\.|cf\.|Cf\.|sc\.|i\.e\.|e\.g\.|See|On the|For (?:this|the))")


def is_note(p: str) -> bool:
    """A paragraph of the English that is the editor's footnote, not the translation.

    Only the sure kinds: a short paragraph opening with cp./sc./i.e./See, and a
    paragraph of Latin (a quoted source) with almost no English in it. A line
    that merely begins with a footnote mark could be translation, so it stays."""
    w = re.findall(r"[A-Za-z]+", p.lower())
    if not w:
        return len(p) < 8
    if len(p) < 300 and NOTE_START.match(p):
        return True
    lat = sum(x in LAT_WORDS for x in w) / len(w)
    en = sum(x in EN_WORDS for x in w) / len(w)
    return lat > 0.06 and lat > en * 1.2 and len(p) < 500


def main() -> int:
    dry = "--dry-run" in sys.argv
    sys.stdout.reconfigure(encoding="utf-8")
    lex = {norm(w) for w in LEXICON.read_text(encoding="utf-8").split()}
    data = json.loads(PATH.read_text(encoding="utf-8"))

    use = Counter()
    for ch in data["chapters"]:
        for s in ch["sections"]:
            if not s.get("heading"):
                use.update(norm(w) for w in WORD.findall(s["src"]))

    def known(w: str) -> bool:
        return norm(w) in lex or bool(re.fullmatch(r"[IVXLCDMivxlcdm]+", w))

    def fix(w: str) -> str | None:
        if known(w) or len(w) < 4 or w[0].isupper() or w.isupper() or use[norm(w)] > 1:
            return None
        found = set()
        low = w.lower()
        # Only the shapes a scan confuses. Any word one letter away would also
        # "fix" real archaisms (cognoscier, conmemorare) and rare words.
        for a, b in CONFUSIONS:
            for m in re.finditer(a, low):
                e = low[:m.start()] + b + low[m.end():]
                if norm(e) in lex:
                    found.add(e)
        # one word glued to another with a stray letter between: leave alone
        if len(found) == 1:
            return next(iter(found))
        return None

    changes = []
    for ch in data["chapters"]:
        for s in ch["sections"]:
            if s.get("heading"):
                continue
            out = []
            for line in s["src"].split("\n"):
                new = debris(line)
                new = WORD.sub(lambda m: fix(m.group(0)) or m.group(0), new)
                if new != line:
                    changes.append((line, new))
                out.append(new)
            s["src"] = "\n".join(out)
    dropped = []
    for ch in data["chapters"]:
        for s in ch["sections"]:
            if s.get("heading"):
                continue
            ps = s["tgt"].split("\n\n")
            keep = [p for i, p in enumerate(ps) if i == 0 or not is_note(p)]
            dropped += [p for i, p in enumerate(ps) if i and is_note(p)]
            s["tgt"] = "\n\n".join(keep)
    for a, b in changes:
        print(f"- {a}\n+ {b}")
    for p in dropped:
        print(f"x {p[:120]}")
    print(f"{len(dropped)} footnote paragraph(s) removed from the English", file=sys.stderr)
    print(f"{len(changes)} line(s) changed", file=sys.stderr)
    if not dry:
        PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
