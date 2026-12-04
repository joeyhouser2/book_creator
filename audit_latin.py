"""Audit Latin–English pairs with a local Ollama model and save editorial leads.

Usage: python audit_latin.py config/prudentius.yaml --limit 12
Use --audit-sample PATH to review the saved bilingual sample instead of loading a book.
"""
import argparse
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

from book_creator.llm_translator import Looped, OllamaTranslator

FINDING_FIELDS = ("latin_quote", "problem", "suggested_reading")
REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "findings"],
    "properties": {
        "verdict": {"enum": ["keep", "flag", "uncertain"]},
        "findings": {"type": "array", "maxItems": 1, "items": {
            "type": "object",
            "additionalProperties": False,
            "required": list(FINDING_FIELDS),
            "properties": {key: {"type": "string"} for key in FINDING_FIELDS},
        }},
    },
}


def passages(config_path, sample_path, *, min_verse_lines=0, chapter_filter=None):
    if sample_path:
        sample = sample_path.read_text(encoding="utf-8")
        pattern = r"^#(\d+) ([^\n]+)\nLA: (.*?)\nEN: ([^\n]+)"
        for number, title, latin, english in re.findall(pattern, sample, re.M | re.S):
            if chapter_filter is not None and not chapter_filter.search(title):
                continue
            yield dict(location=f"{title} | sample {number}", latin=latin,
                       english=english, before="", after="")
        return
    from book_creator.config import load_specs
    from book_creator.pipeline import _chapters_from_pairs

    (spec,) = load_specs(config_path)
    if not spec.pairs_path:
        raise ValueError("This auditor needs a book with a pairs_path.")
    include_chapter = chapter_filter.search if chapter_filter is not None else None
    for chapter in _chapters_from_pairs(spec, print, include_chapter=include_chapter):
        for index, bead in enumerate(chapter.beads):
            if bead.heading or not (bead.src and bead.tgt):
                continue
            if min_verse_lines and (not bead.lines or len(bead.src) < min_verse_lines):
                continue
            yield dict(location=f"{chapter.title} | bead {index + 1}",
                       latin=" ".join(bead.src), english=" ".join(bead.tgt),
                       before=" ".join(chapter.beads[index - 1].src) if index else "",
                       after=" ".join(chapter.beads[index + 1].src)
                       if index + 1 < len(chapter.beads) else "")


def prompt(row):
    return (
        "Audit the English against the target Latin. Neighboring Latin is context only. "
        "Check who does what to whom, names, numbers, negation, and omitted or added meaning. "
        "A synonym, a difference in style, or a defensible interpretation is not a finding. "
        "Flag only if the English changes, drops, or adds a concrete claim. "
        "If damaged or ambiguous Latin prevents a decision, return uncertain. "
        "Return one JSON object with verdict (keep, flag, or uncertain) and findings "
        "(an array of objects with latin_quote, problem, and suggested_reading). "
        "Give at most one material finding. Explain the concrete difference in one sentence. "
        "Use verbatim spans from the target Latin for latin_quote. A keep verdict requires "
        "an empty findings array. Do not repeat the input or rewrite the passage.\n"
        f"Work: {row['location']}\nLatin: {row['latin']}\nEnglish: {row['english']}\n"
        f"Preceding Latin: {row['before']}\nFollowing Latin: {row['after']}"
    )


def parse_review(reply, latin):
    reply = reply.strip()
    reply = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", reply)
    try:
        review = json.loads(reply)
        verdict = review["verdict"]
        findings = review["findings"]
        if (verdict not in {"keep", "flag", "uncertain"} or not isinstance(findings, list)
                or (verdict == "keep" and findings) or (verdict == "flag" and not findings)):
            raise ValueError("invalid verdict or findings")
        for finding in findings:
            if not all(isinstance(finding[k], str) and finding[k].strip()
                       for k in FINDING_FIELDS):
                raise ValueError("incomplete finding")
            if " ".join(finding["latin_quote"].split()) not in " ".join(latin.split()):
                raise ValueError("quote does not match the target Latin")
        return review
    except (KeyError, TypeError, ValueError):
        return {"verdict": "uncertain", "findings": [], "unvalidated_reply": reply}


def write_report(path, reviews):
    counts = Counter((r["model"], r["verdict"]) for r in reviews)
    lines = ["# Latin translation audit", "", "Model findings require editorial review.", "",
             "| Model | Keep | Flag | Uncertain |", "| --- | ---: | ---: | ---: |"]
    for model in dict.fromkeys(r["model"] for r in reviews):
        totals = [str(counts[model, status]) for status in ("keep", "flag", "uncertain")]
        lines.append("| " + " | ".join([model, *totals]) + " |")
    for review in reviews:
        if review["verdict"] == "keep":
            continue
        lines.extend(["", f"### {review['location']}", "",
                      f"{review['model']} · {review['verdict']}", "",
                      f"- **Latin** {review['latin']}",
                      f"- **English** {review['english']}"])
        for finding in review["findings"]:
            lines.extend([f"- **Evidence** {finding['latin_quote']}",
                          f"- **Issue** {finding['problem']}",
                          f"- **Suggested reading** {finding['suggested_reading']}"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("config", nargs="?")
    source.add_argument("--audit-sample", type=Path)
    parser.add_argument("--model", action="append", help="Repeat to get independent reviews")
    parser.add_argument("--host", help="Ollama URL, such as http://127.0.0.1:11435")
    parser.add_argument("--limit", type=int, default=12, help="Random sample size, or 0 for all")
    parser.add_argument("--chapter", help="Case-insensitive regular expression for chapter titles")
    parser.add_argument("--min-verse-lines", type=int, default=0,
                        help="Restrict a book audit to verse passages of at least this many lines")
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--output", type=Path, default=Path("cache/mt_eval/latin_auditor.jsonl"))
    parser.add_argument("--report", type=Path, help="Write a Markdown list of flagged and uncertain passages")
    args = parser.parse_args()
    if args.limit < 0 or args.min_verse_lines < 0:
        parser.error("sample sizes must be nonnegative")
    if args.audit_sample and args.min_verse_lines:
        parser.error("--min-verse-lines requires a book config")
    if args.report and args.report.resolve() == args.output.resolve():
        parser.error("--report and --output must be different files")
    try:
        chapter_filter = re.compile(args.chapter or "", re.I)
    except re.error as exc:
        parser.error(f"invalid chapter filter: {exc}")
    rows = list(passages(args.config, args.audit_sample,
                         min_verse_lines=args.min_verse_lines, chapter_filter=chapter_filter))
    if not rows:
        parser.error("no bilingual passages found")
    if 0 < args.limit < len(rows):
        picks = sorted(random.Random(args.seed).sample(range(len(rows)), args.limit))
        rows = [rows[i] for i in picks]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    seen = {}
    if args.output.exists():
        for line in args.output.read_text(encoding="utf-8").splitlines():
            if line.strip():
                cached = json.loads(line)
                seen[cached["key"]] = cached
    selected_reviews = []
    with args.output.open("a", encoding="utf-8") as out:
        for model in args.model or ["gemma4:26b"]:
            reviewer = OllamaTranslator(model, host=args.host) if args.host else OllamaTranslator(model)
            for row in rows:
                request = prompt(row)
                key = hashlib.sha256(("schema-v1\n" + model + "\n" + request).encode("utf-8")).hexdigest()
                if key in seen:
                    selected_reviews.append(seen[key])
                    continue
                try:
                    reply = reviewer._chat(request, json_format=REVIEW_SCHEMA, max_tokens=320)
                    review = parse_review(reply, row["latin"])
                except Looped:
                    review = {"verdict": "uncertain", "findings": [],
                              "error": "Ollama stopped a repetitive response"}
                record = dict(key=key, model=model, **row, **review)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
                seen[key] = record
                selected_reviews.append(record)
                print(f"{model} | {row['location']} | {review['verdict']}", flush=True)
    if args.report:
        write_report(args.report, selected_reviews)


if __name__ == "__main__":
    main()
