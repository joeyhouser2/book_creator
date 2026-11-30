"""Orchestrate the full build: fetch -> clean -> segment -> align -> render."""

from __future__ import annotations

import os
import json
import re
from pathlib import Path

from . import (align_refine, aligners, audio, clean, corpus, cover, fetch, latin_translator,
               mt_cache, music,
               pg_catalog, render_epub, render_pdf, restylers, reviewer, segment)
from .model import Bead, BookSpec, Chapter


# Accented letters are FOLDED to their base letter, not dropped. Every title this
# tool handles is likely to carry them, and dropping them mangles the filename
# rather than simplifying it: "La Légende des siècles" became
# "la-l-gende-des-si-cles", losing the é and è outright. ß has no
# decomposition, so it is spelled out before the fold.
_SLUG_SPELLED = {"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "đ": "d", "ł": "l",
                 "þ": "th", "ð": "d"}


# KDP will not print a paperback interior longer than this, at any trim size.
# The same number is the top of facsimile.py's gutter table, which is where it
# was already encoded without being checked against.
KDP_MAX_PAGES = 828


def _slugify(text: str) -> str:
    """Filename stem for a title, in any of the scripts this tool prints.

    Folding alone is not enough for Greek: the accents come off but the letters
    themselves survive, and the [a-z0-9] filter then removes the whole title --
    every Greek book slugged to "book", so building the Iliad and then the
    Odyssey put the second one's PDF, EPUB and cover on top of the first's.
    `pg_catalog.searchable` already folds AND transliterates Greek (it is what
    lets `anabasis` find Κύρου Ἀνάβασις in catalog search); reusing it here
    keeps one transliteration table for the project and gives Greek titles
    readable names -- "kyrou-anabasis" rather than "book".
    """
    text = text.lower()
    for ch, spelled in _SLUG_SPELLED.items():
        text = text.replace(ch, spelled)
    folded = pg_catalog.searchable(text)
    s = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    return s or "book"


# Every artifact of a build is named from the slug, so two books that slug the
# same way land on top of each other: the PDF, EPUB and cover of whichever was
# built first are simply gone, with nothing in the log to say so. A claim file
# records which title owns a slug, and a mismatch stops the build before the
# first byte is written.
_SLUG_CLAIM = "{slug}.build.json"


def _claim_slug(slug: str, spec: BookSpec, out_dir: str, log) -> None:
    """Refuse to build one book over another book's output files."""
    claim = Path(out_dir) / _SLUG_CLAIM.format(slug=slug)
    owner = None
    if claim.is_file():
        try:
            owner = json.loads(claim.read_text(encoding="utf-8")).get("title")
        except (OSError, ValueError):
            owner = None  # Unreadable claim: no evidence, so don't block.
    if owner and owner != spec.title:
        raise ValueError(
            f"Output slug {slug!r} already belongs to {owner!r}. Building "
            f"{spec.title!r} under it would overwrite that book's PDF, EPUB "
            f"and cover. Give one of them its own `slug:` — or, if {owner!r} "
            f"was simply renamed, delete {claim}."
        )
    # Claimed up front, not on success: a build that dies half-way still leaves
    # partial files under this slug, and those are just as overwritable.
    claim.parent.mkdir(parents=True, exist_ok=True)
    claim.write_text(
        json.dumps({"title": spec.title, "author": spec.author},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")
    if owner is None:
        log(f"• Output files are named {slug}.*")


def _apply_range(divisions: list[tuple[str, str]],
                 rng: tuple[int, int] | None) -> list[tuple[str, str]]:
    """Keep divisions [first, last] (1-based, inclusive). None keeps everything."""
    if not rng:
        return divisions
    first, last = rng
    first = max(1, first)
    last = min(len(divisions), last)
    return divisions[first - 1:last]


def _estimate_pages(chapters: list[Chapter]) -> int:
    """Rough page estimate so we can pick the right KDP gutter margin."""
    chars = sum(len(b.src_text) + len(b.tgt_text) for ch in chapters for b in ch.beads)
    # ~1,400 rendered characters per 6x9 page is a conservative average.
    return max(24, round(chars / 1400))


def _fuzzy_match_divisions(
    src_chaps: list[tuple[str, str]], tgt_chaps: list[tuple[str, str]], log,
) -> list[tuple[tuple[str, str], tuple[str, str]]]:
    """Match divisions by meaning when the two editions have different division
    counts — e.g. a *selection* translation that only covers some of the
    original's poems/chapters, in the original order. Concatenating everything
    into one giant block (the old fallback) works but risks drift; this instead
    reuses the embedding aligner's DP at DIVISION granularity (each division's
    full text stands in for one "sentence"), so unmatched divisions on the
    larger side become clean insertions — printed with only the side that has
    them — instead of dragging on the alignment of everything downstream.
    Requires sentence-transformers; caller should catch ImportError and fall
    back to single-block concatenation when it's not installed.
    """
    from .align_embed import embed_align

    src_texts = [body for _, body in src_chaps]
    tgt_texts = [body for _, body in tgt_chaps]
    # Unlike sentence-level alignment, divisions (chapters/poems) are whole
    # self-contained units — a translator splitting one sentence into two is
    # normal, but two DIFFERENT poems being spliced together is not. Restrict
    # to real 1-1 matches or clean insertions; no (2,1)/(1,2) merge steps, or
    # the DP will "explain away" a division with no counterpart by fusing it
    # onto its neighbor instead of honestly leaving it unmatched.
    div_beads = embed_align(src_texts, tgt_texts, steps=[(1, 1), (1, 0), (0, 1)])

    paired = []
    si = ti = 0
    matched = 0
    for bead in div_beads:
        ns, nt = len(bead.src), len(bead.tgt)
        s_slice = src_chaps[si:si + ns]
        t_slice = tgt_chaps[ti:ti + nt]
        si += ns
        ti += nt
        if ns and nt:
            matched += 1
        s_title = s_slice[0][0] if s_slice else ""
        t_title = t_slice[0][0] if t_slice else ""
        s_body = "\n\n".join(b for _, b in s_slice)
        t_body = "\n\n".join(b for _, b in t_slice)
        paired.append(((s_title, s_body), (t_title, t_body)))

    unmatched = len(paired) - matched
    log(f"• Division counts differ (source: {len(src_chaps)}, translation: "
        f"{len(tgt_chaps)}) — matched {matched} division(s) by meaning" +
        (f"; {unmatched} have no counterpart and print with only the "
         "available side." if unmatched else "."))
    return paired


def apply_tgt_replace(chapters: list[Chapter], mapping: dict[str, str], log) -> int:
    """Whole-word, case-sensitive replacements on the translation side only.

    Longest key first so "Medicis" cannot be half-eaten by a shorter one, and a
    word boundary on both ends so "Henri" does not touch "Henrietta". Returns
    the number of replacements, which is logged: a rule that matches nothing is
    usually a typo, and silence would hide it.
    """
    if not mapping:
        return 0
    rules = [(k, re.compile(r"(?<!\w)" + re.escape(k) + r"(?!\w)"), v)
             for k, v in sorted(mapping.items(), key=lambda kv: -len(kv[0]))]
    counts = {k: 0 for k in mapping}

    def fix(text: str) -> str:
        for k, rx, v in rules:
            text, n = rx.subn(v, text)
            counts[k] += n
        return text

    for ch in chapters:
        for b in ch.beads:
            b.tgt = [fix(t) for t in b.tgt]
    total = sum(counts.values())
    log("• Name fixes in the translation: "
        + ", ".join(f"{k}→{mapping[k]} ×{n}" for k, n in counts.items()))
    return total


def apply_sides(chapters: list[Chapter], sides: str, log) -> list[Chapter]:
    """Drop one side of every bead for a monolingual edition.

    Runs *after* alignment rather than instead of it: on the Gutenberg path the
    bead structure is what carries chapter anchoring and sentence order, so the
    cheapest correct way to print one language is to align as usual and then
    stop printing the other side. Both renderers already skip an empty side
    (an unmatched division produces exactly this shape), so nothing downstream
    needs to know.

    Beads left with nothing at all are dropped, which is the case that matters
    for `sides="tgt"`: a source sentence the translator omitted has no English
    to show, and printing a blank for it would be worse than leaving it out.
    """
    if sides not in ("src", "tgt"):
        return chapters

    keep_src = sides == "src"
    dropped = 0
    emptied = 0
    for ch in chapters:
        beads = []
        for bead in ch.beads:
            if keep_src:
                bead.tgt = []
            else:
                bead.src = []
            if bead.src or bead.tgt:
                beads.append(bead)
            else:
                emptied += 1
        dropped += len(ch.beads) - len(beads)
        ch.beads = beads
        if keep_src:
            ch.tgt_segments = []
        else:
            ch.src_segments = []

    chapters = [ch for ch in chapters if ch.beads]
    side_name = "original" if keep_src else "translation"
    log(f"• Monolingual edition: printing the {side_name} only"
        + (f"; {emptied} bead(s) had nothing on that side and were dropped"
           if emptied else "") + ".")
    return chapters


def _chapters_from_corpus(spec: BookSpec, log) -> list[Chapter]:
    """Load a pre-aligned work from the latin repo's corpus.

    Nothing here fetches, segments, cleans, or aligns: that corpus already
    stores one source sentence per row with its English beside it, so each row
    becomes a Bead directly and there is no alignment drift to proofread for.
    Missing metadata (title, author, source language) is filled in from the
    document record, so a config entry can be as short as `corpus: 376`.
    """
    c = spec.corpus
    log(f"• Loading corpus document #{c.doc_id}…")
    # An original-only edition has no use for the English, so segments that
    # were never translated are perfectly printable — which is what makes the
    # corpus's ~13k untranslated works reachable at all.
    skip_untranslated = c.skip_untranslated and spec.sides != "src"
    load = corpus.load_chapters(
        c.doc_id, section_range=c.section_range, prefer_styled=c.prefer_styled,
        skip_untranslated=skip_untranslated, strip_markup=c.strip_markup,
        db_path=c.db_path)
    doc = load.doc

    if not spec.title:
        spec.title = doc.title
    if spec.author in ("", "Unknown"):
        spec.author = doc.author
    if not spec.src_lang:
        spec.src_lang = doc.language
    if not spec.translation_source_note:
        # An original-only edition prints no English, so the machine-translation
        # disclosure would be describing something that isn't in the book.
        spec.translation_source_note = corpus.source_note(
            doc, translated=spec.sides != "src")

    log(f"• {doc.title} — {doc.author} ({doc.language}, {doc.language_stage})")
    log(f"• {load.beads} bead(s) across {len(load.chapters)} section(s)"
        + (f"; {load.styled_used} used the stylized English" if load.styled_used else "")
        + (f"; {load.demarked} had editorial sigla stripped" if load.demarked else "")
        + (f"; {load.untranslated} untranslated segment(s) "
           f"{'dropped' if skip_untranslated else 'kept source-only'}"
           if load.untranslated else "") + ".")

    # The English side is this project's own machine translation, so no third
    # party holds copyright on it — but the *source* text's licence still
    # governs, and the corpus records plenty of non-free ones.
    risk = corpus.licence_risk(doc.license)
    if risk == "check":
        log(f"  ⚠  Source licence needs checking before you publish: {doc.license}")
    elif risk == "unknown":
        log(f"  ⚠  Source licence not classified: {doc.license or '(none recorded)'}")
    return load.chapters


def _chapters_from_perseus(spec: BookSpec, log) -> list[Chapter]:
    """Build from a Perseus work: both editions, anchored on their citation refs.

    The structural pairing is exact -- "Book 3" is "Book 3" by the work's own
    canonical numbering -- so alignment only ever runs *inside* a division,
    where sentence-level matching is what it is good at. That is a materially
    better starting point than the Gutenberg path, where the division match is
    itself a guess.
    """
    from . import perseus

    p = spec.perseus
    src_divs, tgt_divs, meta = perseus.fetch_pair(p.work_id, log=log)
    pairs = perseus.pair_divisions(src_divs, tgt_divs, log=log)

    if p.division_range:
        # The range is over the OUTERMOST references (books), which is what a
        # reader means by "Book 1". Pairs are sections, so slicing them
        # directly would silently keep one section instead of one book.
        first, last = p.division_range
        tops = list(dict.fromkeys(s.top for s, _ in pairs))
        keep = set(tops[max(1, first) - 1:min(len(tops), last)])
        pairs = [(s, t) for s, t in pairs if s.top in keep]
        log(f"• Scoped to division(s) {first}–{last} "
            f"({', '.join(sorted(keep)) or 'none'}): {len(pairs)} section(s).")

    if not spec.title:
        spec.title = meta["title"]
    if spec.author in ("", "Unknown"):
        spec.author = meta["author"]
    if not spec.src_lang:
        spec.src_lang = meta["language"]
    if not spec.translation_source_note:
        spec.translation_source_note = meta["translation_edition"]

    log(f"• {meta['title']} — {meta['author']} ({meta['language']})")
    log(f"• Translation: {meta['translation_edition'][:110]}")

    # Perseus translations are mostly Loeb-era and usually public domain, but
    # "usually" is not a licence: report the year and let the user affirm it.
    if meta["pd_status"] == "ok":
        log(f"• Translation published {meta['translation_year']} — before 1929, "
            "so public domain in the US.")
    elif meta["pd_status"] == "check":
        log(f"  ⚠  Translation published {meta['translation_year']}, which is "
            "1929 or later — verify its copyright status before publishing.")
    else:
        log("  ⚠  No publication year recorded for this translation — check its "
            "copyright status before publishing.")

    # Sections are the alignment unit but not the printing unit: group them
    # back under their outermost reference so the book still has chapters.
    grouped: dict[str, list] = {}
    for s, t in pairs:
        grouped.setdefault(s.top, []).append((s, t))

    aligners.reset_announcement()
    chapters: list[Chapter] = []
    for top, members in grouped.items():
        beads: list[Bead] = []
        src_segments: list[str] = []
        tgt_segments: list[str] = []
        for s, t in members:
            s_segs = segment.segment(s.text, spec.mode, spec.src_lang)
            t_segs = segment.segment(t.text, spec.mode, spec.tgt_lang)
            if spec.clean:
                s_segs = clean.clean_segments(s_segs)
                t_segs = clean.clean_segments(t_segs)
            if not s_segs and not t_segs:
                continue
            src_segments.extend(s_segs)
            tgt_segments.extend(t_segs)
            # One sentence each side is the common case at this granularity,
            # and needs no alignment at all.
            if len(s_segs) == 1 and len(t_segs) == 1:
                beads.append(Bead(src=s_segs, tgt=t_segs))
            else:
                beads.extend(aligners.align(
                    s_segs, t_segs, method=spec.aligner,
                    src_lang=spec.src_lang, log=lambda _m: None))
        if beads:
            title = members[0][0].title or members[0][1].title or f"Book {top}"
            chapters.append(Chapter(title=title, src_segments=src_segments,
                                    tgt_segments=tgt_segments, beads=beads))

    total = sum(len(c.beads) for c in chapters)
    log(f"• Aligned into {total} bead(s) across {len(chapters)} chapter(s).")
    return chapters


def mt_fixes_path(pairs_path: str | Path) -> Path:
    """input/<book>.json -> input/<book>-mt-fixes.yaml"""
    p = Path(pairs_path)
    return p.with_name(f"{p.stem}-mt-fixes.yaml")


def _apply_mt_fixes(pairs_path: str | Path, beads: list[Bead], log) -> None:
    """Hand corrections to machine translation, kept beside the pairs file.

    Each entry names a passage by a piece of its Latin (`latin`) that occurs in
    exactly one machine-translated passage, and gives the English to print
    (`english`). They live in the repository, not in the translation cache, so
    clearing the cache or changing the model never brings a known error back.
    """
    path = mt_fixes_path(pairs_path)
    if not path.exists():
        return
    import yaml
    fixes = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    applied = 0
    for fx in fixes:
        hits = [b for b in beads if fx["latin"] in " ".join(b.src)]
        if len(hits) != 1:
            log(f"  ⚠  {path.name}: {fx['latin']!r} matches {len(hits)} "
                "machine-translated passages, not one; not applied.")
            continue
        hits[0].tgt = [fx["english"].strip()]
        applied += 1
    log(f"• Applied {applied} of {len(fixes)} hand correction(s) from {path.name}.")


def _chapters_from_pairs(spec: BookSpec, log, *, include_chapter=None) -> list[Chapter]:
    """Build from a JSON file of sections a fetch script has already paired.

    Like the Perseus path, the structural pairing is exact and supplied from
    outside; alignment only runs inside one section. See BookSpec.pairs_path.
    """
    data = json.loads(Path(spec.pairs_path).read_text(encoding="utf-8"))
    if not spec.translation_pd_confirmed:
        log("  ⚠  translation_pd_confirmed is False. Verify the translation is "
            "public domain (US: published before 1929) before publishing.")
    aligners.reset_announcement()
    chapters: list[Chapter] = []
    # Beads whose English is still to be made: a chapter marked "translate"
    # has no published translation, so its sections carry only the original.
    # They are translated in one batch at the end (one model load).
    pending: list[Bead] = []
    for ch in data["chapters"]:
        if include_chapter is not None and not include_chapter(ch.get("title", "")):
            continue
        beads: list[Bead] = []
        src_all: list[str] = []
        tgt_all: list[str] = []
        for sec in ch["sections"]:
            if sec.get("heading"):
                beads.append(Bead(src=[sec.get("src", "")] if sec.get("src") else [],
                                  tgt=[sec.get("tgt", "")] if sec.get("tgt") else [],
                                  heading=True))
                continue
            if ch.get("translate") and not sec.get("tgt"):
                # Verse goes to the model a sentence at a time (a single line
                # is half a clause); prose a sentence at a time as well.
                if sec.get("verse"):
                    lines = [ln for ln in sec["src"].split("\n") if ln.strip()]
                    units = segment.sentence_groups(lines)
                else:
                    units = [[s] for s in segment.segment(sec["src"], "prose",
                                                          spec.src_lang)]
                for u in units:
                    bead = Bead(src=u, lines=bool(sec.get("verse")))
                    beads.append(bead)
                    pending.append((bead, ch.get("title", "")))
                    src_all.extend(u)
                continue
            if sec.get("paired"):
                # The editor has established the full verse span on each side.
                src = sec["src"].splitlines()
                tgt = sec["tgt"].splitlines()
                beads.append(Bead(src=src, tgt=tgt, lines=True))
                src_all.extend(src)
                tgt_all.extend(tgt)
                continue
            tgt_lines_of: dict[str, list[list[str]]] = {}
            if sec.get("tgt_verse"):
                # A verse translation: its lines kept too, grouped the same way.
                tgroups = segment.sentence_groups(
                    [ln.strip() for ln in sec.get("tgt", "").split("\n") if ln.strip()])
                t_segs = [" ".join(g) for g in tgroups]
                for joined, g in zip(t_segs, tgroups):
                    tgt_lines_of.setdefault(joined, []).append(g)
            else:
                t_segs = segment.segment(sec.get("tgt", ""), spec.mode, spec.tgt_lang)
            if sec.get("verse"):
                # Verse facing a prose translation (a Loeb): the original's
                # lines are kept, grouped into sentences for the aligner, and
                # the English that matches a group prints as one paragraph.
                groups = segment.sentence_groups(
                    [ln.strip() for ln in sec.get("src", "").split("\n") if ln.strip()])
                s_segs = [" ".join(g) for g in groups]
                lines_of: dict[str, list[list[str]]] = {}
                for joined, g in zip(s_segs, groups):
                    lines_of.setdefault(joined, []).append(g)
            else:
                s_segs = segment.segment(sec.get("src", ""), spec.mode, spec.src_lang)
                lines_of = {}
            if spec.clean:
                if not tgt_lines_of:
                    t_segs = clean.clean_segments(t_segs)
                if not lines_of:
                    s_segs = clean.clean_segments(s_segs)
            if not s_segs and not t_segs:
                continue
            src_all.extend(s_segs)
            tgt_all.extend(t_segs)
            if len(s_segs) <= 1 or len(t_segs) <= 1:
                # Nothing to choose between: the section is one bead.
                got = [Bead(src=s_segs, tgt=t_segs, note=bool(sec.get("note")))]
            else:
                got = aligners.align(s_segs, t_segs, method=spec.aligner,
                                     src_lang=spec.src_lang, log=lambda _m: None)
            if lines_of:
                for b in got:
                    b.src = [ln for seg in b.src
                             for ln in (lines_of[seg].pop(0) if lines_of.get(seg) else [seg])]
                    if tgt_lines_of:
                        b.tgt = [ln for seg in b.tgt
                                 for ln in (tgt_lines_of[seg].pop(0)
                                            if tgt_lines_of.get(seg) else [seg])]
                    else:
                        b.tgt = [" ".join(b.tgt)] if b.tgt else []
                    b.lines = True
            beads.extend(got)
        if beads:
            chapters.append(Chapter(title=ch.get("title", ""), src_segments=src_all,
                                    tgt_segments=tgt_all, beads=beads))
    if pending:
        from . import mt_cache
        translator = _machine_translator(spec, log)
        log(f"• Machine-translating {len(pending)} passage(s) with no published "
            "translation — this is the slow step.")
        # A translator that can be told which work it is reading (an LLM) is
        # given the chapter title; one that cannot gets everything in one batch.
        groups: dict[str, list[Bead]] = {}
        for bead, title in pending:
            key = title if hasattr(translator, "for_context") else ""
            groups.setdefault(key, []).append(bead)
        for title, beads_ in groups.items():
            tr = translator
            if title:
                from . import llm_translator
                tr = translator.for_context(llm_translator.context_for(title, spec.author))
            # An LLM takes seconds a passage: commit every few dozen, so a
            # failure late in a long chapter loses minutes, not the chapter.
            english = mt_cache.translate(tr, [" ".join(b.src) for b in beads_], log=log,
                                         chunk=24 if title else 250)
            if len(english) != len(beads_):
                raise ValueError(f"translator returned {len(english)} items for "
                                 f"{len(beads_)} inputs")
            for bead, text in zip(beads_, english):
                bead.tgt = [text]
        _apply_mt_fixes(spec.pairs_path, [b for b, _t in pending], log)
    total = sum(len(c.beads) for c in chapters)
    log(f"• {len(chapters)} chapter(s), {total} bead(s) from {spec.pairs_path}.")
    return chapters


def _chapters_from_editions(spec: BookSpec, log) -> list[Chapter]:
    """Fetch, segment, and align two separate editions (the Gutenberg path)."""
    log(f"• Fetching source ({spec.src_lang})…")
    src_div = fetch.load_divisions(path=spec.src_path, gid=spec.src_gutenberg_id,
                                   mode=spec.mode,
                                   poem_titles=spec.poem_titles, log=log)
    log(f"• Fetching translation ({spec.tgt_lang})…")
    tgt_div = fetch.load_divisions(path=spec.tgt_path, gid=spec.tgt_gutenberg_id,
                                   mode=spec.mode,
                                   poem_titles=spec.poem_titles, log=log)

    # Structural anchoring: both sides as divisions, optionally scoped to a
    # selected range so the two editions cover the same content. Deliberately
    # not subdivided by length here — see _chapters_from_single_edition.
    src_chaps = _apply_range(src_div, spec.src_range)
    tgt_chaps = _apply_range(tgt_div, spec.tgt_range)
    rng = ""
    if spec.src_range or spec.tgt_range:
        rng = f" (range src={spec.src_range or 'all'}, tgt={spec.tgt_range or 'all'})"
    log(f"• Divisions used — source: {len(src_chaps)}, translation: {len(tgt_chaps)}{rng}")

    if len(src_chaps) == len(tgt_chaps) and len(src_chaps) > 1:
        paired = list(zip(src_chaps, tgt_chaps))
        log("• Anchoring on matched division boundaries.")
    elif len(src_chaps) > 1 and len(tgt_chaps) > 1:
        # Division counts differ (e.g. a partial "selected poems" translation)
        # but both sides still have real structure to match against — prefer
        # meaning-based division matching over dumping everything into one
        # block, when the embedding aligner is available.
        try:
            from .align_embed import ensure_available
            ensure_available()
            paired = _fuzzy_match_divisions(src_chaps, tgt_chaps, log)
        except ImportError:
            src_body = "\n\n".join(b for _, b in src_chaps)
            tgt_body = "\n\n".join(b for _, b in tgt_chaps)
            paired = [(("", src_body), ("", tgt_body))]
            log("• Division counts differ; embedding aligner unavailable, "
                "aligning selected text as a single block.")
    else:
        # Concatenate each side and align as one block.
        src_body = "\n\n".join(b for _, b in src_chaps)
        tgt_body = "\n\n".join(b for _, b in tgt_chaps)
        paired = [(("", src_body), ("", tgt_body))]
        if len(src_chaps) != len(tgt_chaps):
            log("• Division counts differ; aligning selected text as a single block.")

    return _align_paired(paired, spec, log)


def _chapters_from_single_edition(spec: BookSpec, log) -> list[Chapter]:
    """Segment one edition into beads, with nothing on the other side.

    A monolingual edition of a text you already have in one language has no
    second edition to align against — asking for one would be asking for a
    translation nobody intends to print. This is the path for an English EPUB
    narrated as an audiobook, or an original-language text printed on its own.

    The beads are one segment each, with the other side empty. That is exactly
    the shape `apply_sides` produces for a dual-language build, and the shape
    an unmatched division already produces, so the renderers and the narrator
    need no special case.
    """
    # Which side to keep is decided by which edition was actually given, not by
    # `sides`: a user who drops one file in the Translation slot and one who
    # drops it in the Original slot both mean "print this". `sides` only has to
    # agree that the edition present is the one wanted.
    keep = "tgt" if (spec.tgt_path or spec.tgt_gutenberg_id) else "src"
    if spec.sides in ("src", "tgt") and spec.sides != keep:
        other = "Translation" if keep == "tgt" else "Original"
        raise ValueError(
            f"Only one edition was given, in the {other} slot, but the edition "
            f"is set to '{spec.sides}' — which asks to print the side that is "
            f"missing. Either add the other edition or set the edition to "
            f"'{keep}'.")
    lang = spec.tgt_lang if keep == "tgt" else spec.src_lang
    path = spec.tgt_path if keep == "tgt" else spec.src_path
    gid = spec.tgt_gutenberg_id if keep == "tgt" else spec.src_gutenberg_id
    rng = spec.tgt_range if keep == "tgt" else spec.src_range

    log(f"• Single edition ({lang}) — no alignment needed.")
    divisions = fetch.load_divisions(path=path, gid=gid, mode=spec.mode,
                                     poem_titles=spec.poem_titles, log=log)
    # Only here, not on the dual-language path: parts are cut by length, and
    # two editions of different lengths would be cut in different places, so
    # the sides would stop lining up.
    divisions = segment.subdivide(divisions, spec.split_long_divisions, log=log)
    divisions = _apply_range(divisions, rng)
    log(f"• Divisions used: {len(divisions)}")

    chapters: list[Chapter] = []
    for title, body in divisions:
        segs = segment.segment(body, spec.mode, lang)
        if spec.clean:
            segs = clean.clean_segments(segs)
        if not segs:
            continue
        beads = [Bead(src=[], tgt=[s]) if keep == "tgt" else Bead(src=[s], tgt=[])
                 for s in segs]
        chapters.append(Chapter(
            title=title,
            src_segments=[] if keep == "tgt" else segs,
            tgt_segments=segs if keep == "tgt" else [],
            beads=beads))

    total = sum(len(c.beads) for c in chapters)
    log(f"• Segmented into {total} bead(s) across {len(chapters)} chapter(s).")
    return chapters


def _verse_blocks(src_segs: list[str], tgt_segs: list[str],
                  spec: BookSpec) -> list[Bead]:
    """The whole original poem as one run of beads, then the whole translation."""
    src_block = [Bead(src=[s], tgt=[]) for s in src_segs]
    tgt_block = [Bead(src=[], tgt=[t]) for t in tgt_segs]
    return (tgt_block + src_block) if spec.first == "tgt" else (src_block + tgt_block)


def _stanza_range(item, n: int, what: str) -> list[int]:
    """0-based stanza indices named by one side of a `stanza_pairs` entry."""
    if item is None or item == "" or item == []:
        return []
    text = str(item).strip()
    if "-" in text:
        a, b = (int(x) for x in text.split("-", 1))
    else:
        a = b = int(text)
    if not (1 <= a <= b <= n):
        raise ValueError(f"stanza_pairs: {what} stanzas {text!r} are outside 1-{n}")
    return list(range(a - 1, b))


def _explicit_stanza_pairs(src_st: list[list[str]], tgt_st: list[list[str]],
                           pairs: list) -> list[Bead]:
    """Beads from an explicit pairing. Refuses a pairing that drops, repeats or
    reorders a stanza on either side, because a quietly wrong pairing is the
    thing this exists to prevent."""
    beads: list[Bead] = []
    next_s = next_t = 0
    for k, entry in enumerate(pairs, 1):
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError(f"stanza_pairs entry {k} must be [original, translation]")
        s = _stanza_range(entry[0], len(src_st), "original")
        t = _stanza_range(entry[1], len(tgt_st), "translation")
        if s and s[0] != next_s:
            raise ValueError(f"stanza_pairs entry {k}: original stanza {s[0] + 1} where "
                             f"{next_s + 1} was expected (every stanza once, in order)")
        if t and t[0] != next_t:
            raise ValueError(f"stanza_pairs entry {k}: translation stanza {t[0] + 1} where "
                             f"{next_t + 1} was expected (every stanza once, in order)")
        next_s += len(s)
        next_t += len(t)
        beads.append(Bead(src=[ln for i in s for ln in src_st[i]],
                          tgt=[ln for i in t for ln in tgt_st[i]], lines=True))
    if next_s != len(src_st) or next_t != len(tgt_st):
        raise ValueError(f"stanza_pairs covers {next_s} of {len(src_st)} original and "
                         f"{next_t} of {len(tgt_st)} translation stanzas")
    return beads


def _align_stanzas(src_body: str, tgt_body: str, spec: BookSpec,
                   log, division: int | None = None) -> list[Bead] | None:
    """Pair a stanzaic poem stanza-by-stanza. None when there are no stanzas.

    The whole-block pairing above is the right call for a short lyric, and the
    wrong one for a long stanzaic narrative: 2,500 strophes of the
    Nibelungenlied followed by 2,300 strophes of its English is two monolingual
    books bound together, not a parallel text.

    The stanza is the unit to align on. A verse translator reorders clauses
    within a stanza freely — which is exactly why line-by-line pairing fails —
    but very rarely moves material across a stanza boundary, so stanza *n* of
    the original really does correspond to stanza *n* of the translation, give
    or take the occasional split or merge. And editions disagree on stanza
    count (Simrock's Nibelungenlied has 2,495 to Needler's 2,379), so the
    correspondence is found rather than assumed.

    Each stanza is handed to the ordinary aligner as a single segment, so this
    inherits whichever backend is configured, and the 1-2/2-1 moves absorb a
    stanza the translator split or ran together. The joined stanza is then
    exploded back into its own lines, with `lines=True` so the renderer keeps
    the verse breaks.
    """
    src_st = segment.stanzas(src_body)
    tgt_st = segment.stanzas(tgt_body)
    if len(src_st) < 2 or len(tgt_st) < 2:
        return None
    if spec.clean:
        src_st = [clean.clean_segments(st) for st in src_st]
        tgt_st = [clean.clean_segments(st) for st in tgt_st]
        src_st = [st for st in src_st if st]
        tgt_st = [st for st in tgt_st if st]
        if len(src_st) < 2 or len(tgt_st) < 2:
            return None

    pairs = spec.stanza_pairs
    if isinstance(pairs, dict):
        # One pairing per division, keyed by its 1-based number.
        pairs = pairs.get(str(division)) or []
    if pairs:
        log(f"• Stanzas — source: {len(src_st)}, translation: {len(tgt_st)}; "
            f"paired explicitly ({len(pairs)} groups).")
        return _explicit_stanza_pairs(src_st, tgt_st, pairs)

    # An epic's worth of stanzas is far too many for an O(n·m) DP (the
    # Nibelungenlied measures at ~14 minutes unbanded), and the two sides are
    # the same narrative in the same order, so the path stays near the diagonal.
    # The band scales with the longer side, with a floor for short poems, and
    # has to clear the two sides' length difference for a path to exist at all.
    log(f"• Stanzas — source: {len(src_st)}, translation: {len(tgt_st)}.")
    band = max(64, abs(len(src_st) - len(tgt_st)) + 32,
               max(len(src_st), len(tgt_st)) // 10)
    joined = aligners.align(["\n".join(st) for st in src_st],
                            ["\n".join(st) for st in tgt_st],
                            method=spec.aligner, src_lang=spec.src_lang, log=log,
                            band=band)
    beads: list[Bead] = []
    for bead in joined:
        # A bead may hold several stanzas (a 2-1 move); their lines run together
        # into one printed unit, which is what a merged stanza pair means.
        beads.append(Bead(
            src=[l for stanza in bead.src for l in stanza.split("\n")],
            tgt=[l for stanza in bead.tgt for l in stanza.split("\n")],
            lines=True))
    return beads


def _machine_translator(spec: BookSpec, log):
    """The translator for `spec.src_lang`: the one registered, else a built-in.

    Shared by the translate-everything path and by `fill_missing`, which only
    translates what the human translation does not cover."""
    from . import translators

    if spec.mt_model and spec.mt_model.startswith("ollama:"):
        from . import llm_translator
        model = spec.mt_model.split(":", 1)[1]
        log(f"• Machine translation with {model} through Ollama.")
        return llm_translator.OllamaTranslator(
            model, workers=int(os.environ.get("OLLAMA_WORKERS", "1")))
    translator = translators.get(spec.src_lang)
    if spec.mt_model and spec.src_lang in latin_translator.MODELS \
            and getattr(translator, "model", None) != spec.mt_model:
        # The book names its model: that one, whatever is registered.
        translator = latin_translator.register(spec.src_lang, model=spec.mt_model)
        log(f"• Machine translation with the latin repo's {spec.mt_model}.")
    if translator is None:
        # Fall back to the built-in model for this language, so asking for a
        # translation is one decision rather than two. The web UI has no way to
        # register one, and on the command line --translate alone should work.
        # Latin and Greek have no Opus-MT model worth the name, but the sibling
        # latin repo has fine-tunes for exactly them -- see latin_translator.
        if spec.src_lang in latin_translator.MODELS:
            ok, why = latin_translator.available()
            if ok:
                translator = latin_translator.register(spec.src_lang)
                log(f"• No translator registered for {spec.src_lang}; using the "
                    f"latin repo's {translator.model} at {why}.")
            else:
                raise ValueError(
                    f"translate is on for {spec.src_lang!r}, which needs the "
                    f"latin repo's fine-tuned model, but: {why}")
        elif not translators.has_local(spec.src_lang):
            raise ValueError(
                f"translate is on, but there is no translator for "
                f"{spec.src_lang!r} and no built-in model for it either. Known: "
                f"{', '.join(sorted(translators.LOCAL_MODELS))}. Register your "
                "own — see book_creator/translators.py.")
        elif translator is None:
            translator = translators.use_local(spec.src_lang)
            log(f"• No translator registered for {spec.src_lang}; using the "
                f"built-in {translator.model_name} (downloaded once, ~300 MB). "
                "It reads the modern language only.")
    return translator


def _chapters_from_machine_translation(spec: BookSpec, log) -> list[Chapter]:
    """Generate the missing English side with a registered translator.

    Most of what is worth printing as a parallel text has no published English
    translation at all — not a copyrighted one, none. Of the Franco-Germanic
    epics, Gutenberg has the Nibelungenlied's German beside three English
    translations and then essentially stops: Chastellain, Hugo's
    *Légende des siècles* and Klopstock have originals with no English, and
    Theuerdank and Girart de Roussillon have neither.

    So the English is made here instead. This is a different job from the
    MT-pivot aligner, which translates only to *score* a match and throws the
    translation away (see align_mt): the text produced here is the text that
    gets printed. Two consequences follow.

    Alignment does not run at all. A translator returns one English rendering
    per source segment, in order, so segment *i* corresponds to segment *i* by
    construction — the same reason the corpus path skips alignment. Guessing at
    a correspondence that is already exact could only make it worse.

    And it is disclosed. `translation_pd_confirmed` stops mattering, because no
    third-party translator holds copyright on this English; what replaces that
    caveat is saying on the copyright page that a machine wrote it.
    """
    from . import translators

    if not (spec.src_path or spec.src_gutenberg_id):
        raise ValueError(
            "translate is on, but no original was given — only a translation. "
            "The machine-translation path renders the ORIGINAL into English; "
            "it will not reconstruct a lost original from its translation.")
    translator = _machine_translator(spec, log)

    log(f"• Fetching source ({spec.src_lang})…")
    divisions = fetch.load_divisions(path=spec.src_path, gid=spec.src_gutenberg_id,
                                     mode=spec.mode,
                                     poem_titles=spec.poem_titles, log=log)
    divisions = segment.subdivide(divisions, spec.split_long_divisions, log=log)
    divisions = _apply_range(divisions, spec.src_range)
    log(f"• Divisions used: {len(divisions)}")

    chapters: list[Chapter] = []
    bodies: list[str] = []
    for title, body in divisions:
        segs = segment.segment(body, spec.mode, spec.src_lang)
        if spec.clean:
            segs = clean.clean_segments(segs)
        if segs:
            chapters.append(Chapter(title=title, src_segments=segs))
            bodies.append(body)

    # Per chapter, the runs of source lines that are translated as one unit.
    # A unit is a single line unless the book translates by sentence (the lines
    # between full stops) or by stanza (the blocks the source itself sets off).
    verse = spec.mode == "verse"
    if verse and spec.translate_by == "stanza":
        units = [[list(st) for st in segment.stanzas(b)] for b in bodies]
        for ch, ch_units in zip(chapters, units):
            ch.src_segments = [ln for u in ch_units for ln in u]
    elif verse and spec.translate_by == "sentence":
        units = [segment.sentence_groups(ch.src_segments) for ch in chapters]
    else:
        units = [[[s] for s in ch.src_segments] for ch in chapters]

    # Translated across the whole book rather than per chapter, so the model is
    # loaded once and the count means something. mt_cache does the chunking and
    # the progress logging, and skips anything this model has already been
    # asked -- which is most of a rebuild, since a book gets rebuilt for reasons
    # that have nothing to do with its text.
    flat = [" ".join(u) for ch_units in units for u in ch_units]
    log(f"• Machine-translating {len(flat)} segment(s) {spec.src_lang}→"
        f"{spec.tgt_lang} — this is the slow step.")
    english = mt_cache.translate(translator, flat, log=log)
    if len(english) != len(flat):
        raise ValueError(
            f"translator returned {len(english)} items for {len(flat)} inputs")

    at = 0
    for ch, ch_units in zip(chapters, units):
        n = len(ch_units)
        ch.tgt_segments = english[at:at + n]
        # One bead per unit: the correspondence is exact, so there is nothing
        # for an aligner to find. Verse keeps its line breaks.
        ch.beads = [Bead(src=list(u), tgt=[t], lines=(spec.mode == "verse"))
                    for u, t in zip(ch_units, ch.tgt_segments)]
        at += n

    if not spec.translation_source_note:
        spec.translation_source_note = (
            "The English rendering is machine translation, not a previously "
            "published human translation.")
    total = sum(len(ch.beads) for ch in chapters)
    log(f"• Translated into {total} bead(s) across {len(chapters)} chapter(s).")
    return chapters


FILL_MARK = "†"      # dagger: this English is a machine's, not the translator's


def _fill_missing_translation(chapters: list[Chapter], spec: BookSpec, log) -> None:
    """Machine-translate every bead that has an original and no translation."""
    from . import mt_cache

    def is_hole(b: Bead) -> bool:
        if not b.src:
            return False
        if not b.tgt_text.strip():
            return True
        return bool(spec.fill_below) and b.score is not None and b.score < spec.fill_below

    todo = [b for ch in chapters for b in ch.beads if is_hole(b)]
    if not todo:
        log("• fill_missing: the translation covers every passage; nothing to fill.")
        return
    translator = _machine_translator(spec, log)
    log(f"• fill_missing: machine-translating {len(todo)} passage(s) the published "
        f"translation does not cover.")
    english = mt_cache.translate(translator, [" ".join(b.src) for b in todo], log=log)
    for bead, text in zip(todo, english):
        bead.tgt = [f"{FILL_MARK} {text}".strip()]
    note = (f"Passages marked {FILL_MARK} have no counterpart in the published translation "
            "and were machine translated for this edition.")
    if note not in (spec.translation_source_note or ""):
        spec.translation_source_note = " ".join(filter(None, [spec.translation_source_note, note]))


def _find_line(segs: list[str], text: str, floor: int = 88) -> int | None:
    """Index of the segment that is `text` (to OCR and cleaning noise), or None."""
    from rapidfuzz import fuzz
    want = " ".join(text.split()).lower()
    for i, seg in enumerate(segs):
        if " ".join(seg.split()).lower() == want:
            return i                     # an exact line beats the nearest one
    best, at = 0.0, None
    for i, seg in enumerate(segs):
        r = fuzz.ratio(want, " ".join(seg.split()).lower())
        if r > best:
            best, at = r, i
    return at if best >= floor else None


def _split_at_gaps(src_segs: list[str], tgt_segs: list[str], spec: BookSpec,
                   log) -> list[tuple[str, list[str], list[str]]] | None:
    """Cut one division at the holes in the translation that `translation_gaps`
    names, as ("pair", src, tgt) runs with ("hole", src, []) between them.

    A hole is German with no English: pages the scan skipped. The English side
    is cut at its marker line (`[about N lines lost ...]`, written by
    fetch_egestorff.py), and the German side at the anchors the config gives:
    the last line the English before the hole covers (`after_src`), and the
    first it picks up again (`resume_src`). Aligning each side of a hole on its
    own is what stops the text after it being dragged out of step by the lines
    that are not there. None when this division has no hole.
    """
    gaps = []
    for g in spec.translation_gaps or []:
        a = _find_line(src_segs, g.get("after_src", ""))
        b = _find_line(src_segs, g.get("resume_src", ""))
        if a is not None and b is not None and b > a:
            gaps.append((a, b))
    if not gaps:
        return None
    gaps.sort()
    marks = [i for i, ln in enumerate(tgt_segs) if ln.lstrip().startswith("[about ")]
    if len(marks) != len(gaps):
        log(f"  ⚠  {len(gaps)} translation gap(s) named for this division but "
            f"{len(marks)} marker(s) in the English; not splitting.")
        return None
    parts: list[tuple[str, list[str], list[str]]] = []
    s0 = t0 = 0
    for (a, b), m in zip(gaps, marks):
        parts.append(("pair", src_segs[s0:a + 1], tgt_segs[t0:m]))
        parts.append(("hole", src_segs[a + 1:b], []))
        s0, t0 = b, m + 1
    parts.append(("pair", src_segs[s0:], tgt_segs[t0:]))
    holes = sum(len(p[1]) for p in parts if p[0] == "hole")
    log(f"• {len(gaps)} hole(s) in the translation here: {holes} line(s) of the "
        "original have no English.")
    return parts


def _align_line_blocks(src_segs: list[str], tgt_segs: list[str], spec: BookSpec,
                       log) -> list[Bead]:
    """Pair verse line against line, in blocks of `align_block` lines."""
    if not src_segs or not tgt_segs:
        return ([Bead(src=[s], tgt=[]) for s in src_segs]
                + [Bead(src=[], tgt=[t]) for t in tgt_segs])
    n = spec.align_block
    if n > 1:
        # Align blocks of n lines, then put the lines back: the unit the
        # aligner scores must be big enough to share words with its
        # counterpart, but the page should still set verse as verse.
        src_u = ["\n".join(src_segs[i:i + n]) for i in range(0, len(src_segs), n)]
        tgt_n = max(1, round(n * len(tgt_segs) / max(1, len(src_segs))))
        tgt_u = ["\n".join(tgt_segs[i:i + tgt_n]) for i in range(0, len(tgt_segs), tgt_n)]
        beads = aligners.align(src_u, tgt_u, method=spec.aligner,
                               src_lang=spec.src_lang, log=log,
                               band=max(24, abs(len(src_u) - len(tgt_u)) + 24))
        for bead in beads:
            bead.src = [ln for blk in bead.src for ln in blk.split("\n")]
            bead.tgt = [ln for blk in bead.tgt for ln in blk.split("\n")]
        # The aligner places each cut to within a few lines; names, which
        # are the same word in both languages, say where it really falls.
        return align_refine.refine(beads)
    return aligners.align(src_segs, tgt_segs, method=spec.aligner,
                          src_lang=spec.src_lang, log=log,
                          band=max(64, abs(len(src_segs) - len(tgt_segs)) + 32))


def _align_paired(paired, spec: BookSpec, log) -> list[Chapter]:
    """Segment and align each already-paired division into beads.

    Shared by every source that arrives as matched divisions: the Gutenberg
    path (paired by heading count or by meaning) and the Perseus path
    (paired exactly on the CTS citation scheme). Only the *pairing* differs
    between them; what happens inside a division is the same work.
    """
    aligners.reset_announcement()
    verse_note_logged = False
    chapters: list[Chapter] = []
    for division, ((s_title, s_body), (t_title, t_body)) in enumerate(paired, 1):
        src_segs = segment.segment(s_body, spec.mode, spec.src_lang)
        tgt_segs = segment.segment(t_body, spec.mode, spec.tgt_lang)
        if spec.clean:
            src_segs = clean.clean_segments(src_segs)
            tgt_segs = clean.clean_segments(tgt_segs)
        if spec.mode == "verse" and spec.verse_align == "line":
            # For a translation made line for line -- a scholarly crib rather
            # than a verse rendering -- the line IS the unit of correspondence,
            # and block pairing throws that away: 325 lines of Old English
            # followed by 325 of English is not a facing text. Still aligned
            # rather than zipped, so a line the translator split or ran together
            # is absorbed by the 1-2/2-1 moves.
            if not verse_note_logged:
                log("• Verse mode: pairing line against line.")
                verse_note_logged = True
            parts = _split_at_gaps(src_segs, tgt_segs, spec, log)
            if parts is None:
                beads = _align_line_blocks(src_segs, tgt_segs, spec, log)
            else:
                beads = []
                for kind, ps, pt in parts:
                    if kind == "pair":
                        beads += _align_line_blocks(ps, pt, spec, log)
                    else:
                        # German with no English, in blocks the size the rest
                        # of the book is set in; fill_missing translates them.
                        step = max(1, spec.align_block)
                        beads += [Bead(src=ps[i:i + step], tgt=[])
                                  for i in range(0, len(ps), step)]
            for bead in beads:
                bead.lines = True
        elif spec.mode == "verse" and spec.verse_align == "stanza":
            # A stanzaic narrative is paired stanza against stanza: the stanza
            # is the unit a verse translator actually preserves, even while
            # reordering clauses freely inside it. See _align_stanzas.
            beads = _align_stanzas(s_body, t_body, spec, log, division=division)
            if beads is None:
                log("• Verse mode: no stanza breaks found on one side of "
                    f"{t_title or s_title or 'this division'}; pairing it as a block.")
                beads = _verse_blocks(src_segs, tgt_segs, spec)
            elif not verse_note_logged:
                log("• Verse mode: pairing stanza against stanza.")
                verse_note_logged = True
        elif spec.mode == "verse":
            # Poetic translations routinely reorder clauses across lines for
            # rhyme/meter, so line-by-line embedding/length alignment is
            # unreliable (a German line's "translation" can land several
            # lines away in English) — matches published dual-language poetry
            # practice instead: the whole original poem block, then the whole
            # translation block, each with its own line breaks intact, rather
            # than forcing a false line-by-line correspondence.
            if not verse_note_logged:
                log("• Verse mode: pairing whole poem blocks, not aligning "
                    "individual lines (see pipeline._fuzzy_match_divisions docstring).")
                verse_note_logged = True
            beads = _verse_blocks(src_segs, tgt_segs, spec)
        else:
            beads = aligners.align(src_segs, tgt_segs, method=spec.aligner,
                                   src_lang=spec.src_lang, log=log)
        chapters.append(Chapter(title=t_title or s_title, src_segments=src_segs,
                                tgt_segments=tgt_segs, beads=beads))

    if spec.recut:
        from . import align_lines
        log(f"• Re-cutting the translation line by line ({spec.recut_model})…")
        stats = align_lines.recut_chapters(
            chapters, src_lang=spec.src_lang, tgt_lang=spec.tgt_lang,
            model=spec.recut_model, lam=spec.recut_lambda,
            device=spec.recut_device, log=log)
        log(f"• Re-cut moved {stats['moved']} line(s) across "
            f"{stats['beads']} bead(s) in {stats['chapters']} chapter(s).")

    if spec.fill_missing:
        _fill_missing_translation(chapters, spec, log)
    total_beads = sum(len(c.beads) for c in chapters)
    log(f"• Aligned into {total_beads} bead(s) across {len(chapters)} chapter(s).")
    return chapters


def chapters_for_spec(spec: BookSpec, log=print) -> list[Chapter]:
    """The aligned chapters a spec describes, before any rendering."""
    if spec.corpus.doc_id:
        chapters = _chapters_from_corpus(spec, log)
    elif spec.perseus.work_id:
        chapters = _chapters_from_perseus(spec, log)
    elif spec.pairs_path:
        chapters = _chapters_from_pairs(spec, log)
    else:
        has_src = bool(spec.src_path or spec.src_gutenberg_id)
        has_tgt = bool(spec.tgt_path or spec.tgt_gutenberg_id)
        # Gated on has_tgt, which is what makes it silent on the
        # machine-translation path: there is no third-party translation to clear
        # when the English is one this tool wrote itself.
        if not spec.translation_pd_confirmed and has_tgt:
            log(
                "  ⚠  translation_pd_confirmed is False. A translator holds copyright "
                "on their translation separately from the public-domain original. "
                "Verify the translation is public domain (US: published before 1929) "
                "before publishing."
            )
        # Checked BEFORE the single-edition path below, because with `translate`
        # on the second side is not missing — it is about to be made. Asked the
        # other way round, an English-only edition of an untranslated original
        # was refused for wanting "the side that is missing", which is exactly
        # the side this path exists to supply.
        #
        # `sides: src` is the one case that still skips it: translating a text
        # and then printing only the original would run the slowest step in the
        # build to throw its output away.
        if spec.translate and not has_tgt and spec.sides != "src":
            chapters = _chapters_from_machine_translation(spec, log)
        # One edition given, and a monolingual edition asked for: there is
        # nothing to align it against, and demanding a second edition would be
        # demanding a translation nobody intends to print.
        elif has_src != has_tgt and spec.sides in ("src", "tgt"):
            chapters = _chapters_from_single_edition(spec, log)
        else:
            chapters = _chapters_from_editions(spec, log)

    chapters = apply_sides(chapters, spec.sides, log)
    if not chapters:
        raise ValueError(
            f"Nothing left to print: sides='{spec.sides}' removed every bead.")
    apply_tgt_replace(chapters, spec.tgt_replace, log)
    return chapters


def build_book(spec: BookSpec, *, out_dir: str = "output", verbose: bool = True,
               on_log=None, artifacts: dict | None = None,
               on_progress=None, should_stop=None) -> str:
    """Build one book. Returns the interior PDF path.

    `artifacts`, if given, is filled in with every file produced (pdf, cover,
    epub, review, audio) so a caller like the web UI can offer them all without
    re-deriving the names.
    """
    def log(msg: str) -> None:
        if verbose:
            print(msg)
        if on_log is not None:
            on_log(msg)

    out = artifacts if artifacts is not None else {}

    chapters = chapters_for_spec(spec, log)

    slug = spec.slug or _slugify(spec.title)
    # A monolingual edition is a different book from the parallel text, so it
    # gets its own filenames. Without this, narrating the English of a book you
    # already built would quietly overwrite the dual-language one beside it.
    if not spec.slug and spec.sides != "both":
        lang = spec.tgt_lang if spec.sides == "tgt" else spec.src_lang
        slug = f"{slug}-{lang or spec.sides}"
        log(f"• Monolingual output, so files are named {slug}.* — the "
            "dual-language build is left alone.")
    _claim_slug(slug, spec, out_dir, log)

    if spec.music.enabled and not spec.audio_only:
        log(f"• Matching poems against musical-literature catalog ({spec.music.catalog})…")
        music_dir = Path(out_dir) / f"{slug}-music"
        matched = 0
        for ch in chapters:
            first_line = ch.src_segments[0] if ch.src_segments else ""
            second_line = ch.src_segments[1] if len(ch.src_segments) > 1 else ""
            result = music.render_poem_music(
                first_line, second_line, catalog=spec.music.catalog,
                cache_dir=Path("cache/music"), work_dir=music_dir, log=log,
            )
            if result:
                ch.music_images, ch.music_caption = result
                matched += 1
        log(f"• Music: {matched} poem(s) matched to a setting in '{spec.music.catalog}'.")

    if spec.restyle and restylers.available(spec.tgt_lang):
        log(f"• Restyling translation ({spec.tgt_lang}) with registered restyler…")
        restyler = restylers.get(spec.tgt_lang)
        for ch in chapters:
            # Flatten every segment across this chapter's beads so the restyler
            # sees full context/order, then scatter results back in place —
            # bead boundaries (and therefore alignment) are untouched.
            spans: list[tuple[int, int]] = []
            flat: list[str] = []
            for bead in ch.beads:
                start = len(flat)
                flat.extend(bead.tgt)
                spans.append((start, len(flat)))
            if not flat:
                continue
            restyled = restyler(flat)
            if len(restyled) != len(flat):
                raise ValueError(
                    f"restyler returned {len(restyled)} items for {len(flat)} inputs"
                )
            for bead, (start, end) in zip(ch.beads, spans):
                bead.tgt = restyled[start:end]

    if spec.review:
        log(f"• Reviewing segments with local LLM ({spec.review_model})…")
        try:
            findings = reviewer.review_chapters(
                chapters, src_lang=spec.src_lang, tgt_lang=spec.tgt_lang,
                model=spec.review_model, host=spec.review_host,
                max_beads=spec.review_sample, log=log,
            )
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            review_path = str(Path(out_dir) / f"{slug}-review.md")
            Path(review_path).write_text(reviewer.format_report(findings), encoding="utf-8")
            high = sum(1 for f in findings if f.severity == "high")
            log(f"• Review flagged {len(findings)} bead(s) ({high} high-severity) → {review_path}")
            out["review"] = review_path
        except reviewer.ReviewerError as exc:
            log(f"  ⚠  Review skipped: {exc}")

    if spec.proofread:
        from . import proofread_pairs
        log(f"• Proofreading pairs on the GPU ({spec.proofread_model})…")
        try:
            findings, scanned = proofread_pairs.check_chapters(
                chapters, src_lang=spec.src_lang, tgt_lang=spec.tgt_lang,
                model=spec.proofread_model, max_beads=spec.proofread_sample, log=log)
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            proof_path = str(Path(out_dir) / f"{slug}-proofread.md")
            Path(proof_path).write_text(
                proofread_pairs.format_report(findings, scanned=scanned,
                                              model=spec.proofread_model),
                encoding="utf-8")
            high = sum(1 for f in findings if f.severity == "high")
            log(f"• Proofread flagged {len(findings)} of {scanned} pair(s) "
                f"({high} high) → {proof_path}")
            out["proofread"] = proof_path
        except proofread_pairs.ProofreadError as exc:
            log(f"  ⚠  Proofreading skipped: {exc}")

    out_path = ""
    if spec.audio_only:
        # Rendering nothing is the point: an existing PDF for this book stays
        # exactly as it was.
        log("• Audio only — skipping the PDF, cover and EPUB.")
    else:
        out_path = _render_print(chapters, spec, slug, out_dir, out, log)

    if spec.audio.enabled or spec.audio_only:
        spec.audio.first = spec.first
        try:
            out["audio"] = audio.build_audiobook(
                chapters, spec=spec.audio, out_dir=out_dir, slug=slug,
                title=spec.title, author=spec.author, src_lang=spec.src_lang,
                tgt_lang=spec.tgt_lang, log=log, on_progress=on_progress,
                should_stop=should_stop,
            )
            out_path = out_path or (out["audio"].get("book") or "")
            _check_narration(out, spec, slug, out_dir, log)
        except audio.AudioError as exc:
            # Never lose a finished book to a TTS problem — the PDF (when there
            # is one) is already written, so report and carry on.
            log(f"  ⚠  Audiobook skipped: {exc}")
            if spec.audio_only:
                raise

    return out_path


def _check_narration(out: dict, spec: BookSpec, slug: str, out_dir: str,
                     log) -> None:
    """Listen back to what was just narrated and report what isn't a reading.

    Advisory, like the text reviewer: a flagged narration is still written and
    still playable. What it buys is knowing *where* to listen -- the failures
    worth catching (a sentence the engine dropped, a stretch the model babbled)
    are silent to every other stage of the build, and finding them by ear means
    sitting through hours of audio.
    """
    mode = (spec.audio.check or "off").lower()
    if mode == "off":
        return
    from . import narration_check

    audio_dir = Path(out_dir) / f"{slug}-audio"
    path = Path(out_dir) / f"{slug}-narration-check.md"
    listen = mode == "listen"
    elsewhere = None
    if listen and not narration_check.Recognizer.available()[0]:
        # The narrator's virtualenv cannot also hold the recognizer; see
        # narration_check.recognizer_interpreter.
        elsewhere = narration_check.recognizer_interpreter()
        if elsewhere is None:
            log("  ⚠  Listening pass unavailable (no faster-whisper here or in "
                "a .venv-asr beside it — see requirements-audio.txt); "
                "checking for blanks only.")
            listen = False
    try:
        if elsewhere is not None:
            log(f"• Listening back to the narration with "
                f"{elsewhere.parent.parent.name}…")
            report = narration_check.check_in(elsewhere, audio_dir, path, log=log)
        else:
            # Forwarded rather than swallowed: the listening pass can be an
            # hour on a long book, and a progress line per chapter is the
            # difference between "working" and "hung" in the UI log.
            report = narration_check.check(audio_dir, asr=listen, log=log)
    except Exception as exc:  # noqa: BLE001 - advisory; never lose a finished book
        log(f"  ⚠  Narration check skipped: {exc}")
        return

    path.write_text(narration_check.format_report(report), encoding="utf-8")
    # The same findings as data, for the UI to list under the audio player with
    # a seek button on each one. A six-hour book is not searchable by reading a
    # timestamp off a page and dragging a scrubber.
    path.with_suffix(".json").write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=1),
        encoding="utf-8")
    out["narration_check"] = str(path)
    if report.findings:
        kinds = ", ".join(sorted({f.kind for f in report.findings}))
        log(f"  ⚠  Narration check flagged {len(report.findings)} spot(s) "
            f"({kinds}) → {path}")
    else:
        log("• Narration check: no blanks or distortion in the finished audio.")


def _render_print(chapters, spec: BookSpec, slug: str, out_dir: str, out: dict,
                  log) -> str:
    """Render the print edition: interior PDF, then cover and EPUB if asked."""
    if spec.decor.chapter_images:
        import re

        found = 0
        for ch in chapters:
            m = re.search(r"\d+", ch.title or "")
            if m:
                p = Path(spec.decor.chapter_images.format(n=int(m.group())))
                if p.is_file():
                    ch.image = str(p)
                    found += 1
        log(f"• Chapter pictures: {found} of {len(chapters)} chapters.")

    pages = _estimate_pages(chapters)
    out_path = str(Path(out_dir) / f"{slug}.pdf")

    log(f"• Rendering PDF (≈{pages} pages) → {out_path}")
    _, actual_pages = render_pdf.render(
        chapters,
        out_path=out_path,
        title=spec.title,
        author=spec.author,
        src_lang=spec.src_lang,
        tgt_lang=spec.tgt_lang,
        trim=spec.trim,
        first=spec.first,
        density=spec.density,
        estimated_pages=pages,
        font_spec=spec.font,
        decor=spec.decor,
        copyright=spec.copyright,
        translation_note=spec.translation_source_note,
        include_toc=spec.toc,
    )
    log(f"✓ Done: {out_path} ({actual_pages} pages)")
    out["pdf"] = out_path
    out["pages"] = actual_pages
    if actual_pages > KDP_MAX_PAGES:
        # Silence here is expensive: a parallel text is two books' worth of
        # text, so it crosses this line easily -- Klopstock's Messias came out
        # at 1,366 -- and nothing downstream notices. The cover is generated
        # anyway, with a spine thicker than KDP accepts, and the rejection
        # arrives from the dashboard after the upload rather than from here.
        log(f"  ⚠  {actual_pages} pages exceeds KDP's {KDP_MAX_PAGES}-page "
            "maximum for a paperback interior, so this cannot be printed as "
            "one volume. Split it with --src-range (e.g. two volumes at half "
            "the divisions each), which also gives each volume its own "
            "printable spine.")

    # The book's own picture (assets/emblems/books.yaml) unless its config
    # names an emblem.
    emblem = spec.cover.emblem or cover.emblem_for(slug)
    edition_line = spec.cover.edition_line
    if edition_line is None and spec.sides in ("src", "tgt"):
        edition_line = " "    # no label: a one-language book is no parallel edition
    if spec.cover.enabled:
        cover_path = str(Path(out_dir) / f"{slug}-cover.pdf")
        _, dims = cover.render_cover(
            cover_path,
            style=spec.cover.style,
            title=spec.title, author=spec.author,
            src_lang=spec.src_lang, tgt_lang=spec.tgt_lang,
            trim=spec.trim, pages=actual_pages, paper=spec.cover.paper,
            font_spec=spec.font, background=spec.cover.background,
            accent=spec.cover.accent, blurb=spec.cover.blurb,
            publisher=spec.copyright.publisher,
            spine_logo=spec.cover.spine_logo, emblem=emblem,
            edition_line=edition_line,
        )
        w, h, spine = dims
        log(f"✓ Cover: {cover_path} ({w:.3f} × {h:.3f} in, spine {spine:.3f} in)")
        out["cover"] = cover_path

    if spec.epub:
        epub_path = str(Path(out_dir) / f"{slug}.epub")
        ebook_cover_path = None
        try:
            ebook_cover_path = str(Path(out_dir) / f"{slug}-epub-cover.png")
            cover.render_ebook_cover(
                ebook_cover_path, style=spec.cover.style,
                title=spec.title, author=spec.author,
                src_lang=spec.src_lang, tgt_lang=spec.tgt_lang, trim=spec.trim,
                font_spec=spec.font, accent=spec.cover.accent,
                background=spec.cover.background, emblem=emblem,
                edition_line=edition_line,
            )
        except RuntimeError as exc:
            log(f"  ⚠  Skipping EPUB cover image: {exc}")
            ebook_cover_path = None
        render_epub.render(
            chapters,
            out_path=epub_path,
            title=spec.title,
            author=spec.author,
            src_lang=spec.src_lang,
            tgt_lang=spec.tgt_lang,
            first=spec.first,
            font_spec=spec.font,
            decor=spec.decor,
            copyright=spec.copyright,
            translation_note=spec.translation_source_note,
            cover_image_path=ebook_cover_path,
        )
        log(f"✓ EPUB: {epub_path}")
        out["epub"] = epub_path

    return out_path
