# Audit of the catalogued books

30 November 2026. 85 books, read from the files in `output/`.

## What was checked

Automatically, for every book with text (the two facsimiles got file checks
only): page limits, cover size, embedded fonts, margins, characters the font
cannot draw, leftover markup, web or scan junk, repeated and untranslated
machine English, whether each passage of translation matches its original
(a language-similarity model), and the copyright page.

**This is not a proofread.** Wrong words, ordinary scan typos and mistakes in
machine translation that still read as English will not show up. A book with no
finding below has passed these checks and no more. I read samples to confirm the
serious findings; the counts come from the automatic checks. Copyright status
was not re-checked. Another job was rebuilding the Sidonius, Prudentius and
biblical epic volumes while this ran.

## Fixed since the first run (30 November, evening)

- Project Gutenberg credit and language codes removed from title and copyright
  pages.
- Characters that printed as boxes replaced or removed.
- Stray underscores removed from Parzival, both Balzac novels, both Lusiads and
  the two Old English battle books. La Légende still has them, in the editor's
  notes that need removing anyway.
- The character list is gone from the end of Le Père Goriot and Eugénie
  Grandet, and their endings pair correctly.
- All narrow covers widened to the current spine rule.

The files as they were are in `output/_before_quick_fixes/`.

A local-model audit now reads the books passage by passage; see
[its report](output/audit/REPORT.md).

## 1. Do not publish: the content is broken

| Book | What is wrong |
|---|---|
| Cantar de Mio Cid | The Spanish canto headings sit 140 and 177 lines later than the places where the second and third cantos begin, so the English faces the wrong Spanish. The Spanish also carries scan junk and editor's apparatus. |
| Anglorum Praelia | Long runs of the Latin are unreadable scan output. The Latin matches its English barely better than a random passage does. 136 English passages read "UUhat", "UUhose" and the like for W. |
| De modo usurarum liber | Words repeat in loops and the passages read are nonsense. The whole book is set in a font that is not embedded. |
| La Légende des siècles (both editions) | An editor's English introduction and notes run from about page 317 to the end of the dual edition, printed twice. Find out who wrote them: they may not be public domain. |
| Greek Epigrams | 27 of 86 English passages are transliterated or garbled Greek. |
| Parzival | 1,253 pages, over KDP's 828. It needs splitting. |

**25 books are under KDP's 24-page paperback minimum.** Bind them into
collections or offer them as ebooks only.

## 2. Fix before publishing

- **Le Père Goriot:** near the end of the ball scene a few passages of English
  still run out of step with the French, and picture captions
  ("[Illustration: VAUTRIN...") are printed in the text.
- **Sidonius:** the web page's own text ("This text was transcribed by Roger
  Pearse", "The Latin Library") is still printed, on about 10 pages.
- **Ausonius:** footnotes and page numbers inside the English; stretches of the
  *Moselle* and the *Thanksgiving* out of step with the Latin.
- **Machine-translated Latin:** repeated-word loops and "[not translated]" gaps.

  | Book | Loops | Untranslated markers |
  |---|---:|---:|
  | africa | 8 | 0 |
  | urania | 6 | 4 |
  | hesperis | 4 | 2 |
  | parthenopeus | 4 | 1 |
  | argonauticon | 2 | 2 |
  | der-letzte-ritter | 0 | 4 |
  | der-letzte-ritter-and-the-murtenlied | 0 | 4 |
  | meleagris | 2 | 0 |
  | de-hortis-hesperidum | 0 | 1 |
  | astronomicon | 0 | 1 |
  | dedicatory-poem-to-the-lutherus | 1 | 0 |
- **Rhodoman (Greek):** machine English is weak. In a sample, "resembling the
  son of Neleus" became "resembling the night of Neleus".
- **Kudrun:** visible scan errors throughout the German (the copyright page says
  it is not proofread).
- **Fonts not embedded** (KDP requires it): De modo usurarum (everything) and
  Anabasis (page numbers).
- **Apocryphal New Testament:** `<sup>` tags printed literally.
- **No print cover:** Anabasis and both Marlborough facsimiles. No EPUB: the
  facsimiles and the Fraktur Theuerdank.

## Every book

"Passed" means none of the checks above found a problem.

| Book | Pages | Verdict | Details |
|---|---:|---|---|
| anglorum-praelia | 235 | **Do not publish** | Latin badly garbled |
| cantar-de-mio-cid | 231 | **Do not publish** | Spanish faces the wrong English |
| de-modo-usurarum-liber | 822 | **Do not publish** | machine English collapses; font not embedded |
| greek-epigrams | 32 | **Do not publish** | much of the English is not English |
| la-legende-des-siecles | 411 | **Do not publish** | English notes printed twice |
| la-legende-des-siecles-en | 257 | **Do not publish** | editor's notes in the text |
| parzival | 1253 | **Do not publish** | too long to print |
| aspastikon | 13 | Too short for paperback | under 24 pages |
| bioporikon | 18 | Too short for paperback | under 24 pages |
| congratulatory-poem-for-joachim-westphal | 6 | Too short for paperback | under 24 pages |
| consolation-for-david-chytraeus | 11 | Too short for paperback | under 24 pages |
| dedicatory-poem-to-dio-s-trojan-oration | 8 | Too short for paperback | under 24 pages |
| dedicatory-preface-to-quintus-of-smyrna | 17 | Too short for paperback | under 24 pages |
| dorian-lament-for-luther | 23 | Too short for paperback | under 24 pages |
| elegy-to-rhodoman-and-michael-neander | 7 | Too short for paperback | under 24 pages |
| epitaph-for-a-schwerin-court-preacher | 5 | Too short for paperback | under 24 pages |
| friendship-poem-to-thomas-mauer | 12 | Too short for paperback | under 24 pages |
| letter-poem-from-matthaeus-gothus-to-rhodoman | 7 | Too short for paperback | under 24 pages |
| letter-poem-to-christoph-frey | 5 | Too short for paperback | under 24 pages |
| letter-poem-to-martin-crusius-1581 | 10 | Too short for paperback | under 24 pages |
| letter-poem-to-martin-crusius-1582 | 6 | Too short for paperback | under 24 pages |
| ode-to-plato | 15 | Too short for paperback | under 24 pages |
| periochae-to-the-last-three-books-of-quintus | 11 | Too short for paperback | under 24 pages |
| poem-for-crusius-turcograecia | 5 | Too short for paperback | under 24 pages |
| poem-for-moller-s-sermons-on-isaiah | 6 | Too short for paperback | under 24 pages |
| poem-for-reiner-reineccius | 7 | Too short for paperback | under 24 pages |
| the-battle-of-maldon | 23 | Too short for paperback | under 24 pages |
| the-battle-of-murten | 12 | Too short for paperback | under 24 pages |
| thomas-mauer-s-reply-to-rhodoman | 11 | Too short for paperback | under 24 pages |
| two-epicedia-for-hermann-carstens | 7 | Too short for paperback | under 24 pages |
| two-occasional-poems | 11 | Too short for paperback | under 24 pages |
| two-poems-for-koch-s-jonah-paraphrase | 15 | Too short for paperback | under 24 pages |
| africa | 386 | Fix first | 8 loops |
| anabasis | 537 | Fix first | font not embedded; no print cover |
| apocryphal-new-testament | 788 | Fix first | literal <sup> tags |
| argonauticon | 125 | Fix first | 2 loops, 2 untranslated |
| astronomicon | 79 | Fix first | 1 untranslated |
| ausonius-works | 538 | Fix first | footnotes in text; some English out of step |
| de-hortis-hesperidum | 59 | Fix first | 1 untranslated |
| dedicatory-poem-to-the-lutherus | 31 | Fix first | 1 loops |
| der-letzte-ritter | 415 | Fix first | 4 untranslated |
| der-letzte-ritter-and-the-murtenlied | 433 | Fix first | 4 untranslated |
| hesperis | 424 | Fix first | 4 loops, 2 untranslated |
| kudrun | 501 | Fix first | scan errors in the German |
| le-p-re-goriot | 753 | Fix first | a stretch of English out of step; picture captions printed |
| meleagris | 145 | Fix first | 2 loops |
| parthenopeus | 85 | Fix first | 4 loops, 1 untranslated |
| sidonius-letters-and-poems | 704 | Fix first | web page text printed |
| urania | 294 | Fix first | 6 loops, 4 untranslated |
| warsofmarlboroug01tayl-facsimile | 494 | Fix first | no print cover |
| warsofmarlboroug02tayl-facsimile | 570 | Fix first | no print cover |
| arion | 77 | Passed |  |
| buch-der-lieder | 419 | Passed |  |
| de-bello-gildonico | 39 | Passed |  |
| de-bello-gothico | 47 | Passed |  |
| de-consulatu-stilichonis | 89 | Passed |  |
| der-messias | 773 | Passed |  |
| eug-nie-grandet | 495 | Passed |  |
| gerusalemme-liberata-en | 430 | Passed |  |
| gerusalemme-liberata-volume-1 | 415 | Passed |  |
| gerusalemme-liberata-volume-2 | 426 | Passed |  |
| historia-ecclesiae | 44 | Passed |  |
| hymnus-scholasticus | 44 | Passed |  |
| ilfelda-hercynica | 30 | Passed |  |
| ilias-parva-part-i | 69 | Passed |  |
| ilias-parva-part-ii | 46 | Passed |  |
| in-eutropium | 83 | Passed |  |
| in-rufinum | 69 | Passed |  |
| iter-lipsicum | 24 | Passed |  |
| la-araucana-part-one | 409 | Passed |  |
| la-araucana-parts-two-and-three | 580 | Passed |  |
| la-franciade | 444 | Passed |  |
| la-henriade | 311 | Passed |  |
| latin-biblical-epics | 506 | Passed |  |
| les-fleurs-du-mal | 273 | Passed |  |
| life-of-the-black-prince | 215 | Passed |  |
| lutherus | 135 | Passed |  |
| mireio | 342 | Passed |  |
| os-lusiadas | 481 | Passed |  |
| os-lusiadas-en | 249 | Passed |  |
| prudentius-poems | 405 | Passed |  |
| the-battles-of-brunanburh-and-maldon | 34 | Passed |  |
| theologia-christiana | 108 | Passed |  |
| theuerdank | 694 | Passed |  |
| theuerdank-fraktur | 686 | Passed |  |
