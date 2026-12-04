"""The poem-by-poem pairing behind Buch der Lieder."""
import json
from pathlib import Path

import fetch_lieder as fl
from book_creator import music

PAIRS_FILE = Path(__file__).resolve().parent.parent / "input" / "buch_der_lieder.json"
GAP, STANZA = "\n" * 6, "\n" * 4


def chapters():
    return json.loads(PAIRS_FILE.read_text(encoding="utf-8"))["chapters"]


def lines(chapter, side):
    return [ln for s in chapter["sections"] for ln in s[side].splitlines()]


def test_english_title_in_its_own_block_starts_a_new_poem():
    text = GAP.join([
        "SONNETS TO MY MOTHER, B. HEINE.",
        f"I.{STANZA}First sonnet line,\nsecond line.",
        "THE SPHINX.",
        "This is the old wood,\nsweet trees.",
        "TANNHAeUSER.",
        "Good Christians all,\nbe not entrapped.",
    ])
    got = [p.verse[0] for p in fl.english_poems(text)]
    assert got == ["First sonnet line,", "This is the old wood,",
                   "Good Christians all,"]


def test_every_pair_is_in_the_built_file_and_nothing_else_is():
    paired = [c for c in chapters() if lines(c, "tgt")]
    assert len(paired) == len(fl.PAIRS)


def test_translations_sit_under_their_own_poems():
    sides = [(" ".join(lines(c, "src")), " ".join(lines(c, "tgt")))
             for c in chapters()]
    for german, english in [
        ("Ich weiß nicht, was soll es bedeuten", "I know not what spell"),
        ("Du schönes Fischermädchen", "Thou fairest fisher maiden"),
        ("Ein Fichtenbaum steht einsam", "There stands a lonely pine-tree"),
        ("Am Meer, am wüsten, nächtlichen Meer", "By the sea, by the desolate"),
    ]:
        assert [e for g, e in sides if german in g and english in e]


def test_poems_from_other_books_are_left_out():
    english = " ".join(" ".join(lines(c, "tgt")) for c in chapters())
    for opening in ("Good Christians all", "In the dreamy wood I wander",
                    "Up amidst the clouds, the moon", "TANNHAeUSER"):
        assert opening not in english


def test_each_dichterliebe_song_lands_on_exactly_one_poem():
    songs = music._REGISTRIES["dichterliebe"]
    found = []
    for chapter in chapters():
        src = lines(chapter, "src")
        setting = music.find_setting(src[0], songs, src[1] if len(src) > 1 else "")
        if setting:
            found.append(setting.number)
    assert sorted(found) == list(range(1, 17))
