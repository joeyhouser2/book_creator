"""Cut a verse text into passages and pair each with a hand-made English paragraph.

For books whose machine English was thrown out and retranslated passage by passage
(see fetch_hesperis_pairs.py, which does the same for Hesperis).

    python pair_chunks.py dump  input/x_la.txt --prefix X --out DIR   # batches to translate
    python pair_chunks.py build input/x_la.txt --prefix X --en input/x_en.txt --out input/x_pairs.json

A line that starts a book is any that matches --heading (default: Liber/Book/Canto/
Cantus/Chapter + a numeral). Passages run 10 to 16 lines and end at a sentence
break; a tail under 5 lines joins the previous passage. The ids (X01-001 ...) come
from that rule, so changing it moves them: `build` stops if any id has no English.
The English file is "## X01-001" headings each followed by one paragraph.
"""
import argparse
import json
import re
import sys
from pathlib import Path

END = re.compile(r"[.?!;:…]['’”\"]?$")
HEAD = r"^(liber|book|canto|cantus|chapter|pars|part|carmen|ecloga|elegia)\b.*$"
# What a real chapter heading looks like: the word and a numeral, nothing else.
REAL = re.compile(r"^(liber|book|canto|cantus|chapter|part|carmen|ecloga|elegia)\s+[IVXLC\d]+\.?$", re.I)


def read(path: str, heading: str):
    books, cur = [], None
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(heading, line, re.I) and len(line) < 60:
            cur = {"title": line, "lines": []}
            books.append(cur)
        else:
            if cur is None:
                cur = {"title": "", "lines": []}
                books.append(cur)
            cur["lines"].append(line)
    return books


def chunk(books, prefix):
    out = []
    for bi, b in enumerate(books, 1):
        ls, i, n = b["lines"], 0, 0
        while i < len(ls):
            j = min(i + 10, len(ls))
            while j < len(ls) and j - i < 16 and not END.search(ls[j - 1]):
                j += 1
            if len(ls) - j < 5:
                j = len(ls)
            n += 1
            out.append({"id": f"{prefix}{bi:02d}-{n:03d}", "book": bi, "title": b["title"], "lines": ls[i:j]})
            i = j
    return out


def english(path):
    tr, cur = {}, None
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"## (\S+)$", raw.strip())
        if m:
            cur = m.group(1)
            tr[cur] = []
        elif cur and raw.strip():
            tr[cur].append(raw.strip())
    return {k: " ".join(v) for k, v in tr.items()}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["dump", "build"])
    ap.add_argument("src")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--heading", default=HEAD)
    ap.add_argument("--en")
    ap.add_argument("--out", required=True)
    ap.add_argument("--batch-lines", type=int, default=330)
    a = ap.parse_args()
    books = read(a.src, a.heading)
    cs = chunk(books, a.prefix)
    if a.mode == "dump":
        d = Path(a.out)
        d.mkdir(parents=True, exist_ok=True)
        batch, size, k = [], 0, 0
        def flush():
            nonlocal batch, size, k
            if batch:
                k += 1
                (d / f"b{k:02d}.txt").write_text(
                    "\n\n".join(f"## {c['id']}\n" + "\n".join(c["lines"]) for c in batch),
                    encoding="utf-8")
                batch, size = [], 0
        for c in cs:
            batch.append(c)
            size += len(c["lines"])
            if size >= a.batch_lines:
                flush()
        flush()
        print(f"{len(cs)} passages, {sum(len(c['lines']) for c in cs)} lines, {k} batch file(s) in {d}")
        return
    tr = english(a.en)
    missing = [c["id"] for c in cs if not tr.get(c["id"])]
    extra = sorted(set(tr) - {c["id"] for c in cs})
    if missing or extra:
        sys.exit(f"ids do not line up. No English for: {missing[:10]}; English with no Latin: {extra[:10]}")
    chapters, pending = [], []
    for bi, bk in enumerate(books, 1):
        title = bk["title"]
        # A verse line that merely begins "Pars ..." or "Liber ..." matches the loose
        # --heading regex. It is not a chapter: the line goes back into the text as
        # the first line of the next passage (a "book" with no lines of its own just
        # waits for one), and the passages join the previous chapter.
        stray = bool(title) and not REAL.match(title) and bool(chapters)
        mine = [c for c in cs if c["book"] == bi]
        if stray:
            pending.append(title)
        secs = []
        for c in mine:
            lines = pending + c["lines"]
            pending = []
            if c["id"].endswith("-001") and not stray:   # first line alone, for the opener's display face
                secs.append({"paired": True, "src": lines[0], "tgt": ""})
                secs.append({"paired": True, "src": "\n".join(lines[1:]), "tgt": tr[c["id"]]})
            else:
                secs.append({"paired": True, "src": "\n".join(lines), "tgt": tr[c["id"]]})
        if stray:
            chapters[-1]["sections"].extend(secs)
        elif mine:
            chapters.append({"title": title or f"Part {bi}", "sections": secs})
    if pending:
        sys.exit(f"lines left over after the last passage: {pending}")
    Path(a.out).write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {a.out}: {len(chapters)} chapter(s), {len(cs)} passages")


if __name__ == "__main__":
    main()
