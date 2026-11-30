"""Pair Heine's Buch der Lieder with Emma Lazarus's translations, poem by poem.

Writes input/buch_der_lieder.json for config/books.yaml's `pairs_path`.

    python fetch_lieder.py

PAIRS names every translated poem by its first line on each side, and the
script stops if a line matches no poem or two. Aligning the two editions by
meaning does not work here: Lazarus selected, numbered "Homeward Bound" her own
way, and put many poems from Heine's later books into the same volume. Those
have no German in Buch der Lieder and are left out.

German: Gutenberg #3498. English: Gutenberg #31726, Emma Lazarus, "Poems and
Ballads of Heinrich Heine" (1881 printing on the scan).
"""
import json
import pathlib
import re
import sys

from book_creator import fetch
from fetch_fleurs import Poem, find, key, rows

REPO = pathlib.Path(__file__).resolve().parent
OUT = REPO / "input" / "buch_der_lieder.json"
GERMAN_ID, ENGLISH_ID = 3498, 31726

# (first line of the German, first line of Lazarus)
PAIRS = [
    ("Das ist der alte Mährchenwald", "This is the old enchanted wood"),
    ('"Donna Clara! Donna Clara', '"Donna Clara! Donna Clara'),
    ("Ich bin's gewohnt", "I have been wont"),
    ("Im tollen Wahn", "In fond delusion"),
    ("Ein Fichtenbaum steht", "There stands a lonely pine-tree"),
    ("Nacht lag auf meinen Augen", "Night lay upon my eyelids"),
    ("In mein gar zu dunkles", "In my life, too full"),
    ("Ich weiß nicht, was soll", "I know not what spell"),
    ("Mein Herz, mein Herz ist", "My heart, my heart is heavy"),
    ("Im Walde wandl", "In tears through the woods"),
    ("Die Nacht ist feucht und stürmisch", "The night is wet and stormy"),
    ("Als ich, auf der Reise", "When I met by chance"),
    ("Wir saßen am Fischerhause", "We sat in the fisher's cabin"),
    ("Du schönes Fischermädchen", "Thou fairest fisher maiden"),
    ("Der Mond ist aufgegangen", "The moon is up, and brightly"),
    ("Der Wind zieht seine", "The night wind draws"),
    ("Der Sturm spielt auf", "The storm for a dance"),
    ("Der Abend kommt gezogen", "The evening shades are falling"),
    ("Wenn ich an deinem Hause", "When I before thy dwelling"),
    ("Das Meer erglänzte", "The sea outspreading"),
    ("Da droben auf jenem", "Up yonder on the mountain"),
    ("Am fernen Horizonte", "Upon the far horizon"),
    ("Sei mir gegrüßt, du große", "All hail to thee, thou fairest"),
    ("So wandl ich wieder", "I tread the dear familiar"),
    ("Ich trat in jene Hallen", "Here to her vows"),
    ("Still ist die Nacht", "The quiet night broods"),
    ("Wie kannst du ruhig", "How can'st thou slumber"),
    ('"Die Jungfrau schläft', "The maiden sleeps"),
    ("Ich stand in dunkeln", "I gazed upon her portrait"),
    ("Ich unglückselger Atlas", "I, a most wretched Atlas"),
    ("Die Jahre kommen", "The years are coming"),
    ("Mir träumte: traurig", "I dreamed that the moon"),
    ("Was will die einsame", "What means this lonely"),
    ("Der bleiche, herbstliche", "The pale half-moon"),
    ("Das ist ein schlechtes", "To-night is wretched weather"),
    ("Man glaubt, daß ich", "They think my heart"),
    ("Deine weißen Lilienfinger", "Ah, those pure white"),
    ('"Hat sie sich denn', "\"Did she ne'er express"),
    ("Sie liebten sich beide", "They loved one another"),
    ("Und als ich euch meine", "And when I lamented"),
    ("Ich rief den Teufel", "I called the devil"),
    ("Mensch, verspotte nicht", "Mortal, sneer not"),
    ("Die heilgen drei Könige", "Three holy kings"),
    ("Mein Kind, wir waren", "My child, we two"),
    ("Das Herz ist mir bedrückt", "My heart is heavy; from"),
    ("Wie der Mond sich", "As the moon with splendor"),
    ("Im Traum sah ich die Geliebte", "In a dream I saw"),
    ('"Teurer Freund! Was soll', '"Dearest friend, what may'),
    ("Werdet nur nicht", "Only bear with me"),
    ("Nun ist es Zeit", "'Tis time that, more"),
    ("Den König Wiswamitra", "The great king Wiswamitra"),
    ("Herz, mein Herz, sei", "Heart, my heart, oh"),
    ("Du bist wie eine Blume", "Thou seemest like a flower"),
    ("Kind! Es wäre dein", "Child, I must be very"),
    ("Wenn ich auf dem Lager", "When on my couch"),
    ("Mädchen mit dem roten", "Maiden with the lips"),
    ("Mag da draußen Schnee", "Let the snow without"),
    ("Andre beten zur Madonne", "Some to Mary bend"),
    ("Verriet mein blasses", "Did not my pallid cheek"),
    ("Teurer Freund, du bist verliebt", "Dearest friend, thou art in love"),
    ("Ich wollte bei dir", "I fain by thee"),
    ("Saphire sind die Augen", "Sapphires are those eyes"),
    ("Habe mich mit Liebesreden", "Lovers' vows"),
    ("Zu fragmentarisch", "Our life and the world"),
    ("Ich hab mir lang", "Long through my racked"),
    ("Sie haben heut abend", "To-night they give a party"),
    ("Ich wollt, meine Schmerzen", "I fain would outpour"),
    ("Du hast Diamanten", "Thou hast diamonds"),
    ("Wer zum ersten Male", "He who for the first time"),
    ("Gaben mir Rat", "They gave me advice"),
    ("Diesen liebenswürdgen", "This most amiable"),
    ("Mir träumt': ich bin", "I dreamt I was Almighty"),
    ("Ich hab euch im besten", "I left you in the midmost"),
    ("Von schönen Lippen", "Oh, to be chased"),
    ("Wir fuhren allein", "All night, in the shadowy"),
    ("Das weiß Gott, wo", "Lord knows where"),
    ("Wie dunkle Träume", "Like shadows black"),
    ("Und bist du erst", "Wert thou, in sooth"),
    ("An deine schneeweiße", "Upon thy snow-white"),
    ("Es blasen die blauen", "Hussars are blowing"),
    ("Habe auch, in jungen", "I, too, in my youth"),
    ("Bist du wirklich mir", "Dost thou hate me"),
    ("Ach, die Augen sind", "Yes, they are the self-same"),
    ("Selten habt ihr mich", "Ye could not understand"),
    ("Doch die Kastraten", "But the eunuchs"),
    ("Auf den Wällen", "On the walls of Salamanca"),
    ("Neben mir wohnt", "Next to me lives"),
    ("Kaum sahen wir uns", "We scarcely had met"),
    ("Über die Berge steigt", "Lo, on the mountains"),
    ("Zu Halle auf dem Markt", "In Halle, near the market"),
    ("Dämmernd liegt der", "Dusky summer-eve"),
    ("Nacht liegt auf den fremden", "Night enfolds these foreign"),
    ("Der Tod, das ist die kühle", "Death is like the balmy"),
    ('"Sag, wo ist dein', "\"Tell me where's your"),
    ("In dem abendlichen Garten", "In the evening through her garden"),
    ("Ihr Lieder! Ihr meine", "Oh songs of mine"),
    ("Am blassen Meeresstrande", "On the wan shore"),
    ("Die glühend rote Sonne", "The glowing red sun"),
    ("Sternlos und kalt", "Starless and cold"),
    ("Die Sonnenlichter spielten", "The sunbeams played"),
    ("Herangedämmert kam", "Shadowing downward"),
    ("Das Meer hat seine Perlen", "The ocean hath its pearls"),
    ("Es wütet der Sturm", "The tempest is raging"),
    ("Meeresstille! Ihre Strahlen", "Calm at sea!"),
    ("Ich aber lag am Rande", "I however lay"),
    ("Bleib du in deiner", "Remain in thy deep"),
    ("Hoch am Himmel stand", "High in heaven"),
    ("Thalatta! Thalatta", "Thalatta! Thalatta"),
    ("Dumpf liegt auf dem Meer", "Gloomy lowers the tempest"),
    ("Hoffnung und Liebe", "Hope and love!"),
    ("Die schöne Sonne", "The beautiful sun"),
    ("Abendlich blasser", "'Tis nightfall"),
    ("Vollblühender Mond", "Full-blooming moon"),
    ("Am Meer, am wüsten", "By the sea, by the desolate"),
    ("Es kommt ein Vogel", "A bird comes flying"),
    ("Glücklich der Mann", "Happy the man"),
    ("Wie auf dem Felde", "Like the stalks of wheat"),
]

SECTIONS = ("Junge Leiden", "Traumbilder", "Lieder", "Romanzen", "Sonette",
            "Lyrisches Intermezzo", "Die Heimkehr", "Aus der Harzreise",
            "Die Nordsee", "Erster Zyklus", "Zweiter Zyklus")
NUMERAL = re.compile(r"^(?:[IVXLC]+|\d+|l)\.?$")
SMALL_WORDS = {"of", "the", "in", "on", "a", "to", "and"}


def blocks(text: str):
    """The text as blocks (5+ blank lines apart) of stanzas (2+ apart)."""
    block: list[list[str]] = []
    for gap, line in rows(text):
        if gap >= 5 and block:
            yield block
            block = []
        if gap >= 2 or not block:
            block.append([])
        block[-1].append(line)
    if block:
        yield block


def german_poems(text: str) -> list[Poem]:
    # The preface opens with a poem, which Lazarus calls "The Sphinx"; the
    # prose after it is not part of the book's poems.
    start = text.index("Das ist der alte")
    preface = Poem("Vorrede")
    for gap, line in rows(text[start:text.index("Das hätte ich alles sehr gut")]):
        preface.add(line, gap)
    poems = [preface]

    section = series = pending = ""
    for block in blocks(text[text.index("Junge Leiden", start):]):
        if block[0][0].startswith("Ende dieses Projekt"):
            break
        heads: list[str] = []
        while block:
            first = block[0]
            before_number = len(block) > 1 and NUMERAL.match(block[1][0])
            if first[0] == "An eine Sängerin" and len(first) > 1:
                # Title and subtitle are printed as one stanza.
                heads.append(first[0])
                block = [first[1:], *block[1:]]
                break
            if first[0] in SECTIONS:
                section, series, pending = first[0], "", ""
            elif ((len(first) == 1 and not first[0].startswith("("))
                    or before_number):
                heads.append(" ".join(first))
            else:
                break
            block = block[1:]
        numbers = [i for i, h in enumerate(heads) if NUMERAL.match(h)]
        names = [h for h in heads if not NUMERAL.match(h)]
        if not block:
            if names:
                pending = names[-1]    # "Almansor": its parts follow
            continue
        last = heads[numbers[-1]].rstrip(".") if numbers else ""
        if not heads or (last.isdigit() and int(last) > 1):
            poem = poems[-1]
            if last:
                poem.label(last)
        else:
            if pending:
                title, pending = pending, ""
            elif numbers and heads[numbers[0] + 1:] and names:
                title = names[-1]      # numeral, then the poem's own title
                series = ""
            elif numbers and names:
                series = names[0].split(",")[0]    # a title over a run
                title = f"{series} {last}"
            elif numbers:
                title = f"{series or section} {last}"
            else:
                title, series = names[-1], ""
                if title == "Prolog":
                    title = f"{section}: Prolog"
            # The source misprints Intermezzo XXXVIII as a second XXVIII.
            if any(p.title == title for p in poems) and title.endswith(" XXVIII"):
                title = title[:-len("XXVIII")] + "XXXVIII"
            poem = Poem(title)
            poems.append(poem)
        for stanza in block:
            poem.stanzas.append(stanza)
    return poems


def title_case(caps: str) -> str:
    words = caps.lower().split()
    return " ".join(w if i and w in SMALL_WORDS else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def english_poems(text: str) -> list[Poem]:
    start = text.rindex("SONNETS TO MY MOTHER")
    text = re.sub(r"\[[^\[\]]*\]", "", text[start:])
    poems: list[Poem] = []
    pending = ""
    for block in blocks(text):
        if block[0][0].startswith("End of"):
            break
        heads: list[str] = []
        while block and len(block[0]) == 1:
            line = block[0][0].strip("_ ")
            # "TANNHAeUSER" is the one capital title with a lower-case letter.
            bare = re.sub(r"_.*?_", "", line).replace("Ae", "AE")
            if not (NUMERAL.match(line) or (bare == bare.upper()
                                            and any(c.isalpha() for c in bare))):
                break
            heads.append(line)
            block = block[1:]
        names = [re.sub(r"^[IVXLC]+\.\s*", "", h).rstrip(".") for h in heads
                 if not NUMERAL.match(h)]
        if names:
            pending = title_case(names[-1])
        if not block:
            continue
        # A title often stands in a block of its own, above its poem.
        if heads or pending or not poems:
            poems.append(Poem(pending))
            pending = ""
        for stanza in block:
            poems[-1].stanzas.append([ln.replace("_", "") for ln in stanza])
    return poems


def chapter_title(german: Poem, english: Poem | None) -> str:
    # "Song" and a section's own heading say nothing the German does not.
    other = english.title if english else ""
    if other in ("", "Song") or key(other) == key(german.title):
        return german.title
    if german.title.startswith(("Die Heimkehr", "Lyrisches", "Sonett", "An ")):
        return german.title
    return f"{german.title} / {other}"


def main():
    load = lambda gid: fetch.strip_gutenberg_boilerplate(fetch.fetch_gutenberg(gid))
    german = german_poems(load(GERMAN_ID))
    english = english_poems(load(ENGLISH_ID))

    matched: dict[int, Poem] = {}
    used: set[int] = set()
    for de_line, en_line in PAIRS:
        g, e = find(german, de_line), find(english, en_line)
        if g in matched or e in used:
            sys.exit(f"{de_line!r} / {en_line!r}: a poem is paired twice")
        matched[g] = english[e]
        used.add(e)

    chapters = []
    for i, poem in enumerate(german):
        other = matched.get(i)
        # The first line stands alone: the renderer sets a chapter's first
        # passage in the book's display face, which a whole stanza swamps.
        first, *rest = poem.stanzas
        sections = [{"paired": True, "src": "\n".join(st), "tgt": ""}
                    for st in (first[:1], first[1:], *rest) if st]
        if other:
            sections += [{"paired": True, "src": "", "tgt": "\n".join(st)}
                         for st in other.stanzas]
        chapters.append({"title": chapter_title(poem, other), "sections": sections})
    OUT.write_text(json.dumps({"chapters": chapters}, ensure_ascii=False, indent=1),
                   encoding="utf-8")

    sys.stdout.reconfigure(encoding="utf-8")
    print(f"wrote {OUT.name}: {len(german)} German poems, "
          f"{len(matched)} with Lazarus's English")
    for i, other in sorted(matched.items()):
        a, b = len(german[i].verse), len(other.verse)
        if a != b:
            print(f"  lines differ: {german[i].title} (German {a}, English {b}) "
                  f"{german[i].verse[0][:30]} / {other.verse[0][:30]}")


if __name__ == "__main__":
    main()
