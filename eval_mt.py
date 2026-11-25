#!/usr/bin/env python
"""Score Latin->English machine translation against a published translation.

The reference set is late-antique verse with a close, literal prose
translation beside it: Ausonius and Paulinus of Pella in Evelyn-White's Loeb
(input/ausonius.json), aligned by the book's own pipeline. Passages are a
sentence group of verse (2-10 lines) whose alignment LaBSE trusts.

Systems:
  nllb               the latin repo's models/nllb-latin
  patristic          the latin repo's models/nllb-latin-patristic
  llm:<model>        a local Ollama model translating directly
  edit:<model>       a local Ollama model correcting the patristic draft

Metrics, all against the reference: chrF++ (corpus), mean LaBSE cosine of
hypothesis and reference (meaning), and the share of reference 8-grams the
hypothesis reproduces verbatim -- a check that an LLM is not reciting a Loeb
it has read rather than translating.

    python eval_mt.py --make-set
    python eval_mt.py nllb patristic llm:gemma4:26b edit:gemma4:26b
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "mt_eval"
SET = CACHE / "ausonius_set.json"
OLLAMA = "http://localhost:11434/api/chat"


# --- the reference set ---------------------------------------------------------

def make_set(n: int = 120, seed: int = 7) -> list[dict]:
    from book_creator import pipeline
    from book_creator.model import BookSpec
    from sentence_transformers import SentenceTransformer
    import ocr_ausonius

    spec = BookSpec(title="eval", author="", src_lang="la", pairs_path="input/ausonius.json",
                    aligner="embed", translation_pd_confirmed=True)
    chapters = pipeline._chapters_from_pairs(spec, lambda _m: None)
    lex = ocr_ausonius.lexicon()
    cands = []
    for ch in chapters:
        for b in ch.beads:
            if b.heading or not b.lines or not b.tgt:
                continue
            if not 2 <= len(b.src) <= 10:
                continue
            tgt = " ".join(b.tgt).strip()
            if not 60 <= len(tgt) <= 700:
                continue
            words = re.findall(r"[A-Za-z]+", " ".join(b.src))
            known = sum(lex[ocr_ausonius.norm(w)] >= 5 for w in words) / max(1, len(words))
            if known < 0.9:   # OCR damage or Greek
                continue
            cands.append({"chapter": ch.title, "src": " ".join(b.src), "lines": b.src, "ref": tgt})
    labse = SentenceTransformer("sentence-transformers/LaBSE")
    es = labse.encode([c["src"] for c in cands], normalize_embeddings=True, batch_size=64)
    et = labse.encode([c["ref"] for c in cands], normalize_embeddings=True, batch_size=64)
    for c, a, b in zip(cands, es, et):
        c["align"] = float(a @ b)
    good = [c for c in cands if c["align"] >= 0.6]
    rng = random.Random(seed)
    rng.shuffle(good)
    picked = good[:n]
    CACHE.mkdir(parents=True, exist_ok=True)
    SET.write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cands)} candidate passages, {len(good)} well aligned, {len(picked)} kept -> {SET}")
    return picked


# --- systems ---------------------------------------------------------------------

def _cache(system: str) -> tuple[Path, dict]:
    p = CACHE / ("sys_" + re.sub(r"[^\w.-]+", "_", system) + ".json")
    return p, (json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})


def _key(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def nllb(texts: list[str], model: str) -> list[str]:
    from book_creator.latin_translator import LatinRepoTranslator
    tr = LatinRepoTranslator("la", model=model)
    try:
        return tr(texts)
    finally:
        tr.close()


def ollama(model: str, prompt: str, host: str = OLLAMA) -> str:
    body = {"model": model, "stream": False, "think": False,
            "options": {"temperature": 0, "num_ctx": 4096},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(host, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    out = json.load(urllib.request.urlopen(req, timeout=900))["message"]["content"]
    out = re.sub(r"(?s)<think>.*?</think>", "", out).strip()
    return out.strip().strip('"').strip()


DIRECT = ("Translate this Latin verse{ctx} into plain, accurate English prose. Keep every "
          "clause and name; add nothing. Reply with the translation only.\n\n{src}")
EDIT = ("Here is a passage of Latin verse{ctx} and a machine translation of it that "
        "may contain errors: wrong senses of words, garbled names, missing or invented clauses. "
        "Correct the translation so that it is accurate, plain English prose. Keep every "
        "clause and name; add nothing. Reply with the corrected translation only.\n\n"
        "Latin:\n{src}\n\nMachine translation:\n{draft}")


def run(system: str, items: list[dict], ctx: str = "") -> list[str]:
    path, done = _cache(system)
    todo = [it for it in items if _key(it["src"]) not in done]
    if todo:
        if system in ("nllb", "patristic"):
            model = "models/nllb-latin" if system == "nllb" else "models/nllb-latin-patristic"
            for it, out in zip(todo, nllb([it["src"] for it in todo], model)):
                done[_key(it["src"])] = out
        else:
            kind, model = system.split(":", 1)
            drafts = run("patristic", todo) if kind == "edit" else None
            for i, it in enumerate(todo):
                c = f" ({it['ctx']})" if it.get("ctx") else ctx
                if kind == "llm":
                    p = DIRECT.format(ctx=c, src="\n".join(it.get("lines") or [it["src"]]))
                else:
                    p = EDIT.format(ctx=c, src="\n".join(it.get("lines") or [it["src"]]),
                                    draft=drafts[i])
                done[_key(it["src"])] = ollama(model, p)
                if (i + 1) % 10 == 0:
                    print(f"  {system}: {i + 1}/{len(todo)}", file=sys.stderr, flush=True)
                    path.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        path.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
    return [done[_key(it["src"])] for it in items]


# --- metrics ---------------------------------------------------------------------

def ngrams(s: str, n: int) -> set:
    w = re.findall(r"[a-z']+", s.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def score(items: list[dict], hyps: list[str], labse) -> dict:
    import sacrebleu
    refs = [it["ref"] for it in items]
    chrf = sacrebleu.corpus_chrf(hyps, [refs], word_order=2).score
    eh = labse.encode(hyps, normalize_embeddings=True, batch_size=64)
    er = labse.encode(refs, normalize_embeddings=True, batch_size=64)
    sims = [float(a @ b) for a, b in zip(eh, er)]
    ref8 = [ngrams(r, 8) for r in refs]
    hit = sum(len(ngrams(h, 8) & r) for h, r in zip(hyps, ref8))
    tot = sum(len(r) for r in ref8)
    return {"chrF++": round(chrf, 1), "LaBSE": round(sum(sims) / len(sims), 3),
            "verbatim8": round(100 * hit / max(1, tot), 1), "sims": sims}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("systems", nargs="*")
    ap.add_argument("--make-set", action="store_true")
    ap.add_argument("--show", type=int, default=0, help="print N example passages")
    a = ap.parse_args()
    if a.make_set:
        make_set()
    if not a.systems:
        return 0
    items = json.loads(SET.read_text(encoding="utf-8"))
    ctx = " (Ausonius or his grandson Paulinus of Pella, 4th-5th century)"
    outs = {s: run(s, items, ctx) for s in a.systems}
    from sentence_transformers import SentenceTransformer
    labse = SentenceTransformer("sentence-transformers/LaBSE")
    print(f"\n{len(items)} passages; reference: Evelyn-White (1919-21)\n")
    print(f"{'system':28} {'chrF++':>7} {'LaBSE':>7} {'verbatim 8-grams %':>19}")
    res = {}
    for s, h in outs.items():
        r = score(items, h, labse)
        res[s] = r
        print(f"{s:28} {r['chrF++']:7.1f} {r['LaBSE']:7.3f} {r['verbatim8']:19.1f}")
    for i in range(a.show):
        it = items[i]
        print(f"\n--- {it['chapter']}\nLA:  {it['src']}\nREF: {it['ref']}")
        for s, h in outs.items():
            print(f"{s}: {h[i]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
