"""Things the audit of 30 November 2026 found printed that should not have been."""
from book_creator import clean, fetch, render_pdf
from book_creator.model import Bead, Chapter, CopyrightSpec


def test_gutenberg_italic_underscores_are_removed_even_when_split():
    got = clean.clean_segments(["a roof _en colombage_ which bends",
                                "stainless _its", "hue_ and white",
                                "men such as __ others"])
    assert got == ["a roof en colombage which bends", "stainless its",
                   "hue and white", "men such as __ others"]


def test_missing_glyphs_are_replaced_only_when_the_face_lacks_them():
    ascii_only = str.isascii
    assert clean.printable("a〈b〉 suﬄe■\x01", ascii_only) \
        == "a‹b› suffle"
    assert clean.printable("〈x", lambda c: True) == "〈x"


def test_character_appendix_is_cut_but_other_addenda_are_not():
    novel = "The end.\n\nADDENDUM\n\nThe following personages appear elsewhere.\nX"
    assert fetch.strip_character_appendix(novel) == "The end."
    other = "Text.\n\nADDENDUM\n\nA note on the manuscript."
    assert fetch.strip_character_appendix(other) == other


def test_copyright_page_names_the_language_and_no_source_site():
    paras, _tail = render_pdf.copyright_text(
        CopyrightSpec(translator="T"), title="B", author="A", src_lang="pt",
        translation_note="")
    text = " ".join(paras)
    assert "original Portuguese text" in text
    assert "Gutenberg" not in text


def test_title_page_label_says_what_is_printed():
    def book(src, tgt):
        return [Chapter(title="", src_segments=src, tgt_segments=tgt,
                        beads=[Bead(src=src, tgt=tgt)])]
    assert render_pdf.title_label("la", "en", book(["a"], ["b"])) \
        == "Latin–English parallel edition"
    assert render_pdf.title_label("la", "en", book([], ["b"])) == "English edition"
