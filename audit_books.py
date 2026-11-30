"""Keep local models proofreading the catalogued books, and collect what they flag.

Three jobs, run as separate processes so the two chat models can each have a
graphics card:

    python audit_books.py pairs   # which English sits beside the wrong original
    python audit_books.py audit   --host http://127.0.0.1:11434 --model qwen3:14b
    python audit_books.py confirm --host http://127.0.0.1:11435 --model gemma3:12b
    python audit_books.py report  # rewrite the report from what is saved

`audit` reads every book's EPUB (what is actually printed), a passage at a time,
and saves what the model flags: text that does not belong, scan damage and, for
machine translations, errors of meaning. `confirm` has a second model check each
flag, so that those both agree on can be read first. Both save as they go and can
be stopped and restarted; a passage is only read again if its text changes.
Create output/audit/STOP to make running jobs finish and exit.

`pairs` does not use a chat model. Asked whether two sides correspond, small
models call most good verse translations "a different passage", so that question
goes to a sentence-embedding model (LaBSE) instead.

Findings are leads for a person to check, not corrections. Nothing here edits a
book. Results are in output/audit/: REPORT.md, one file per book, and the logs.
"""
from __future__ import annotations

import argparse
import ast
import collections
import ctypes
import datetime as dt
import hashlib
import html
import itertools
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parent
OUT = REPO / "output"
AUDIT = OUT / "audit"
VERSION = "v3"                 # bump to have every passage read again
WINDOW = 600                   # characters of original gathered into a passage
LIMIT = 2600                   # longest side sent to the model

TYPES = {
    "junk": "text that does not belong (notes, page furniture, web text)",
    "garbled": "unreadable or scan-damaged text",
    "mistranslation": "meaning wrong",
    "missing": "part of the original not translated",
    "untranslated": "left untranslated or repeating",
}
# What the model may report, by how the passage was made.
ALLOWED = {
    "human": ["junk", "garbled"],
    "single": ["junk", "garbled"],
    "machine": list(TYPES),
}
SEVERITY = ["high", "medium", "low"]
# The reason comes before the verdict, so that the verdict follows from it.
CONFIRM_SCHEMA = {
    "type": "object", "required": ["quote_means", "reason", "real"],
    "properties": {"quote_means": {"type": "string"}, "reason": {"type": "string"},
                   "real": {"type": "boolean"}},
}

INTRO = ("You are proofreading a printed book before it goes on sale. Report only "
         "definite defects a buyer would complain about. Most passages are fine: "
         "then return an empty list. ")
FOREIGN = ("Old spellings, medieval or dialect forms, names, quotations in other "
           "languages, verse line breaks and editorial brackets are not defects.")
JUNK = ("junk (text that is not part of the work: footnotes or their figures, an "
        "editor's notes or variant readings, page numbers, running heads, lists of "
        "other books, web page or file text); garbled (scan damage: stray symbols, "
        "letters broken apart, words that are no word in any language).")
RULES = {
    "human": (
        "The ORIGINAL is printed beside an old published translation. Do NOT compare "
        "them and do not judge the translation at all. Read each side on its own "
        f"and report only: {JUNK} {FOREIGN}"),
    "machine": (
        "The ORIGINAL is printed beside a machine translation. Report: "
        "mistranslation (who does what to whom, a name, a number or a negation is "
        "wrong, or meaning is invented); missing (a clause of the original is not "
        "translated); untranslated (original words left as they were, or words "
        f"repeating); {JUNK} {FOREIGN} A loose but faithful rendering is not a "
        "defect."),
    "single": f"Only one language is printed here. Report only: {JUNK} {FOREIGN}",
}
OUTRO = (" For each defect give the type, a severity, a short quote copied exactly "
         "from the passage, and one sentence of explanation.")


# ------------------------------------------------------------------ the books
def catalogue() -> dict[str, str]:
    """slug -> "machine" or "human", for every book in the catalogue."""
    listed = re.findall(r"(?m)^`([a-z0-9-]+)` · \d+ pp",
                        (REPO / "KDP.md").read_text(encoding="utf-8"))
    src = (REPO / "make_catalogue.py").read_text(encoding="utf-8")
    start = src.index("DATA = {") + len("DATA = ")
    data = ast.literal_eval(src[start:src.index("\n}\n", start) + 2])
    kinds = {}
    for slug in listed:
        translator = data.get(slug, ("", "", "machine"))[2]   # Rhodoman: machine
        if slug.endswith("-en") and slug not in data:
            translator = "human"
        # Books mixing both are read as machine work: the stricter reading.
        kinds[slug] = "machine" if "machine" in translator else "human"
    return kinds


def epub_chapters(path: Path):
    """[(chapter title, [("src"|"tgt", text), ...])] in printed order."""
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if re.search(r"chap_\d+\.x?html$", n)):
            page = z.read(name).decode("utf-8")
            title = re.search(r"<title>(.*?)</title>", page, re.S)
            items = []
            for _tag, cls, body in re.findall(
                    r'<(p|h\d|div)[^>]*class="([^"]*)"[^>]*>(.*?)</\1>', page, re.S):
                side = cls.split()[0][:3]
                if side in ("src", "tgt"):
                    text = html.unescape(re.sub(r"<br\s*/?>", "\n", body))
                    text = re.sub(r"<[^>]+>", "", text).strip()
                    if text:
                        items.append((side, text))
            yield html.unescape(title[1]) if title else name, items


def units(items):
    """Group the printed runs into (original, translation) pairs."""
    original, english, out = [], [], []
    for side, text in items:
        if side == "src" and english:
            out.append((original, english))
            original, english = [], []
        (original if side == "src" else english).append(text)
    if original or english:
        out.append((original, english))
    return [("\n".join(a), "\n".join(b)) for a, b in out]


def pieces(text: str, size: int = LIMIT):
    """A long side cut at line or word breaks."""
    while len(text) > size:
        cut = max(text.rfind("\n", 0, size), text.rfind(" ", 0, size))
        cut = cut if cut > size // 2 else size
        yield text[:cut]
        text = text[cut:].strip()
    if text:
        yield text


def passages(slug: str, kind: str):
    """Every passage of one book as a dict with its mode and sides."""
    number = 0
    for title, items in epub_chapters(OUT / f"{slug}.epub"):
        windows, a, b = [], [], []
        for original, english in units(items):
            if original and english and max(len(original), len(english)) <= LIMIT:
                a.append(original)
                b.append(english)
                if sum(map(len, a)) >= WINDOW or sum(map(len, b)) >= 2 * WINDOW:
                    windows.append((kind, "\n".join(a), "\n".join(b)))
                    a, b = [], []
                continue
            if a:
                windows.append((kind, "\n".join(a), "\n".join(b)))
                a, b = [], []
            # One side only, or too long to pair: read each side by itself.
            windows += [("single", p, "") for p in pieces(original)]
            windows += [("single", "", p) for p in pieces(english)]
        if a:
            windows.append((kind, "\n".join(a), "\n".join(b)))
        for mode, original, english in windows:
            number += 1
            digest = hashlib.sha256(
                f"{VERSION}\0{mode}\0{original}\0{english}".encode()).hexdigest()[:20]
            yield dict(key=digest, book=slug, chapter=title, number=number,
                       mode=mode, original=original, english=english)


SUSPECT = re.compile(
    r"(\b\w+\b)(?:\W+\1\b){3,}|\[not translated\]|ADDENDUM|www\.|\bcp\. |"
    r"(?:[—_=~|^*•]\s?){5,}|[£¥§]", re.I)


def suspicion(p) -> float:
    """Higher is read sooner: obvious junk, or sides of very unequal length."""
    score = 1.0 if SUSPECT.search(p["original"] + " " + p["english"]) else 0.0
    if p["mode"] != "single":
        ratio = len(p["english"]) / max(1, len(p["original"]))
        if ratio > 2.5 or ratio < 0.4:
            score += 0.5
    return score


def queue():
    """All passages, books taking turns so each is sampled early.

    Within a book the suspicious ones come first and the rest in a scattered
    order, so a book that is bad throughout shows it quickly.
    """
    lanes = []
    for slug, kind in catalogue().items():
        if not (OUT / f"{slug}.epub").exists():
            continue
        try:
            found = list(passages(slug, kind))
        except (OSError, zipfile.BadZipFile, UnicodeError) as exc:
            print(f"  skipping {slug}: {exc}", flush=True)    # being rebuilt
            continue
        found.sort(key=lambda p: (-suspicion(p), p["key"]))
        lanes.append(found)
    for round_ in itertools.zip_longest(*lanes):
        yield from (p for p in round_ if p)


# ------------------------------------------------------------------ the models
def ask(host: str, model: str, prompt: str, schema: dict) -> dict:
    reply = requests.post(f"{host}/api/chat", timeout=600, json={
        "model": model, "stream": False, "think": False, "format": schema,
        "keep_alive": "10m",
        "options": {"temperature": 0, "num_ctx": 6144, "num_predict": 1200},
        "messages": [{"role": "user", "content": prompt}]})
    reply.raise_for_status()
    return json.loads(reply.json()["message"]["content"])


def someone_else(host: str, model: str) -> bool:
    """True while the server holds a model this job did not ask for."""
    try:
        loaded = requests.get(f"{host}/api/ps", timeout=10).json().get("models", [])
    except (requests.RequestException, ValueError):
        return False
    return any(m.get("name") != model for m in loaded)


def show(p) -> str:
    if p["mode"] == "single":
        return f"PASSAGE:\n{p['original'] or p['english']}"
    return f"ORIGINAL:\n{p['original']}\n\nENGLISH:\n{p['english']}"


def squash(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


def schema(mode: str) -> dict:
    finding = {
        "type": "object", "required": ["type", "severity", "quote", "explanation"],
        "properties": {
            "type": {"type": "string", "enum": ALLOWED[mode]},
            "severity": {"type": "string", "enum": SEVERITY},
            "quote": {"type": "string"},
            "explanation": {"type": "string"}}}
    return {"type": "object", "required": ["findings"], "properties": {
        "findings": {"type": "array", "maxItems": 3, "items": finding}}}


def review(host: str, model: str, p) -> list[dict]:
    prompt = (f"{INTRO}{RULES[p['mode']]}{OUTRO}\n\n"
              f"Book: {p['book']}\nSection: {p['chapter']}\n\n{show(p)}")
    whole = squash(p["original"] + p["english"])
    kept = []
    for f in ask(host, model, prompt, schema(p["mode"])).get("findings", []):
        quote = squash(f.get("quote", ""))
        # A quote that is not in the passage means the model is not reading it,
        # and "low" findings were nearly all false alarms in testing.
        if (f.get("type") in ALLOWED[p["mode"]] and f.get("severity") != "low"
                and len(quote) >= 3 and quote in whole):
            kept.append(f)
    return kept


def confirm(host: str, model: str, record) -> dict:
    f = record["finding"]
    prompt = (
        "A proofreader flagged a defect in a book passage. Many such flags are "
        "mistaken. Check it against the text. Answer real=true only if the defect "
        "is definitely there and a buyer would care; style, free translation, old "
        "spelling and defensible readings are not defects.\n"
        f"The rule for this book: {RULES[record['mode']]}\n\n"
        f"FLAG: {TYPES[f['type']]}\nQUOTE: {f['quote']}\n"
        f"CLAIM: {f['explanation']}\n\n{show(record)}")
    return ask(host, model, prompt, CONFIRM_SCHEMA)


# ------------------------------------------------------------------ the logs
def read_log(name: str) -> list[dict]:
    rows = []
    path = AUDIT / f"{name}.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass                       # a line cut off by a stop
    return rows


def append(name: str, row: dict):
    AUDIT.mkdir(parents=True, exist_ok=True)
    with (AUDIT / f"{name}.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


def flag_id(key: str, finding: dict) -> str:
    return f"{key}:{finding['type']}:{squash(finding['quote'])[:60]}"


# ------------------------------------------------------------------ the pairing
def pair_windows(items, size: int = 250):
    out, a, b = [], "", ""
    for original, english in units(items):
        a, b = f"{a} {original}".strip(), f"{b} {english}".strip()
        if len(a) >= size:
            out.append((a, b))
            a, b = "", ""
    return out + ([(a, b)] if a or b else [])


def run_pairs():
    """Flag passages whose neighbour's English fits them clearly better."""
    import numpy as np
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("sentence-transformers/LaBSE")
    results = []
    for slug in catalogue():
        if stopping() or not (OUT / f"{slug}.epub").exists():
            continue
        rows = [(title, a, b) for title, items in epub_chapters(OUT / f"{slug}.epub")
                for a, b in pair_windows(items) if len(a) > 20 and len(b) > 20]
        if len(rows) < 4:
            continue
        A, B = (model.encode([r[side][:700] for r in rows], batch_size=64,
                             normalize_embeddings=True, show_progress_bar=False)
                for side in (1, 2))
        own = (A * B).sum(1)
        found = []
        for i, (title, a, b) in enumerate(rows):
            lo, hi = max(0, i - 6), min(len(rows), i + 7)
            sims = B[lo:hi] @ A[i]
            j = lo + int(sims.argmax())
            if j != i and sims.max() - own[i] > 0.15 and sims.max() > 0.45:
                found.append(dict(at=i, chapter=title, original=a, printed=b,
                                  belongs=rows[j][2]))
        # Neighbouring flags are one fault; alone, a flag is usually noise.
        runs, run = [], []
        for f in found:
            if run and f["at"] - run[-1]["at"] > 2:
                runs.append(run)
                run = []
            run.append(f)
        runs = [r for r in runs + [run] if len(r) >= 3]
        results.append(dict(
            book=slug, passages=len(rows), flagged=len(found), runs=runs,
            mean=round(float(own.mean()), 3),
            random=round(float((A * np.roll(B, len(rows) // 2, axis=0)).sum(1).mean()), 3)))
        print(f"{slug}: {len(found)} of {len(rows)} flagged, {len(runs)} run(s)",
              flush=True)
        AUDIT.mkdir(parents=True, exist_ok=True)
        (AUDIT / "pairing.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


def pairing_report() -> list[str]:
    path = AUDIT / "pairing.json"
    head = ["## English that may sit beside the wrong original", ""]
    if not path.exists():
        return head + ["Not checked yet: `python audit_books.py pairs`."]
    results = json.loads(path.read_text(encoding="utf-8"))
    bad = sorted((r for r in results if r["runs"]),
                 key=lambda r: -sum(map(len, r["runs"])))
    weak = [r for r in results if r["mean"] - r["random"] < 0.1]
    out = head + ["From the similarity check. A run is three or more neighbouring "
                  "passages whose English fits better a little earlier or later.", ""]
    for r in bad:
        first = r["runs"][0][0]
        out.append(f"- **{r['book']}**: {len(r['runs'])} run(s), "
                   f"{sum(map(len, r['runs']))} passages. First in {first['chapter']}: "
                   f"“{first['original'][:70]}…”")
    for r in weak:
        out.append(f"- **{r['book']}**: the two sides barely correspond anywhere "
                   f"({r['mean']}, against {r['random']} for random pairs).")
    return out if bad or weak else out + ["Nothing flagged."]


# ------------------------------------------------------------------ the report
def write_report(todo: list[dict] | None = None) -> str:
    """REPORT.md and a file per book, from findings on text still in print."""
    current = {p["key"]: p for p in (todo or queue())}
    total = collections.Counter(p["book"] for p in current.values())
    audited = {r["key"]: r for r in read_log("audit") if r["key"] in current}
    verdicts = {r["id"]: r for r in read_log("confirm")}
    done = collections.Counter(current[k]["book"] for k in audited)
    flags = collections.defaultdict(list)
    for key, r in audited.items():
        for f in r["findings"]:
            v = verdicts.get(flag_id(key, f))
            state = "unchecked" if v is None else "agreed" if v["real"] else "disputed"
            flags[current[key]["book"]].append((current[key], f, state, v))
    rank = {"agreed": 0, "unchecked": 1, "disputed": 2}

    def order(x):
        return rank[x[2]], SEVERITY.index(x[1]["severity"]), x[0]["number"]

    def entry(p, f, state, v):
        lines = [f"### {p['chapter']} — passage {p['number']}",
                 f"**{TYPES[f['type']]}** · {f['severity']} · second model: {state}", "",
                 f"> {' '.join(f['quote'].split())}", "", f["explanation"]]
        if v:
            lines.append(f"\n_Second model: {v['reason']}_")
        for label, text in (("Original", p["original"]), ("English", p["english"])):
            if text:
                lines += ["", f"**{label}**", "", "> " + text.replace("\n", "  \n> ")]
        return "\n".join(lines) + "\n"

    AUDIT.mkdir(parents=True, exist_ok=True)
    table = []
    for slug in total:
        found = sorted(flags[slug], key=order)
        n = collections.Counter(x[2] for x in found)
        high = sum(x[2] == "agreed" and x[1]["severity"] == "high" for x in found)
        table.append((high, n["agreed"], slug, done[slug], total[slug],
                      n["unchecked"], n["disputed"]))
        if found:
            (AUDIT / f"{slug}.md").write_text(
                f"# {slug}: {len(found)} flag(s)\n\nAgreed by both models first. "
                "Check each against the book before changing anything.\n\n"
                + "\n".join(entry(*x) for x in found), encoding="utf-8")
        else:
            (AUDIT / f"{slug}.md").unlink(missing_ok=True)
    table.sort(reverse=True)
    read, of = sum(done.values()), sum(total.values())
    body = [
        "# Local model audit", "",
        f"Updated {dt.datetime.now():%d %B %Y, %H:%M}. "
        f"**{read:,} of {of:,} passages read** ({read / max(1, of):.1%}).", "",
        "These are leads from small local models, **not confirmed errors**. They miss "
        "things and raise false alarms. A clean row only means nothing has been "
        "flagged in what was read so far. *Agreed* means a second model also called "
        "the flag real.", "",
        *pairing_report(), "",
        "## Flags by book", "",
        "| Book | Read | Agreed (high) | Agreed | Not yet checked | Disputed |",
        "|---|---:|---:|---:|---:|---:|"]
    for high, agreed, slug, d, t, unchecked, disputed in table:
        name = f"[{slug}]({slug}.md)" if flags[slug] else slug
        body.append(f"| {name} | {d}/{t} | {high} | {agreed} | {unchecked} | {disputed} |")
    (AUDIT / "REPORT.md").write_text("\n".join(body) + "\n", encoding="utf-8")
    return f"{read}/{of} read, {sum(r[1] for r in table)} agreed flags"


# ------------------------------------------------------------------ the loops
def stopping() -> bool:
    return (AUDIT / "STOP").exists()


def wait(seconds: int):
    for _ in range(seconds // 5 or 1):
        if stopping():
            return
        time.sleep(5)


def yield_to_others(args):
    """Another job's model on this server comes first."""
    while someone_else(args.host, args.model) and not stopping():
        print("another model is loaded on this server; waiting", flush=True)
        wait(120)


def run_audit(args):
    while not stopping():
        todo = list(queue())
        seen = {r["key"] for r in read_log("audit") + read_log("unreadable")}
        left = [p for p in todo if p["key"] not in seen]
        print(f"{len(left):,} passages to read of {len(todo):,}", flush=True)
        if args.limit:
            left = left[:args.limit]
        started = time.time()
        for i, p in enumerate(left, 1):
            yield_to_others(args)
            if stopping():
                break
            try:
                findings = review(args.host, args.model, p)
            except requests.RequestException as exc:
                print(f"  {p['book']} {p['number']}: {exc}; retrying later", flush=True)
                wait(60)
                continue
            except (ValueError, KeyError):
                # At temperature 0 it would come out the same way again.
                print(f"  {p['book']} {p['number']}: unreadable reply", flush=True)
                append("unreadable", dict(key=p["key"], book=p["book"]))
                continue
            append("audit", dict(p, findings=findings, model=args.model,
                                 at=dt.datetime.now().isoformat(timespec="seconds")))
            if i % 25 == 0:
                each = (time.time() - started) / i
                print(f"{i:,}/{len(left):,} this run, {each:.1f}s a passage, about "
                      f"{each * (len(left) - i) / 3600:.0f} h left; "
                      f"{write_report(todo)}", flush=True)
            if time.time() - started > 3600:
                break                        # reread books rebuilt meanwhile
        write_report(todo)
        if args.limit:
            return
        if not left:
            wait(1800)                       # all read: watch for rebuilt books


def run_confirm(args):
    handled = 0
    while not stopping():
        judged = {r["id"] for r in read_log("confirm")}
        pending = {flag_id(r["key"], f): dict(r, finding=f)
                   for r in read_log("audit") for f in r["findings"]
                   if flag_id(r["key"], f) not in judged}
        if not pending:
            if args.limit:
                return
            wait(60)
            continue
        batch = sorted(pending.items(),
                       key=lambda x: SEVERITY.index(x[1]["finding"]["severity"]))
        for ident, record in batch[:50]:
            yield_to_others(args)
            if stopping():
                break
            try:
                v = confirm(args.host, args.model, record)
                real, reason = bool(v["real"]), str(v["reason"])
            except requests.RequestException as exc:
                print(f"  confirm: {exc}; retrying later", flush=True)
                wait(60)
                continue
            except (ValueError, KeyError):
                real, reason = False, "unreadable reply"
            append("confirm", dict(id=ident, real=real, reason=reason, model=args.model))
            handled += 1
            print(f"{record['book']} {record['number']}: "
                  f"{'agreed' if real else 'disputed'}", flush=True)
            if args.limit and handled >= args.limit:
                return


def keep_awake():
    """Hold off Windows sleep while this process runs; no setting is changed."""
    if os.name == "nt":
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job", choices=["pairs", "audit", "confirm", "report", "count"])
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="qwen3:14b")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many")
    ap.add_argument("--keep-awake", action="store_true",
                    help="stop the computer sleeping while the job runs")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if args.keep_awake:
        keep_awake()
    if args.job == "pairs":
        run_pairs()
        print(write_report())
    elif args.job == "report":
        print(write_report())
    elif args.job == "count":
        todo = list(queue())
        print(len(todo), "passages;", collections.Counter(p["mode"] for p in todo))
    elif args.job == "audit":
        run_audit(args)
    else:
        run_confirm(args)


if __name__ == "__main__":
    main()
