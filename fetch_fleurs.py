"""Pair Les Fleurs du Mal with Cyril Scott's selection, poem by poem.

Writes input/fleurs_du_mal.json for config/books.yaml's `pairs_path`.

    python fetch_fleurs.py

Why this is a table and not an aligner: Scott translated 54 poems out of a much
larger book, several under titles of his own ("Echoes" for "Correspondances",
"Sonnet XLIII" for an untitled poem). Matching them by meaning printed
neighbouring poems opposite each other. PAIRS below names every one by the
first line on each side, and the script stops if a line matches no poem or two.

French: Gutenberg #61565, a complete edition. (#6099, used before, lacks poems
Scott translated, "La Géante" and "Parfum exotique" among them.)
English: Gutenberg #36098, Cyril Scott, "The Flowers of Evil", 1909.
"""
import json
import pathlib
import re
import sys
import unicodedata

from book_creator import fetch

REPO = pathlib.Path(__file__).resolve().parent
OUT = REPO / "input" / "fleurs_du_mal.json"
FRENCH_ID, ENGLISH_ID = 61565, 36098

# (first words of Scott's poem, first words of Baudelaire's)
PAIRS = [
    ("When by the changeless Power", "Lorsque, par un décret"),
    ("In Nature's temple", "La Nature est un temple"),
    ("Alas--my poor Muse", "Ma pauvre Muse"),
    ("Oh Muse of my heart", "O Muse de mon cœur"),
    ("The cloisters old", "Les cloîtres anciens"),
    ("My childhood was nought", "Ma jeunesse ne fut"),
    ("This heavy burden", "Pour soulever un poids"),
    ("A long while I dwelt", "J'ai longtemps habité"),
    ("Free man! the sea", "Homme libre, toujours"),
    ("I am lovely, O mortals", "Je suis belle"),
    ("It could ne'er be those beauties", "Ce ne seront jamais"),
    ("I should have loved", "Du temps que la Nature"),
    ("O Beauty! dost thou", "Viens-tu du ciel"),
    ("When, with closed eyes", "Quand, les deux yeux fermés"),
    ("O fleece, that foams", "O toison, moutonnant"),
    ("With pearly robes", "Avec ses vêtements"),
    ("Ah, when thou shalt slumber", "Lorsque tu dormiras"),
    ("Oh, Mother of Memories", "Mère des souvenirs"),
    ("The sun is enveloped", "Le soleil s'est couvert"),
    ("\"From whence it comes", "«D'où vous vient"),
    ("The Demon, in my lofty vault", "Le Démon, dans ma chambre"),
    ("What sayest thou, to-night", "Que diras-tu ce soir"),
    ("They stand before me now", "Ils marchent devant moi"),
    ("When the morning white", "Quand chez les débauchés"),
    ("The hour approacheth", "Voici venir les temps"),
    ("Meseemeth thy glance", "On dirait ton regard"),
    ("My sister, my dear", "Mon enfant, ma sœur"),
    ("You are a roseate autumn-sky", "Vous êtes un beau ciel"),
    ("Shortly we will plunge", "Bientôt nous plongerons"),
    ("Imagine Diana", "Imaginez Diane"),
    ("In a country perfumed", "Au pays parfumé"),
    ("Oh, Agatha, tell", "Dis-moi, ton cœur"),
    ("Just like an angel", "Comme les anges"),
    ("They ask me--thy crystalline", "Ils me disent, tes yeux"),
    ("To-night the Moon dreams", "Ce soir, la lune rêve"),
    ("All ardent lovers", "Les amoureux fervents"),
    ("Beneath the shades of sombre yews", "Sous les ifs noirs"),
    ("Oft Music possesses me", "La musique souvent"),
    ("Where snails abound", "Dans une terre grasse"),
    ("How sweet and bitter", "Il est amer et doux"),
    ("The rainy moon", "Pluviôse, irrité"),
    ("Great forests, you alarm me", "Grands bois, vous m'effrayez"),
    ("\"Beneath this sky, so livid", "De ce ciel bizarre"),
    ("Where'er he may rove", "En quelque lieu qu'il aille"),
    ("The loveliest eyes", "Vous pouvez mépriser"),
    ("How beauteous the sun", "Que le Soleil est beau"),
    ("Be wise, O my Woe", "Sois sage, ô ma Douleur"),
    ("Around me thundered", "La rue assourdissante"),
    ("When I behold thee wander", "Quand je te vois passer"),
    ("O last of Autumn", "O fins d'automne"),
    ("To-day the Distance", "Aujourd'hui l'espace"),
    ("Like thoughtful cattle", "Comme un bétail pensif"),
    ("We will have beds", "Nous aurons des lits"),
    ("It is Death that consoles", "C'est la Mort qui console"),
]

# Headings that open a part of the book rather than a poem. Whatever sits
# between one of these and the next heading is not verse.
SECTIONS = {
    "SPLEEN ET IDÉAL", "FLEURS DU MAL", "RÉVOLTE", "LE VIN", "LA MORT",
    "PIÈCES AJOUTÉES", "DANS LA SECONDE ÉDITION (1861)", "PIÈCES EXTRAITES",
    'DES "ÉPAVES"', "PIÈCES EXTRAITES DE L'ÉDITION POSTHUME",
    'DITE "DÉFINITIVE" (1868)',
}
ROMAN = re.compile(r"^[IVX]{1,5}$")
# Headings the contents list does not capitalise for us.
TITLES = {
    "LE LÉTHÉ": "Le Léthé",
    "VOYAGE": "Le Voyage",
    "SUR LE TASSE EN PRISON": "Sur Le Tasse en prison",
    "D'EUGÈNE DELACROIX": "d'Eugène Delacroix",
    "A THÉODORE DE BANVILLE": "A Théodore de Banville",
    "DE M. HONORÉ DAUMIER": "de M. Honoré Daumier",
    "LE CALUMET DE PAIX": "Le Calumet de paix",
    "IMITÉ DE LONGFELLOW": "Imité de Longfellow",
    "LA PRIÈRE D'UN PAÏEN": "La Prière d'un païen",
    "STATUE ALLÉGORIQUE DANS LE GOUT DE LA RENAISSANCE":
        "Statue allégorique dans le gout de la Renaissance",
}


def key(text: str) -> str:
    """Letters only, unaccented and lower-case, for matching across editions."""
    text = text.replace("œ", "oe").replace("Œ", "oe").replace("æ", "ae")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text.lower() if c.isascii() and c.isalnum())


def rows(text: str):
    """(blank lines before, line) for every printed line."""
    gap = 0
    for line in text.splitlines():
        if line.strip():
            yield gap, line.strip()
            gap = 0
        else:
            gap += 1


class Poem:
    def __init__(self, title: str = ""):
        self.title = title
        self.stanzas: list[list[str]] = []
        self.new_part = False    # a part number has just been printed

    def add(self, line: str, gap: int):
        self.new_part = False
        if gap >= 2 or not self.stanzas:
            self.stanzas.append([])
        self.stanzas[-1].append(line)

    def label(self, line: str):
        """A subtitle or part number: a stanza of its own."""
        self.stanzas.append([line])
        self.stanzas.append([])

    @property
    def verse(self) -> list[str]:
        return [ln for st in self.stanzas for ln in st
                if not ROMAN.match(ln.rstrip("."))]


def french_titles(text: str) -> dict[str, str]:
    """Correctly capitalised titles, from the edition's own contents list."""
    found = {}
    for _gap, line in rows(text):
        m = re.match(r"^[IVXLC]+\.\s+(.+?)\.?$", line)
        if m:
            title = re.sub(r"\[\d+\]|_|\s*\(.*?condamn.*?\)", "", m[1]).strip()
            found.setdefault(key(title), title)
    return found


def french_poems(text: str) -> list[Poem]:
    # Editor's footnotes and notes are bracketed, some over several lines.
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"\[(?:[^\[\]])*\]", "", text)
    titles = french_titles(text)

    poems: list[Poem] = []
    poem = None
    started = skipping = preface = False
    for gap, line in rows(text):
        bare = re.sub(r"\(_Pièce condamnée_\)|_", "", line).strip()
        heading = (gap >= 3 and len(bare) < 70 and bare == bare.upper()
                   and any(c.isalpha() for c in bare))
        if not started:
            if heading and bare == "AU LECTEUR":
                started = True
            else:
                continue
        if heading and bare.startswith("PROJETS D"):
            preface = True
        if preface:
            if bare != "PIÈCES AJOUTÉES":
                continue
            preface = False
        if bare in ("TABLE", "TABLE DES MATIÈRES"):
            break
        if bare and set(bare) <= {"*", " "}:
            # An asterism separates a poem from an untitled one after it.
            # It is printed on two lines ("*" then "* *"): open one poem.
            skipping = False
            if not (poem and not poem.title and not poem.verse):
                poem = Poem()
                poems.append(poem)
            continue
        # Some variant headings end in a lower-case date, so test them first.
        if bare.startswith("VARIANTE") or (heading and bare in SECTIONS):
            poem, skipping = None, True
            continue
        if heading:
            skipping = False
            name = TITLES.get(bare) or titles.get(key(bare)) or bare.capitalize()
            if ROMAN.match(bare):
                if poem:
                    poem.label(bare)
                    poem.new_part = True
                continue
            # A heading before any verse, or right after a part number, is a
            # subtitle ("Un Fantôme", II, "Le Parfum"), not a new poem.
            if poem is not None and (not poem.verse or poem.new_part):
                poem.label(name)
                poem.new_part = False
                continue
            poem = Poem(name)
            poems.append(poem)
            continue
        if skipping or poem is None:
            continue
        poem.add(TITLES.get(line, line.replace("_", "")), gap)
    # The text after the last poem is the contents list and bibliography.
    last = next(i for i, p in enumerate(poems)
                if p.title.upper().startswith("ÉPIGRAPHE POUR UN LIVRE"))
    poems = poems[:last + 1]
    for p in poems:
        p.stanzas = [st for st in p.stanzas if st]
    return [p for p in poems if p.verse]


def english_poems(text: str) -> list[Poem]:
    first = text.index("When by the changeless Power")
    start = text.rindex("Benediction", 0, first)
    poems: list[Poem] = []
    for gap, line in rows(text[start:]):
        if line.startswith("End of Project") or line.startswith("End of the Project"):
            break
        if not poems or gap >= 7:
            poems.append(Poem(line.strip('"')))
            continue
        if ROMAN.match(line):
            poems[-1].label(line)
            continue
        poems[-1].add(line.replace("_", ""), gap)
    for p in poems:
        p.stanzas = [st for st in p.stanzas if st]
    return poems


def find(poems: list[Poem], opening: str) -> int:
    """The one poem whose verse begins with `opening`."""
    want = key(opening)
    hits = [i for i, p in enumerate(poems)
            if any(key(ln).startswith(want) for ln in p.verse[:3])]
    if len(hits) != 1:
        sys.exit(f"{opening!r} opens {len(hits)} poems, not one")
    return hits[0]


def chapter_title(french: Poem, english: Poem | None) -> str:
    title = french.title or french.verse[0].strip("«» ").rstrip(" ,;:.!?-")
    if english and key(english.title) != key(title):
        return f"{title} / {english.title}"
    return title


def main():
    load = lambda gid: fetch.strip_gutenberg_boilerplate(fetch.fetch_gutenberg(gid))
    french = french_poems(load(FRENCH_ID))
    english = english_poems(load(ENGLISH_ID))

    matched: dict[int, Poem] = {}
    used: set[int] = set()
    for en_line, fr_line in PAIRS:
        e, f = find(english, en_line), find(french, fr_line)
        if e in used or f in matched:
            sys.exit(f"{en_line!r} / {fr_line!r}: a poem is paired twice")
        used.add(e)
        matched[f] = english[e]
    left = [p.title for i, p in enumerate(english) if i not in used]
    if left:
        sys.exit(f"Scott's poems with no French named in PAIRS: {left}")

    chapters = []
    for i, poem in enumerate(french):
        other = matched.get(i)
        # The first line stands alone: the renderer sets a chapter's first
        # passage in the book's display face, which a whole stanza swamps.
        first, *rest = poem.stanzas
        stanzas = [first[:1], first[1:], *rest]
        sections = [{"paired": True, "src": "\n".join(st), "tgt": ""}
                    for st in stanzas if st]
        if other:
            sections += [{"paired": True, "src": "", "tgt": "\n".join(st)}
                         for st in other.stanzas]
        chapters.append({"title": chapter_title(poem, other), "sections": sections})
    OUT.write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1),
                   encoding="utf-8")

    sys.stdout.reconfigure(encoding="utf-8")
    print(f"wrote {OUT.name}: {len(french)} French poems, "
          f"{len(matched)} with Scott's English")
    # Scott mostly keeps the line count, so a difference is worth a look.
    for i, other in sorted(matched.items()):
        a, b = len(french[i].verse), len(other.verse)
        if a != b:
            print(f"  lines differ: {chapter_title(french[i], other)} "
                  f"(French {a}, English {b})")


if __name__ == "__main__":
    main()
