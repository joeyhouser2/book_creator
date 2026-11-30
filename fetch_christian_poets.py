#!/usr/bin/env python
"""The Christian Latin poets of late antiquity, for Volume III of the set.

In date order:

  Juvencus, Evangeliorum libri IV (c. 330)         Bibliotheca Augustana
  Proba, Cento Vergilianus (c. 360)                Bibliotheca Augustana
  Prudentius, Cathemerinon (c. 400)                Latin and English from
      R. Martin Pope and R. F. Davis, The Hymns of Prudentius (London: Dent, 1905),
      Project Gutenberg #14959
  Prudentius, Peristephanon, Psychomachia          The Latin Library
  Sedulius, Carmen Paschale, two hymns (c. 430)    Bibliotheca Augustana
  Arator, De actibus apostolorum (544)             Bibliotheca Augustana

The Cathemerinon and collated Prudentius and Sedulius passages use published English.
Other passages receive English from the model configured in BookSpec.mt_model.

    python fetch_christian_poets.py     # writes input/prudentius.json, input/biblical_epics.json
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "christian_poets"
OUT_PRUDENTIUS = ROOT / "input" / "prudentius.json"
OUT_EPICS = ROOT / "input" / "biblical_epics.json"

AUG = "https://www.tha.de/~harsch/Chronologia"
LL = "https://www.thelatinlibrary.com/prudentius"
POPE = "https://gutenberg.pglaf.org/1/4/9/5/14959/14959-8.txt"


def get(url: str, name: str) -> str:
    """A page, cached; the Augustana and Latin Library serve Windows-1252."""
    dst = CACHE / name
    if not dst.exists() or dst.stat().st_size == 0:
        CACHE.mkdir(parents=True, exist_ok=True)
        subprocess.run(["curl", "-sL", "-m", "120", "-o", str(dst), url], check=True)
    raw = dst.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def page_lines(src: str) -> list[str]:
    t = re.sub(r"(?is)<br\s*/?>|</p>|</h\d>|</div>", "\n", src)
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")
    return [ln.rstrip() for ln in t.split("\n")]


# --- Bibliotheca Augustana ---------------------------------------------------

# Slips in the Augustana's own OCR of its source edition. Arator reads "fi" as
# "fm" throughout (sine fme, fmibus, fmdebat); no Latin word has "fm".
AUG_TYPOS = {
    "Miserabilis ille par aevum": "Miserabilis ille per aevum",
    "Aedibus in vestiis": "Aedibus in vestris",
    "tales deflevimum actus": "tales deflevimus actus",
    "Cum Iuda commuue tulit": "Cum Iuda commune tulit",
    "digmis tantum poterit cogm)soere lectox": "dignis tantum poterit cognoscere lector",
    "miracula tsmta": "miracula tanta",
    "PoIluta": "Polluta",
    "lngredimur": "Ingredimur",
    "vitampro": "vitam pro",
}


def fix_aug(s: str) -> str:
    for bad, good in AUG_TYPOS.items():
        s = s.replace(bad, good)
    return s.replace("fm", "fin")


def augustana(path: str) -> list[str]:
    """The verse of one Augustana page. Each line of verse is an <h3> (its
    number, every fifth line, an <h6> in the next cell); titles -- the book's,
    Proba's section titles -- are set in <p> and are left out. Proba's
    caesura bars are taken out, and lines the editor brackets as spurious."""
    src = get(f"{AUG}/{path}", path.replace("/", "_"))
    out = []
    for m in re.finditer(r"(?is)<h3[^>]*>(.*?)</h3>", src):
        s = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).replace("\xa0", " ")
        s = re.sub(r"\s*\|\s*", " ", s).replace("�", "")
        s = fix_aug(re.sub(r"\s{2,}", " ", s).strip())
        if not s or s.startswith("[") and s.endswith("]"):
            continue
        # A bracketed passage over several lines (the quatrain on the four
        # evangelists before Juvencus' preface): kept, the brackets dropped.
        out.append(s.replace("[", "").replace("]", "").strip())
    return out


# --- The Latin Library (Prudentius) ------------------------------------------

def latin_library(name: str) -> tuple[str, list[str]]:
    """(title, verse lines) of one Latin Library Prudentius page."""
    lines = [l.strip() for l in page_lines(get(f"{LL}/{name}", name))]
    lines = [l for l in lines if l]
    # The page title ("Prudentius I"), then the poem's title in capitals.
    i = 0
    while i < len(lines) and not (lines[i].isupper() and len(lines[i]) > 12):
        i += 1
    title = lines[i] if i < len(lines) else ""
    body = []
    for l in lines[i + 1:]:
        if l in ("Prudentius", "The Latin Library", "The Classics Page", "Christian Latin"):
            break
        # Peristephanon II 317: the page stops the prefect's question with a
        # full stop after "furcifer", halving the sentence for the translator.
        l = l.replace("Inpune tantas, furcifer.", "Inpune tantas, furcifer,")
        l = l.replace("Zo�llum", "Zoellum")
        l = l.replace("Felix amoeni litotis", "Felix amoeni litoris")
        body.append(re.sub(r"\s+\d+$", "", l))
    return title, body


# --- Pope's Cathemerinon -----------------------------------------------------

def pope() -> list[tuple[str, list[str], str, list[str]]]:
    """(Latin title, Latin lines, English title, English lines) for the
    Preface, the twelve hymns and the Epilogue. The book prints each poem's
    Latin, then Pope's verse translation, under centred capital headings."""
    text = get(POPE, "pope_14959.txt")
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == "PRAEFATIO")
    end = next(i for i, l in enumerate(lines) if l.strip() == "NOTES" and i > start)
    blocks: list[tuple[str, list[str]]] = []
    for l in lines[start:end]:
        s = l.strip()
        if l.startswith(" " * 10) and s and not re.search(r"[a-z]", s) and len(s) > 4:
            blocks.append((s, []))
        elif blocks and s:
            blocks[-1][1].append(re.sub(r"\s{2,}\d+\s*$", "", s))
    out = []
    i = 0
    while i + 1 < len(blocks):
        la_t, la = blocks[i]
        if re.search(r"HYMNUS|PRAEFATIO|EPILOGUS", la_t):
            en_t, en = blocks[i + 1]
            if re.search(r"HYMNUS|PRAEFATIO|EPILOGUS", en_t):
                raise SystemExit(f"Pope: no English after {la_t!r}")
            # The English epilogue runs into the introduction's last page.
            out.append((la_t, la, en_t, en))
            i += 2
        else:
            i += 1
    return out


LACUNA = re.compile(r"^[*\s]+$")


def cathemerinon_pairs(la: list[str], en: list[str], name: str) -> list[dict]:
    """One hymn's Latin and English, paired by their known correspondence.

    Pope translates line for line, so English line n renders Latin line n:
    each Latin sentence is paired with exactly its lines, rather than letting
    the aligner guess where a rhymed stanza that runs a clause over ends.
    Davis renders Hymn VII's five-line stanzas in six lines each, so there
    each Latin stanza takes six English lines. A row of asterisks (a lacuna,
    marked in both) is its own pair, and the runs between are paired apart."""
    from book_creator import segment

    def runs(lines):
        out, cur = [], []
        for l in lines:
            if LACUNA.match(l):
                out += [cur, [l]]
                cur = []
            else:
                cur.append(l)
        return out + [cur]

    rl, re_ = runs(la), runs(en)
    if len(rl) != len(re_):
        print(f"  {name}: lacunae do not match -- aligned by sentence")
        return [{"verse": True, "tgt_verse": True, "src": "\n".join(la), "tgt": "\n".join(en)}]
    secs = []
    for a, b in zip(rl, re_):
        if not a and not b:
            continue
        if len(a) == len(b):
            k = 0
            for g in segment.sentence_groups(a):
                secs.append({"verse": True, "tgt_verse": True, "src": "\n".join(g),
                             "tgt": "\n".join(b[k:k + len(g)])})
                k += len(g)
        elif len(a) % 5 == 0 and len(b) == len(a) // 5 * 6:
            for j in range(len(a) // 5):
                secs.append({"verse": True, "tgt_verse": True, "src": "\n".join(a[5 * j:5 * j + 5]),
                             "tgt": "\n".join(b[6 * j:6 * j + 6])})
        else:
            print(f"  {name}: {len(a)} Latin lines, {len(b)} English -- aligned by sentence")
            secs.append({"verse": True, "tgt_verse": True, "src": "\n".join(a), "tgt": "\n".join(b)})
    return secs


SMALL = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "the", "to", "with",
         "et", "ad", "de", "in", "post", "ante", "omnis"}


def title_case(s: str) -> str:
    out = []
    for i, w in enumerate(s.lower().rstrip(".").split()):
        if re.fullmatch(r"[ivxl]+\.?", w):
            out.append(w.upper())
        elif i and w in SMALL:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


# --- assembling ----------------------------------------------------------------

PERISTEPHANON = [
    "In Honour of the Martyrs Emeterius and Chelidonius of Calahorra",
    "The Passion of the Blessed Martyr Laurence",
    "The Passion of the Blessed Virgin Eulalia",
    "The Eighteen Martyrs of Saragossa",
    "The Passion of the Martyr Vincent",
    "The Blessed Martyrs Fructuosus, Bishop of Tarragona, and his Deacons Augurius and Eulogius",
    "Quirinus, Bishop and Martyr of Siscia",
    "On a Baptistery Built where Martyrs Suffered at Calahorra",
    "The Passion of Cassian of Forum Cornelii",
    "Romanus the Martyr against the Pagans",
    "To Bishop Valerian, on the Passion of the Martyr Hippolytus",
    "The Passion of the Apostles Peter and Paul",
    "The Passion of Cyprian",
    "The Passion of Agnes",
]
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV"]


def mt_chapter(title: str, la_head: str, en_head: str, lines: list[str]) -> dict:
    return {"title": title, "translate": True, "sections": [
        {"heading": True, "src": la_head, "tgt": en_head},
        {"verse": True, "src": "\n".join(lines)}]}


def apply_published_verse(chapter: dict, filename: str, hymn: int) -> None:
    """Insert collated verse while preserving every line of the Latin edition."""
    path = ROOT / "input" / filename
    pairs = json.loads(path.read_text(encoding="utf-8"))[str(hymn)]
    heading, body = chapter["sections"]
    lines = body["src"].splitlines()
    sections = [heading]
    cursor = 0
    for pair in pairs:
        start, end = pair["first"] - 1, pair["last"]
        if (not cursor <= start < end <= len(lines)
                or lines[start] != pair["opening"] or lines[end - 1] != pair["closing"]):
            raise ValueError(f"Latin text changed in {chapter['title']}, line {start + 1}")
        if cursor < start:
            sections.append(dict(verse=True, src="\n".join(lines[cursor:start])))
        sections.append(dict(verse=True, tgt_verse=True, paired=True,
                             src="\n".join(lines[start:end]), tgt=pair["english"]))
        cursor = end
    if cursor < len(lines):
        sections.append(dict(verse=True, src="\n".join(lines[cursor:])))
    if all(section.get("tgt") for section in sections):
        chapter.pop("translate", None)
    chapter["sections"] = sections


def build() -> dict:
    ch: list[dict] = []

    # Juvencus
    pre = augustana("Lspost04/Iuvencus/iuv_evap.html")
    ch.append(mt_chapter("Juvencus, The Four Books of the Gospels: Preface",
                         "Iuvencus, Evangeliorum Libri IV. Praefatio",
                         "Juvencus, The Gospels. Preface", pre))
    for n, word in enumerate(["First", "Second", "Third", "Fourth"], 1):
        ch.append(mt_chapter(f"Juvencus, The Gospels: Book {ROMAN[n - 1]}",
                             f"Liber {ROMAN[n - 1]}", f"The {word} Book",
                             augustana(f"Lspost04/Iuvencus/iuv_eva{n}.html")))

    # Proba
    proba = sum((augustana(f"Lspost04/Proba/pro_cen{p}.html") for p in ("p", "1", "2")), [])
    ch.append(mt_chapter("Proba, The Virgilian Cento", "Proba, Cento Vergilianus de Laudibus Christi",
                         "Proba, A Cento of Virgil in Praise of Christ", proba))

    # Prudentius: the Cathemerinon, with Pope's verse translation
    for la_t, la, en_t, en in pope():
        la_h, en_h = title_case(la_t), title_case(en_t)
        # The Temple Classics colophon follows the English epilogue.
        cut = next((i for i, l in enumerate(en) if l.startswith("_This edition of the_")), None)
        en = en[:cut] if cut is not None else en
        head = {"heading": True, "src": f"Cathemerinon. {la_h}",
                "tgt": f"Hymns for Every Day. {en_h}"}
        ch.append({"title": f"Prudentius, Cathemerinon: {en_h}",
                   "sections": [head] + cathemerinon_pairs(la, en, en_h)})

    # Thackeray (1890), collated from katholikon.org/prudentius/crowns-of-martyrdom.
    for n in range(1, 15):
        la_t, body = latin_library(f"prud{n}.shtml")
        ch.append(mt_chapter(f"Prudentius, Peristephanon {ROMAN[n - 1]}: {PERISTEPHANON[n - 1]}",
                             f"Peristephanon {ROMAN[n - 1]}. {title_case(la_t)}",
                             f"The Crowns of the Martyrs {ROMAN[n - 1]}. {PERISTEPHANON[n - 1]}",
                             body))
        if n in (3, 12):
            apply_published_verse(ch[-1], "prudentius-thackeray.json", n)
    _, psy = latin_library("prud.psycho.shtml")
    ch.append(mt_chapter("Prudentius, Psychomachia: The Battle for the Soul", "Psychomachia",
                         "The Battle for the Soul", psy))

    # Sedulius
    ch.append(mt_chapter("Sedulius, The Easter Song: Preface", "Sedulius, Carmen Paschale. Praefatio",
                         "Sedulius, The Easter Song. Preface",
                         augustana("Lspost05/Sedulius/sed_carp.html")))
    for n, word in enumerate(["First", "Second", "Third", "Fourth", "Fifth"], 1):
        ch.append(mt_chapter(f"Sedulius, The Easter Song: Book {ROMAN[n - 1]}",
                             f"Liber {ROMAN[n - 1]}", f"The {word} Book",
                             augustana(f"Lspost05/Sedulius/sed_car{n}.html")))
    ch.append(mt_chapter("Sedulius, Hymn I", "Hymnus I", "Hymn I",
                         augustana("Lspost05/Sedulius/sed_hym1.html")))
    ch.append(mt_chapter("Sedulius, Hymn II: A solis ortus cardine",
                         "Hymnus II. A solis ortus cardine",
                         "Hymn II. From the Sun's Rising", augustana("Lspost05/Sedulius/sed_hym2.html")))
    # Neale, Hymnal Noted (1852), opening seven stanzas, before the added doxology.
    apply_published_verse(ch[-1], "sedulius-neale.json", 2)

    # Arator
    ch.append(mt_chapter("Arator, The Acts of the Apostles: To Pope Vigilius",
                         "Arator, De Actibus Apostolorum. Ad Vigilium",
                         "Arator, The Acts of the Apostles. To Pope Vigilius",
                         augustana("Lspost06/Arator/ara_apoe.html")))
    for n, word in enumerate(["First", "Second"], 1):
        ch.append(mt_chapter(f"Arator, The Acts of the Apostles: Book {ROMAN[n - 1]}",
                             f"Liber {ROMAN[n - 1]}", f"The {word} Book",
                             augustana(f"Lspost06/Arator/ara_apo{n}.html")))
    return {"chapters": ch}


def main() -> int:
    """All of it is ~910 pages, past KDP's 828, so it goes out as two books:
    Prudentius alone, and the biblical epics of the other four."""
    chapters = build()["chapters"]
    prud = [dict(c, title=c["title"].removeprefix("Prudentius, ")) for c in chapters
            if c["title"].startswith("Prudentius")]
    epic = [c for c in chapters if not c["title"].startswith("Prudentius")]
    for out, chs in ((OUT_PRUDENTIUS, prud), (OUT_EPICS, epic)):
        out.write_text(json.dumps({"chapters": chs}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        for c in chs:
            n = sum(len(s["src"].split("\n")) for s in c["sections"] if not s.get("heading"))
            m = sum(len(s.get("tgt", "").split("\n")) for s in c["sections"]
                    if not s.get("heading") and s.get("tgt"))
            print(f"{n:5d} {m:5d}  {c['title']}")
        print(f"{len(chs)} chapters -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
