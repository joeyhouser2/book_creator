"""Pair Basinio's Hesperis (Latin) with its English, chunk by chunk.

Reads input/hesperis_la.txt (written by fetch_basinio.py) and input/hesperis_en.txt
(the English, one "## L01-001" heading per chunk), and writes input/hesperis_pairs.json
for config/hesperis.yaml's `pairs_path`.

The chunk ids come from the Latin: each book is cut into runs of 10 to 16 lines that
end at a sentence break (a tail under 5 lines joins the previous chunk). Change that
rule and the ids move, so the English file would no longer line up; this script checks
that every id has English and stops if not.

Run with:  python fetch_hesperis_pairs.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
LATIN = ROOT / "input" / "hesperis_la.txt"
ENGLISH = ROOT / "input" / "hesperis_en.txt"
OUT = ROOT / "input" / "hesperis_pairs.json"

END = re.compile(r"[.?!;:…]['’”\"]?$")
ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII"]


def books() -> list[dict]:
    out, cur = [], None
    for raw in LATIN.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        m = re.match(r"LIBER (\d+)$", line)
        if m:
            cur = {"book": int(m.group(1)), "lines": []}
            out.append(cur)
        elif line:
            cur["lines"].append(line)
    return out


def chunks(bks: list[dict]) -> list[dict]:
    res = []
    for b in bks:
        ls, i, n = b["lines"], 0, 0
        while i < len(ls):
            j = min(i + 10, len(ls))
            while j < len(ls) and j - i < 16 and not END.search(ls[j - 1]):
                j += 1
            if len(ls) - j < 5:
                j = len(ls)
            n += 1
            res.append({"id": f"L{b['book']:02d}-{n:03d}", "book": b["book"], "lines": ls[i:j]})
            i = j
    return res


def english() -> dict[str, str]:
    tr, cur = {}, None
    for raw in ENGLISH.read_text(encoding="utf-8").splitlines():
        m = re.match(r"## (L\d\d-\d{3})$", raw.strip())
        if m:
            cur = m.group(1)
            tr[cur] = []
        elif cur and raw.strip():
            tr[cur].append(raw.strip())
    return {k: " ".join(v) for k, v in tr.items()}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    cs, tr = chunks(books()), english()
    missing = [c["id"] for c in cs if not tr.get(c["id"])]
    extra = sorted(set(tr) - {c["id"] for c in cs})
    if missing or extra:
        sys.exit(f"ids do not line up. No English for: {missing[:10]}; English with no Latin: {extra[:10]}")
    chapters = []
    for bk in sorted({c["book"] for c in cs}):
        secs = []
        for c in (x for x in cs if x["book"] == bk):
            # The first line of a book stands alone, so the opener's display face
            # is not swamped by a whole passage.
            if c["id"].endswith("-001"):
                first, rest = c["lines"][:1], c["lines"][1:]
                secs.append({"paired": True, "src": "\n".join(first), "tgt": ""})
                secs.append({"paired": True, "src": "\n".join(rest), "tgt": tr[c["id"]]})
            else:
                secs.append({"paired": True, "src": "\n".join(c["lines"]), "tgt": tr[c["id"]]})
        chapters.append({"title": f"Liber {ROMAN[bk]}", "sections": secs})
    OUT.write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT.name}: {len(chapters)} books, {len(cs)} paired passages, "
          f"{sum(len(c['lines']) for c in cs)} Latin lines")


if __name__ == "__main__":
    main()
