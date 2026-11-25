"""BookSpec.pairs_path: sections a fetch script has already paired.

The pairing is supplied, so these check that it is kept exactly: a heading
stays one bead with both languages, a one-sentence section is one bead, and a
chapter marked `translate` gets its English from the registered translator,
verse a sentence at a time with its line breaks kept.
"""

from __future__ import annotations

import json

import pytest

from book_creator import pipeline, translators
from book_creator.model import BookSpec


@pytest.fixture(autouse=True)
def _clean_registry():
    translators.clear()
    yield
    translators.clear()


def _build(tmp_path, chapters, **kw):
    p = tmp_path / "pairs.json"
    p.write_text(json.dumps({"chapters": chapters}), encoding="utf-8")
    spec = BookSpec(title="T", author="A", src_lang="la", pairs_path=str(p),
                    aligner="gale-church", translation_pd_confirmed=True, **kw)
    return pipeline._chapters_from_pairs(spec, lambda _m: None)


def test_sections_keep_their_pairing(tmp_path):
    chapters = _build(tmp_path, [{"title": "Book I", "sections": [
        {"heading": True, "src": "I. Sidonius Constantio suo salutem.",
         "tgt": "I. To his friend Constantius"},
        {"src": "Diu praecipis.", "tgt": "You have long urged me."},
        {"src": "Nam de Marco Tullio silere melius puto.",
         "tgt": "Of Cicero I had best be dumb."},
    ]}])
    (ch,) = chapters
    assert ch.title == "Book I"
    head, a, b = ch.beads
    assert head.heading and head.src_text.startswith("I. Sidonius")
    assert head.tgt_text == "I. To his friend Constantius"
    assert (a.src_text, a.tgt_text) == ("Diu praecipis.", "You have long urged me.")
    assert b.tgt_text == "Of Cicero I had best be dumb."


def test_translate_chapter_renders_verse_by_sentence(tmp_path):
    translators.register("la", lambda texts: [t.upper() for t in texts])
    chapters = _build(tmp_path, [{"title": "Poem I", "translate": True, "sections": [
        {"heading": True, "src": "CARMEN I.", "tgt": "Poem I."},
        {"verse": True, "src": "Cum iuvenem super astra Iovem\nsusciperetque deus,\n"
                               "certavere numina numen.\nMars dixit."},
    ]}])
    beads = chapters[0].beads
    assert beads[0].heading and beads[0].tgt_text == "Poem I."
    # Two sentences: lines 1-3, then line 4. Each keeps its line breaks.
    assert [b.src for b in beads[1:]] == [
        ["Cum iuvenem super astra Iovem", "susciperetque deus,", "certavere numina numen."],
        ["Mars dixit."]]
    assert all(b.lines for b in beads[1:])
    assert beads[1].tgt_text == "CUM IUVENEM SUPER ASTRA IOVEM SUSCIPERETQUE DEUS, CERTAVERE NUMINA NUMEN."


def test_verse_against_prose_keeps_the_lines(tmp_path):
    # A Loeb: verse on the left, a prose translation facing it. Every line
    # of the original survives in order, with its breaks, and the English of
    # each bead is one paragraph.
    src = ("Surge, nugator, lacerande virgis.\nSurge, ne longus tibi somnus,\n"
           "unde non speras, veniat.\nErumpe lectulo, Parmeno.")
    tgt = ("Up with you, you waster! Up, or a long, long sleep will come on you "
           "from where you dread it least. Out with you, Parmeno, from your bed!")
    chapters = _build(tmp_path, [{"title": "II", "sections": [
        {"verse": True, "src": src, "tgt": tgt}]}])
    beads = chapters[0].beads
    assert [ln for b in beads for ln in b.src] == src.split("\n")
    assert all(b.lines for b in beads)
    assert all(len(b.tgt) <= 1 for b in beads)
    assert " ".join(b.tgt_text for b in beads if b.tgt) == tgt


def test_verse_against_verse_keeps_both_sides_lines(tmp_path):
    src = "Ales diei nuntius\nlucem propinquam praecinit.\nNos excitator mentium\niam Christus ad vitam vocat."
    tgt = "The winged herald of the day\nProclaims the morn's approaching ray.\nAnd Christ the Lord our souls excites\nAnd so to life our life invites."
    chapters = _build(tmp_path, [{"title": "I", "sections": [
        {"verse": True, "tgt_verse": True, "src": src, "tgt": tgt}]}])
    beads = chapters[0].beads
    assert [ln for b in beads for ln in b.src] == src.split("\n")
    assert [ln for b in beads for ln in b.tgt] == tgt.split("\n")
    assert all(b.lines for b in beads)


def test_translate_leaves_published_english_alone(tmp_path):
    translators.register("la", lambda texts: [t.upper() for t in texts])
    chapters = _build(tmp_path, [{"title": "Mixed", "translate": True, "sections": [
        {"src": "Vale.", "tgt": "Farewell."},
        {"src": "Iterum vale."},
    ]}])
    a, b = chapters[0].beads
    assert a.tgt_text == "Farewell."
    assert b.tgt_text == "ITERUM VALE."
