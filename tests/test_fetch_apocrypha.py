import fetch_apocrypha as fa


def test_wikitext_headings_notes_and_footnotes():
    text = ("<noinclude>{{rvh|2|HEAD|HEAD}}</noinclude>{{xl|{{c|GOSPEL OF BARTHOLOMEW}}}}\n\n"
            "{{sc|Jerome}} mentions ''Bartholomew''&mdash;and others.<ref>By the "
            "''Rev.'' F. Marsh.</ref>\n\n"
            "{{fine block/s}}A note in small type.\n\nAnd a second.{{fine block/e}}\n\n"
            "{{c|I}}\n\n1 And it came to pass.")
    assert fa.wikitext_blocks(text) == [
        ("head2", "GOSPEL OF BARTHOLOMEW"),
        ("para", "Jerome mentions Bartholomew—and others.*"),
        ("note", "* By the Rev. F. Marsh."),
        ("note", "A note in small type."),
        ("note", "And a second."),
        ("head3", "I"),
        ("para", "1 And it came to pass."),
    ]


def test_page_turn_rejoins_paragraph_past_its_footnote():
    pages = {1: [("para", "filled with scorpions and"), ("note", "* A footnote.")],
             2: [("para", "all evil."), ("para", "Next.")]}
    flat = [b for _, b in fa.join_pages(pages, [1, 2])]
    assert flat == [("para", "filled with scorpions and all evil."),
                    ("note", "* A footnote."), ("para", "Next.")]


def test_page_turn_mends_a_hyphenated_word():
    pages = {1: [("para", "the manu-")], 2: [("para", "scripts agree.")]}
    assert fa.join_pages(pages, [1, 2])[0][1] == ("para", "the manuscripts agree.")
