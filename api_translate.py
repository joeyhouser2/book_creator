#!/usr/bin/env python
"""Translate a stanza-per-paragraph verse file with the Claude API, under a hard spend cap.

Opus translates, Sonnet reviews; every result is written to a JSON cache on disk
as it arrives (one entry per stanza), so a stopped or capped run loses nothing and
a re-run only pays for what is missing. The key comes from .env (ANTHROPIC_API_KEY)
and is never printed.

  python api_translate.py input/araucana_es.txt --lang Spanish --context "..." \
      --cache cache/api/araucana1.json --sample 24 --cap 2.00
  python api_translate.py ... --all --cap 12          # the whole file

Prices are estimates ($/MTok in/out) used only for the cap; the real figure is in
the usage counts the API returns, which are totalled in the cache's "usage" entry.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PRICES = {"claude-opus-5-5": (5.0, 25.0), "claude-sonnet-5-5": (3.0, 15.0)}
TRANSLATOR, REVIEWER = "claude-opus-5-5", "claude-sonnet-5-5"


def load_key() -> str:
    for ln in (ROOT / ".env").read_text(encoding="utf8").splitlines():
        if ln.startswith("ANTHROPIC_API_KEY="):
            return ln.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("no ANTHROPIC_API_KEY in .env")


def stanzas_of(path: Path) -> list[dict]:
    out, canto = [], ""
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf8")):
        block = block.strip()
        if not block:
            continue
        if "\n" not in block and re.match(r"(?i)(canto|kapitel|chapter|book|liber)\b", block):
            canto = block
            continue
        out.append({"id": len(out), "canto": canto, "text": block})
    return out


class Meter:
    def __init__(self, cache: dict, cap: float):
        self.cache, self.cap = cache, cap
        self.cache.setdefault("usage", {})

    def spent(self) -> float:
        total = 0.0
        for model, u in self.cache["usage"].items():
            pi, po = PRICES[model]
            total += (u["in"] * pi + u["out"] * po) / 1e6
        return total

    def add(self, model: str, usage) -> None:
        u = self.cache["usage"].setdefault(model, {"in": 0, "out": 0})
        u["in"] += usage.input_tokens
        u["out"] += usage.output_tokens


def call(client, meter, model, system, user, max_tokens):
    if meter.spent() >= meter.cap:
        raise SystemExit(f"spend cap ${meter.cap:.2f} reached (${meter.spent():.2f}); stopping")
    with client.messages.stream(model=model, max_tokens=max_tokens, system=system,
                                extra_body={"output_config": {"effort": "low"}},
                                messages=[{"role": "user", "content": user}]) as s:
        msg = s.get_final_message()
    meter.add(model, msg.usage)
    return "".join(b.text for b in msg.content if b.type == "text")


def split_numbered(reply: str, ids: list[int]) -> dict[int, str] | None:
    parts = re.split(r"^=== (\d+) ===\s*$", reply, flags=re.M)
    got = {int(parts[i]): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    return got if set(got) == set(ids) else None


def save(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf8")
    tmp.replace(path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--lang", required=True)
    ap.add_argument("--context", default="")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--sample", type=int, default=0, help="N stanzas spread evenly through the text")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--cap", type=float, required=True, help="hard cap in dollars for this cache")
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--no-review", action="store_true")
    a = ap.parse_args()

    import anthropic
    client = anthropic.Anthropic(api_key=load_key())
    cpath = ROOT / a.cache
    cache = json.loads(cpath.read_text(encoding="utf8")) if cpath.exists() else {}
    cache.setdefault("tr", {})
    cache.setdefault("review", {})
    meter = Meter(cache, a.cap)

    st = stanzas_of(ROOT / a.src)
    if a.all:
        pick = st
    else:
        n = max(1, a.sample)
        step = len(st) / n
        pick = [st[int(i * step + step / 2)] for i in range(n)]
    todo = [s for s in pick if str(s["id"]) not in cache["tr"]]
    print(f"{len(st)} stanzas; {len(pick)} selected; {len(todo)} to translate", file=sys.stderr)

    tsys = (f"You translate a {a.lang} verse epic into English for a facing-page parallel edition. "
            f"{a.context} Give a faithful, readable English rendering of each stanza, in the same number of "
            "lines as the original, keeping its sense, images and proper names; do not modernise away "
            "its tone, do not add or omit content, and do not rhyme at the cost of accuracy. The source "
            "is OCR text and may hold small misreadings; read through them for the sense. Output each "
            "stanza under a header line '=== <id> ===' and nothing else.")
    for i in range(0, len(todo), a.batch):
        chunk = todo[i:i + a.batch]
        ids = [s["id"] for s in chunk]
        user = "\n\n".join(f"=== {s['id']} ===\n{s['text']}" for s in chunk)
        got = split_numbered(call(client, meter, TRANSLATOR, tsys, user, 4000), ids)
        if got is None:
            print(f"  ! batch {ids} came back malformed; skipped (not billed twice)", file=sys.stderr)
            continue
        for s in chunk:
            cache["tr"][str(s["id"])] = {"canto": s["canto"], "src": s["text"], "en": got[s["id"]]}
        save(cpath, cache)
        print(f"  translated {ids[0]}..{ids[-1]}  spent ${meter.spent():.3f}", file=sys.stderr)

    if not a.no_review:
        rev = [s for s in pick if str(s["id"]) in cache["tr"] and str(s["id"]) not in cache["review"]]
        rsys = (f"You are a bilingual {a.lang}/English scholar reviewing a translation of a verse epic. "
                "For each stanza, check the English against the original for mistranslation, omission, "
                "addition, wrong names, or stiff/unidiomatic English. Reply under the same '=== <id> ===' "
                "headers with: first line 'OK' or 'FIX', then, only if FIX, a one-sentence problem and a "
                "corrected English stanza in the same number of lines.")
        for i in range(0, len(rev), a.batch):
            chunk = rev[i:i + a.batch]
            ids = [s["id"] for s in chunk]
            user = "\n\n".join(f"=== {s['id']} ===\nORIGINAL:\n{s['text']}\nENGLISH:\n"
                               f"{cache['tr'][str(s['id'])]['en']}" for s in chunk)
            got = split_numbered(call(client, meter, REVIEWER, rsys, user, 4000), ids)
            if got is None:
                print(f"  ! review {ids} malformed; skipped", file=sys.stderr)
                continue
            for s in chunk:
                cache["review"][str(s["id"])] = got[s["id"]]
            save(cpath, cache)
    save(cpath, cache)
    u = cache["usage"]
    print(f"total spent (estimated): ${meter.spent():.3f}  usage: {u}", file=sys.stderr)


if __name__ == "__main__":
    main()
