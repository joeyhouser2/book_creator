"""Optional text cleanup applied to segments before alignment.

Some public-domain translations prepend an inline section/chapter marker to a
sentence — e.g. the McDevitte Caesar has "I.--All Gaul...", "XLIX.--Perceiving...".
These appear on only one side, so they add noise to the parallel text. We strip
them with a deliberately strict pattern (numeral + period + dash) so ordinary
prose — a sentence that merely starts with "I" or an em-dash — is left alone.
"""

from __future__ import annotations

import re

# A leading section marker: roman/arabic numeral, a period, then a dash run.
# The required period after the numeral keeps this from matching "I — ...".
_SECTION_MARKER = re.compile(r"^\s*(?:[IVXLCDM]{1,7}|\d{1,3})\.\s*(?:--|—|–)\s*")

# Obvious transcription/boilerplate lines that can leak past range selection.
_JUNK = re.compile(r"^\s*(produced by|transcribed|prepared by|end of\b|\*\*\*)", re.I)


# Gutenberg marks italics _like this_. A pair can be split between two
# segments, so each underscore is judged alone: one that touches a word.
_ITALIC = re.compile(r"(?<![\w_])_(?=[^\s_])|(?<=[^\s_])_(?![\w_])")

# What to print instead of a character the book's face has no glyph for. Empty
# means drop it: these are specks and combining marks left by a scan.
_SUBSTITUTES = {
    "∙": "·",                             # bullet operator -> middle dot
    "〈": "‹", "〉": "›",         # editors' angle brackets
    "⟨": "‹", "⟩": "›",
    "ﬀ": "ff", "ﬄ": "ffl", "⅜": "3/8",
    "е": "e", "о": "o", "р": "r",    # Cyrillic from a translator
    "л": "l", "д": "d",
    "ṭ": "t", "ố": "o",
    "̄": "", "̱": "", "ƍ": "", "腻": "",
    "■": "", "▪": "", "►": "", "♦": "", "✠": "",
}


def printable(text: str, has_glyph) -> str:
    """`text` with nothing in it that would print as an empty box.

    A character the face has is left alone; one it lacks is replaced from the
    table, and a stray control code is removed. Anything else is kept, so that
    a new gap shows up on the page instead of vanishing from it.
    """
    out = []
    for ch in text:
        if ch < " " and ch not in "\n\t":
            continue
        if ch.isspace() or has_glyph(ch):
            out.append(ch)
        else:
            out.append(_SUBSTITUTES.get(ch, ch))
    return "".join(out)


def clean_segment(text: str) -> str:
    text = _ITALIC.sub("", text)
    return _SECTION_MARKER.sub("", text, count=1).strip()


def clean_segments(segments: list[str]) -> list[str]:
    out = []
    for s in segments:
        if _JUNK.match(s):
            continue
        cleaned = clean_segment(s)
        if cleaned:
            out.append(cleaned)
    return out
