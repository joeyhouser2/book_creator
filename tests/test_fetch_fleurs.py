"""The poem-by-poem pairing behind Les Fleurs du Mal."""
import json
from pathlib import Path

import pytest

import fetch_fleurs as ff

PAIRS_FILE = Path(__file__).resolve().parent.parent / "input" / "fleurs_du_mal.json"


def poem(*lines, title=""):
    p = ff.Poem(title)
    p.stanzas = [list(lines)]
    return p


def test_find_matches_one_poem_across_spelling_differences():
    poems = [poem("O Muse de mon cœur, amante des palais,"),
             poem("Ma pauvre Muse, hélas!")]
    assert ff.find(poems, "O Muse de mon coeur") == 0


@pytest.mark.parametrize("opening", ["Rien de tel", "Le soleil"])
def test_find_stops_on_no_match_or_two(opening):
    poems = [poem("Le soleil s'est couvert"), poem("Le soleil rayonnait")]
    with pytest.raises(SystemExit):
        ff.find(poems, opening)


def test_french_parser_splits_untitled_poems_and_drops_variants():
    gap = "\n" * 10
    # The first heading needs its blank lines too, as it has in the file.
    text = gap + gap.join([
        "AU LECTEUR", "Premier vers,", "BALCON", "Vers du balcon,",
        " *\n\n* *", "Vers sans titre,",
        "VARIANTE DE LA PREMIÈRE ÉDITION", "Vers rejeté,",
        "ÉPIGRAPHE POUR UN LIVRE CONDAMNÉ", "Lecteur paisible,",
    ])
    got = [p.verse for p in ff.french_poems(text)]
    assert got == [["Premier vers,"], ["Vers du balcon,"], ["Vers sans titre,"],
                   ["Lecteur paisible,"]]


def test_french_parser_keeps_a_titled_part_inside_its_poem():
    gap = "\n" * 10
    # The first heading needs its blank lines too, as it has in the file.
    text = gap + gap.join([
        "AU LECTEUR", "Un vers,", "UN FANTÔME", "I", "LES TÉNÈBRES",
        "Dans les caveaux,", "II", "LE PARFUM", "Lecteur,",
        "ÉPIGRAPHE POUR UN LIVRE CONDAMNÉ", "Lecteur paisible,",
    ])
    poems = ff.french_poems(text)
    assert len(poems) == 3
    assert poems[1].verse[-1] == "Lecteur,"


def test_built_pairs_put_each_translation_under_its_own_poem():
    chapters = json.loads(PAIRS_FILE.read_text(encoding="utf-8"))["chapters"]
    sides = {}
    for ch in chapters:
        src = " ".join(s["src"] for s in ch["sections"])
        tgt = " ".join(s["tgt"] for s in ch["sections"])
        if tgt.strip():
            sides[ch["title"]] = (src, tgt)
    assert len(sides) == len(ff.PAIRS)
    for title, french, english in [
        ("La Géante / The Giantess", "Du temps que la Nature", "I should have loved"),
        ("Parfum exotique / Exotic Perfume", "Quand, les deux yeux", "When, with closed eyes"),
        ("La Chevelure", "O toison", "O fleece"),
    ]:
        assert french in sides[title][0] and english in sides[title][1]
