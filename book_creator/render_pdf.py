"""Render aligned beads to a KDP print-ready interior PDF using ReportLab."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.platypus import TableStyle
from reportlab.lib.styles import ParagraphStyle

from . import clean, decorations, fonts
from .model import Bead, Chapter, CopyrightSpec, DecorSpec, FontSpec

_LANG_NAMES = {
    "la": "Latin", "fr": "French", "grc": "Ancient Greek", "el": "Greek",
    "de": "German", "it": "Italian", "es": "Spanish", "en": "English",
    "xno": "Anglo-Norman", "lat": "Latin", "pt": "Portuguese",
    "ang": "Old English", "enm": "Middle English", "gmh": "Middle High German",
    "oc": "Provençal", "gsw": "Alemannic German", "fro": "Old French",
    "nl": "Dutch",
}


def _lang_name(code: str) -> str:
    return _LANG_NAMES.get(code, code.upper())


def title_label(src_lang: str, tgt_lang: str, chapters: list[Chapter]) -> str:
    """The title page's line under the author, naming what is actually printed."""
    beads = [b for ch in chapters for b in ch.beads]
    has_src = any(b.src_text.strip() for b in beads)
    has_tgt = any(b.tgt_text.strip() for b in beads)
    if has_tgt and not has_src:
        return f"{_lang_name(tgt_lang)} edition"
    if has_src and not has_tgt:
        return f"{_lang_name(src_lang)} edition"
    return f"{_lang_name(src_lang)}–{_lang_name(tgt_lang)} parallel edition"


def _make_printable(chapters: list[Chapter], font: tuple[str, str, str]) -> None:
    """Swap or drop characters the book's face would print as an empty box."""
    regular, italic = font[0], font[1]
    for ch in chapters:
        for b in ch.beads:
            for side, face in ((b.src, regular), (b.tgt, italic)):
                if not isinstance(side, list):
                    continue
                side[:] = [clean.printable(s, lambda c: fonts.has_glyph(face, c))
                           for s in side]


class _BodyStart(Flowable):
    """Zero-size sentinel marking where the body begins, so the document can tell
    front matter (unnumbered, undecorated) from body pages."""

    def wrap(self, *_):
        return (0, 0)

    def draw(self):
        pass


def _register_font(spec: FontSpec | None) -> tuple[str, str, str]:
    """Register the requested font via the dynamic fonts registry.

    Returns (regular, italic, bold) registered font names; falls back to the
    built-in Times family (no Greek coverage) when fonts/ is empty.
    """
    spec = spec or FontSpec()
    overrides = {"regular": spec.regular, "italic": spec.italic, "bold": spec.bold}
    return fonts.register(spec.family, overrides)


def _gutter_for_page_count(pages: int) -> float:
    """KDP minimum inside (gutter) margin grows with page count."""
    if pages <= 150:
        return 0.375 * inch
    if pages <= 300:
        return 0.5 * inch
    if pages <= 500:
        return 0.625 * inch
    if pages <= 700:
        return 0.75 * inch
    return 0.875 * inch


class _BookDoc(BaseDocTemplate):
    """Two mirrored page templates (recto/verso) for correct gutter placement."""

    def __init__(self, filename, trim, gutter, title, decor: DecorSpec,
                 page_font: str = "Times-Roman", **kw):
        w, h = trim[0] * inch, trim[1] * inch
        self.book_title = title
        # The book's own embedded font, for page numbers and as the canvas's
        # opening font. KDP rejects an interior with any unembedded font, and
        # ReportLab otherwise writes Helvetica into every page as its default
        # and drew the folios in Times-Roman -- neither embedded, in every
        # book this tool has made.
        self._page_font = page_font
        kw.setdefault("initialFontName", page_font)
        kw.setdefault("title", title)    # else the PDF is titled "(anonymous)"
        self.decor = decor or DecorSpec()
        # First body page. Pages before it (title, copyright, contents) get no
        # margin art and no page number. Set by afterFlowable (or directly when
        # there's no TOC and a single build pass is used).
        self._body_start_page: int | None = None
        super().__init__(filename, pagesize=(w, h), **kw)

        outside = 0.5 * inch
        top = 0.6 * inch
        bottom = 0.6 * inch

        # Margin art is drawn *outside* the text block, so the block has to
        # give up the space it needs. Reserving it here — rather than letting
        # both be sized independently and hoping they miss — is what keeps the
        # text inside its border: any style can be added or widened and the
        # text simply moves in to accommodate it.
        # Clamped by the page, not just requested by the style — and the same
        # figure is handed to the renderer below, so the art is sized from the
        # room that actually exists rather than the room it asked for.
        inset = decorations.reserved_band(
            self.decor.margin, self.decor.corner_image, outside, top)
        gutter += inset
        outside += inset
        top += inset
        bottom += inset

        text_w = w - gutter - outside
        text_h = h - top - bottom
        self._page_w = w
        self._outside = outside
        # Text-block edges for each side, consumed by the margin renderer.
        self._geom_recto = {"left": gutter, "right": w - outside,
                            "top": h - top, "bottom": bottom,
                            "page_w": w, "outside": outside, "band": inset}
        self._geom_verso = {"left": outside, "right": w - gutter,
                            "top": h - top, "bottom": bottom,
                            "page_w": w, "outside": outside, "band": inset}

        # Recto (odd / right-hand): gutter on the LEFT.
        recto = Frame(gutter, bottom, text_w, text_h, id="recto")
        # Verso (even / left-hand): gutter on the RIGHT.
        verso = Frame(outside, bottom, text_w, text_h, id="verso")

        self.addPageTemplates([
            PageTemplate(id="recto", frames=[recto], onPage=self._furniture),
            PageTemplate(id="verso", frames=[verso], onPage=self._furniture),
        ])

    def handle_pageBegin(self):
        """Pick the template from the page number, not from template state.

        These two templates used to chain with `autoNextPageTemplate`, which
        ReportLab advances in handle_pageEnd. Explicit PageBreaks and the extra
        multiBuild passes needed for the table of contents both disturb that
        chain, and it drifted: the text frame ended up alternating every *two*
        pages while the margin art, drawn from `doc.page % 2`, alternated every
        one. Half the book was then printed with the gutter on the wrong side
        and the border ruled straight through the text.

        Deriving the template from the page number instead makes the two
        impossible to disagree: there is only one source of truth for which
        side of the page the gutter is on. `self.page` is incremented inside
        the base implementation, so the page about to be laid out is page + 1.
        """
        self.pageTemplate = self.pageTemplates[0 if (self.page + 1) % 2 else 1]
        super().handle_pageBegin()

    def afterFlowable(self, flowable):
        if isinstance(flowable, _BodyStart):
            self._body_start_page = self.page
        elif isinstance(flowable, Paragraph) and flowable.style.name == "head":
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page))

    def _furniture(self, canvas, doc):
        # Front matter (title, copyright, contents) stays clean and unnumbered.
        bsp = self._body_start_page
        if bsp is None or doc.page < bsp:
            return
        recto = (doc.page % 2 == 1)
        geom = self._geom_recto if recto else self._geom_verso
        decorations.draw_margin(
            canvas, geom, recto, self.decor.margin, self.decor.color,
            self.decor.corner_image,
        )
        canvas.saveState()
        canvas.setFont(self._page_font, 9)
        canvas.drawCentredString(self._page_w / 2.0, 0.35 * inch, str(doc.page))
        canvas.restoreState()


# (original size, original leading, gap after it, translation size,
#  translation leading, gap after the pair, translation indent)
_DENSITY = {
    "normal":  (10.5, 14.0, 2.0, 10.0, 13.5, 8.0, 14),
    "compact": (9.5, 11.5, 1.0, 9.0, 11.0, 4.5, 10),
    "tight":   (9.0, 10.5, 0.5, 8.5, 10.0, 3.0, 8),
}


def _styles(fonts: tuple[str, str, str], first: str, opener_font: str | None = None,
            density: str = "normal"):
    font, italic, bold = fonts
    s_size, s_lead, s_gap, t_size, t_lead, t_gap, t_ind = _DENSITY.get(
        density, _DENSITY["normal"])
    src_color = HexColor("#1a1a1a")
    tgt_color = HexColor("#555555")
    src = ParagraphStyle(
        "src", fontName=font, fontSize=s_size, leading=s_lead, textColor=src_color,
        spaceBefore=0, spaceAfter=s_gap,
    )
    tgt = ParagraphStyle(
        "tgt", fontName=italic, fontSize=t_size, leading=t_lead,
        textColor=tgt_color, leftIndent=t_ind, spaceBefore=0, spaceAfter=t_gap,
    )
    if opener_font:
        src_open = ParagraphStyle(
            "src_open", parent=src, fontName=opener_font, fontSize=15.5,
            leading=20, spaceAfter=6,
        )
        tgt_open = ParagraphStyle(
            "tgt_open", parent=tgt, fontName=opener_font, fontSize=13,
            leading=17,
        )
    else:
        src_open, tgt_open = src, tgt
    head = ParagraphStyle(
        "head", fontName=bold, fontSize=15, leading=20,
        alignment=TA_CENTER, spaceBefore=18, spaceAfter=14,
    )
    title = ParagraphStyle(
        "title", fontName=bold, fontSize=26, leading=32,
        alignment=TA_CENTER, spaceBefore=120, spaceAfter=12,
    )
    sub = ParagraphStyle(
        "sub", fontName=font, fontSize=14, leading=20, alignment=TA_CENTER,
    )
    cr = ParagraphStyle(
        "cr", fontName=font, fontSize=8.5, leading=12.5,
        textColor=HexColor("#333333"), spaceAfter=7,
    )
    toc_head = ParagraphStyle(
        "tochead", fontName=bold, fontSize=16, leading=22,
        alignment=TA_CENTER, spaceBefore=10, spaceAfter=22,
    )
    toc0 = ParagraphStyle(
        "toc0", fontName=font, fontSize=11.5, leading=20,
        # Wrap long titles before they reach the page-number column.
        rightIndent=36,
    )
    music_caption = ParagraphStyle(
        "music_caption", fontName=italic, fontSize=8.5, leading=11,
        textColor=HexColor("#555555"), alignment=TA_CENTER,
        spaceBefore=4, spaceAfter=14,
    )
    rubric = ParagraphStyle(
        "rubric", fontName=italic, fontSize=10.5, leading=14,
        textColor=src_color, alignment=TA_CENTER,
        spaceBefore=10, spaceAfter=8, leftIndent=18, rightIndent=18,
    )
    # A heading given in both languages (a letter's address line, say): the
    # original, then the translation tight under it in the translation's
    # colour, both held with the text that follows.
    rubric_src = ParagraphStyle("rubric_src", parent=rubric, spaceAfter=1,
                                keepWithNext=1)
    rubric_tgt = ParagraphStyle("rubric_tgt", parent=rubric, spaceBefore=0,
                                textColor=tgt.textColor, keepWithNext=1)
    return {"src": src, "tgt": tgt, "src_open": src_open, "tgt_open": tgt_open,
            "head": head, "title": title, "sub": sub,
            "cr": cr, "tochead": toc_head, "toc0": toc0,
            "music_caption": music_caption, "rubric": rubric,
            "rubric_src": rubric_src, "rubric_tgt": rubric_tgt}


def copyright_text(cr: CopyrightSpec, *, title: str, author: str,
                   src_lang: str, translation_note: str) -> tuple[list[str], list[str]]:
    """Copyright-page lines (ReportLab/XHTML markup, e.g. &mdash; / &copy; /
    <i>...</i>, is allowed and NOT escaped further), shared by PDF and EPUB.

    Claims compilation rights only, never the public-domain text itself.
    `cr.rights`, like the auto-generated wording it replaces, is trusted
    publisher-authored markup — not escaped, so it can use entities/<i> the
    same way the generated paragraphs below do. Only genuinely dynamic,
    untrusted fields (title/author/holder/translator names) get `_esc()`.
    Returns (body_paragraphs, tail_lines) — tail is the imprint/ISBN/printed-in block.
    """
    lang = _lang_name(src_lang)
    paras: list[str] = []

    if cr.rights:
        paras.append(cr.rights)
    else:
        holder = cr.holder or cr.publisher
        if holder:
            year = f" {cr.year}" if cr.year else ""
            paras.append(
                f"This parallel edition &mdash; its translation arrangement, "
                f"typography, and design &mdash; copyright &copy;{year} {_esc(holder)}."
            )
        trans = (f" The English translation by {_esc(cr.translator)} is in the "
                 "public domain." if cr.translator
                 else " The English translation is in the public domain.")
        paras.append(
            f"The original {lang} text by {_esc(author)} is in the public domain."
            + trans + " No copyright is claimed on these public-domain texts."
        )
        # No default source: naming Project Gutenberg on a book for sale
        # brings its trademark licence, and a royalty, with it.
        src_line = "Source texts: " + _esc(cr.source) if cr.source else ""
        if translation_note:
            src_line += " Translation: " + _esc(translation_note)
        if src_line:
            paras.append(src_line.strip())

    tail: list[str] = []
    if cr.publisher:
        tail.append(_esc(cr.publisher))
    if cr.isbn:
        tail.append("ISBN " + _esc(cr.isbn))
    tail.append("Printed in the United States of America.")
    return paras, tail


def _copyright_flowables(cr: CopyrightSpec, *, title: str, author: str,
                         src_lang: str, translation_note: str,
                         trim: tuple[float, float], style) -> list:
    """Build the copyright page flowables — see copyright_text() for the wording."""
    paras, tail = copyright_text(cr, title=title, author=author, src_lang=src_lang,
                                 translation_note=translation_note)

    # Sit the block in the lower portion of the page, like a traditional colophon.
    top_pad = max(40, (trim[1] * 72 - 1.2 * 72) - 250)
    flows: list = [Spacer(1, top_pad)]
    for p in paras:
        flows.append(Paragraph(p, style))
    flows.append(Spacer(1, 6))
    for t in tail:
        flows.append(Paragraph(t, style))
    return flows


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# A blackletter's x-height is far smaller than a modern serif's, so at the same
# point size the original reads a size smaller than its translation. Theuerdank
# Fraktur needed about this much to look level with Old Standard.
_ORIGINAL_SCALE = 1.15


def _in_font(text: str, font_name: str | None, size: float | None = None) -> str:
    """`text` escaped and set in `font_name`, except for characters that face
    has no glyph for, which are left to the paragraph's own font.

    A period face is rarely complete -- Theuerdank Fraktur has no ffl ligature
    and no degree sign, both in the OCR'd 1517 text -- and a missing glyph
    prints as a blank box rather than failing, so it has to be caught here."""
    if not font_name:
        return _esc(text)
    out, run, run_in = [], [], True
    open_tag = (f'<font name="{font_name}" size="{size * _ORIGINAL_SCALE:.1f}">'
                if size else f'<font name="{font_name}">')

    def flush():
        if run:
            chunk = _esc("".join(run))
            out.append(f"{open_tag}{chunk}</font>" if run_in else chunk)
            run.clear()

    for ch in text:
        has = ch.isspace() or fonts.has_glyph(font_name, ch)
        if has != run_in:
            flush()
            run_in = has
        run.append(ch)
    flush()
    return "".join(out)


def _music_flowables(image_paths: list[str], caption: str, st, max_width: float,
                     max_height: float = 0.0) -> list:
    """Grand-staff page images (see music.py), scaled to fit the text column,
    each followed by a small attribution caption.

    `max_height` is the room the frame really has: an image taller than its
    frame is a hard ReportLab failure ("too large on page N"), not a clipped
    page, and it took a 427-page build down once the wider gutter shrank the
    frame by a few points."""
    flows: list = []
    for idx, path in enumerate(image_paths):
        try:
            px_w, px_h = ImageReader(path).getSize()
        except Exception:
            continue
        # LilyPond rendered these at 300 dpi.
        pt_w, pt_h = px_w / 300.0 * 72.0, px_h / 300.0 * 72.0
        scale = min(1.0, max_width / pt_w) if pt_w else 1.0
        if max_height and pt_h:
            scale = min(scale, max_height / pt_h)
        img = Image(path, width=pt_w * scale, height=pt_h * scale)
        img.hAlign = "CENTER"
        flows.append(img)
        if idx == len(image_paths) - 1 and caption:
            flows.append(Paragraph(_esc(caption), st["music_caption"]))
        else:
            flows.append(Spacer(1, 4))
    return flows


def _render_once(
    chapters: list[Chapter],
    *,
    out_path: str,
    title: str,
    author: str,
    src_lang: str,
    tgt_lang: str,
    trim: tuple[float, float],
    first: str = "src",
    estimated_pages: int = 200,
    font_spec: FontSpec | None = None,
    decor: DecorSpec | None = None,
    copyright: CopyrightSpec | None = None,
    translation_note: str = "",
    include_toc: bool = True,
    edition_line: str | None = None,
    density: str = "normal",
) -> str:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    decor = decor or DecorSpec()
    copyright = copyright or CopyrightSpec()
    font = _register_font(font_spec)
    _make_printable(chapters, font)
    gutter = _gutter_for_page_count(estimated_pages)
    opener_font = fonts.register(decor.opener_font)[0] if decor.opener_font else None
    st = _styles(font, first, opener_font, density)
    if font_spec and font_spec.original:
        st["original_font"] = fonts.register_exact(font_spec.original)
    text_width = trim[0] * inch - gutter - 0.5 * inch  # matches _BookDoc's text_w

    # A TOC is only meaningful when there are at least two titled divisions.
    titled = [ch for ch in chapters if ch.title]
    want_toc = include_toc and len(titled) >= 2

    doc = _BookDoc(out_path, trim, gutter, title, decor, author=author,
                   page_font=font[0])

    # What a frame really holds, less its 6pt padding and room for the caption.
    frame = doc.pageTemplates[0].frames[0]
    text_width = min(text_width, frame._width - 12)
    music_height = frame._height - 12 - 40

    story = []
    # --- Title page (recto) ---
    story.append(Paragraph(_esc(title), st["title"]))
    story.append(Paragraph(_esc(author), st["sub"]))
    story.append(Spacer(1, 40))
    story.append(Paragraph(
        edition_line or _esc(title_label(src_lang, tgt_lang, chapters)),
        st["sub"],
    ))

    # --- Copyright page (verso) — pages auto-alternate recto/verso ---
    if copyright.enabled:
        story.append(PageBreak())
        story.extend(_copyright_flowables(
            copyright, title=title, author=author, src_lang=src_lang,
            translation_note=translation_note, trim=trim, style=st["cr"],
        ))

    # --- Table of contents ---
    if want_toc:
        story.append(PageBreak())
        story.append(Paragraph("Contents", st["tochead"]))
        toc = TableOfContents()
        toc.dotsMinLevel = 0
        toc.levelStyles = [st["toc0"]]
        # The contents is laid out as a table, and a table sets each cell's
        # font before drawing it -- Helvetica, unless told otherwise -- even
        # when every cell holds a paragraph in the book's own font. That one
        # call put an unembedded Helvetica into every page's resources.
        toc.tableStyle = TableStyle(list(toc.tableStyle.getCommands())
                                    + [("FONT", (0, 0), (-1, -1), font[0])])
        story.append(toc)

    # --- Body begins here ---
    story.append(PageBreak())
    story.append(_BodyStart())
    if not want_toc:
        # Single build pass: the sentinel's afterFlowable fires after this page's
        # furniture, so set the body-start page directly. Title (1) + copyright.
        doc._body_start_page = 2 + (1 if copyright.enabled else 0)

    for ch_idx, ch in enumerate(chapters):
        if ch_idx > 0:
            story.append(PageBreak())
        if ch.title:
            story.append(Paragraph(_esc(ch.title), st["head"]))
        chapter_style = (decorations.pick_random_style(ch_idx)
                        if decor.chapter == "random" else decor.chapter)
        orn = decorations.chapter_ornament(
            chapter_style, decor.color, image=decor.chapter_image,
        )
        if orn is not None and (ch.title or decor.chapter_image):
            story.append(orn)
            story.append(Spacer(1, 8))
        # In a parallel chapter a one-sided bead (a strophe the translator left
        # out) must not sit at the original's 2pt gap from the next pair, or it
        # reads as part of it; a monolingual edition is all one-sided and keeps
        # its own spacing.
        bilingual = any(b.src and b.tgt for b in ch.beads)
        for i, bead in enumerate(ch.beads):
            if i > 0 and decor.bead_separator not in ("", "none", None):
                sep = decorations.chapter_ornament(decor.bead_separator, decor.color)
                if sep is not None:
                    story.append(sep)
            if i == 0 and ch.image:
                # The picture sits under the chapter's first line (its rubric).
                # Not KeepTogether: a first bead that is a whole long sentence
                # does not fit a page with the picture, and the whole group
                # then jumps to the next page, leaving the heading alone.
                held: list = []
                _render_bead(held, bead, st, first, opener=bool(opener_font))
                pic = _chapter_picture(ch.image, text_width * decor.chapter_images_width,
                                       color=decor.chapter_images_color)
                if pic is not None:
                    held += [Spacer(1, 6), pic, Spacer(1, 8)]
                story.extend(held)
                continue
            if bead.image:
                story.extend(_plate_flowables(bead, st, first, text_width,
                                              opener=(i == 0 and opener_font)))
                continue
            _render_bead(story, bead, st, first, opener=(i == 0 and opener_font),
                         alone=bilingual and not (bead.src and bead.tgt))
        if ch.music_images:
            story.append(Spacer(1, 6))
            story.extend(_music_flowables(ch.music_images, ch.music_caption, st,
                                          text_width, music_height))

    if want_toc:
        doc.multiBuild(story)   # extra passes resolve TOC page numbers
    else:
        doc.build(story)
    return out_path, doc.page   # doc.page is the final page count


def render(chapters: list[Chapter], *, estimated_pages: int = 200, **kw):
    """Render, then re-render if the real page count needs a wider gutter.

    The gutter KDP requires depends on the final page count, but the layout
    that produces that count depends on the gutter. The character-count
    estimate is only approximate, so a book that lands just over a bracket
    boundary (La Henriade: estimated under 300, built at 311) is printed with
    the narrower gutter and rejected. Page count only grows as the gutter
    widens, so iterating converges in at most a few passes.
    """
    pages = estimated_pages
    for _ in range(4):
        out, actual = _render_once(chapters, estimated_pages=pages, **kw)
        if _gutter_for_page_count(actual) <= _gutter_for_page_count(pages):
            return out, actual
        pages = actual
    # Never hand back an interior KDP will reject for its gutter.
    raise RuntimeError(
        f"gutter did not settle after 4 passes (last page count {actual}); "
        "the book sits on a KDP page-count boundary")


_PICTURE_CACHE = Path("cache") / "chapter_images"


def _chapter_picture(path: str, width: float, *, color: bool = False):
    """A chapter's illustration as a centred flowable `width` points wide.

    Converted once to greyscale with its contrast stretched (a hand-coloured
    woodcut printed in black and white goes muddy otherwise) and reduced to
    about 450 dpi at the printed size, which keeps 116 of them small.
    """
    from PIL import Image as PILImage, ImageOps

    try:
        src = Path(path)
        px = max(300, int(width / 72.0 * 450))
        # Keyed on the whole path as well as the name: two plates called
        # print-gray.jpg in different folders once shared one cached file.
        import hashlib
        key = hashlib.sha1(str(src.resolve()).encode()).hexdigest()[:8]
        dst = _PICTURE_CACHE / f"{src.stem}-{key}-{'c' if color else 'g'}{px}.jpg"
        if not dst.exists():
            _PICTURE_CACHE.mkdir(parents=True, exist_ok=True)
            im = PILImage.open(src)
            im = im.convert("RGB" if color else "L")
            if not color:
                im = ImageOps.autocontrast(im, cutoff=1)
            if im.width > px:
                im = im.resize((px, round(im.height * px / im.width)), PILImage.LANCZOS)
            im.save(dst, quality=88)
        w, h = ImageReader(str(dst)).getSize()
    except Exception:
        return None
    img = Image(str(dst), width=width, height=width * h / w)
    img.hAlign = "CENTER"
    return img


def _plate_flowables(bead: Bead, st, first: str, text_width: float,
                     opener: bool = False) -> list:
    """A bead followed by its plate, kept on one page.

    The plate is the bead's own: a rubric with a picture under it must not be
    left alone at the foot of a page with the picture on the next. A bead with
    no text (a tailpiece) is just the picture and its caption.
    """
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepTogether

    held: list = []
    _render_bead(held, bead, st, first, opener=opener)
    pic = _chapter_picture(bead.image, text_width * bead.image_width)
    if pic is None:
        return held
    held += [Spacer(1, 6), pic]
    if bead.image_caption:
        cap = ParagraphStyle("plate_caption", parent=st["rubric"], fontSize=8.5,
                             leading=11, spaceBefore=3, spaceAfter=0)
        held.append(Paragraph(_esc(bead.image_caption), cap))
    held.append(Spacer(1, 8))
    return [KeepTogether(held)]


def _render_bead(story, bead: Bead, st, first: str, opener: bool = False,
                 alone: bool = False):
    # The original's own face wins over the opener's display face: a period
    # type is the point of setting it, and the translation keeps the opener.
    orig_font = st.get("original_font")
    if bead.heading:
        if not bead.tgt_text:
            story.append(Paragraph(_in_font(bead.src_text, orig_font,
                                            st["rubric"].fontSize), st["rubric"]))
            return
        orig, trans = bead.src_text, bead.tgt_text
        if first == "tgt":
            orig, trans = trans, orig
        if orig:
            story.append(Paragraph(_in_font(orig, orig_font if first != "tgt" else None,
                                            st["rubric"].fontSize), st["rubric_src"]))
        story.append(Paragraph(_esc(trans), st["rubric_tgt"]))
        return
    src_style = st["src_open"] if opener else st["src"]
    tgt_style = st["tgt_open"] if opener else st["tgt"]
    if bead.note:
        from reportlab.lib.styles import ParagraphStyle
        src_style = ParagraphStyle("note", parent=st["src"],
                                   fontSize=st["src"].fontSize - 1.5,
                                   leading=st["src"].leading - 2,
                                   leftIndent=10, rightIndent=10,
                                   spaceAfter=max(3, st["src"].spaceAfter))
    # Whichever style the original is printed in (first: tgt swaps them).
    orig_size = (tgt_style if first == "tgt" else src_style).fontSize

    # `lines` applies to both sides: a stanza-aligned bead holds verse in each
    # language, and running the translation's lines together while keeping the
    # original's would print one side as poetry and the other as prose.
    def _side(segs: list[str], joined: str, font_name: str | None = None) -> str:
        if not bead.lines:
            return _in_font(joined, font_name, orig_size)
        return "<br/>".join(_in_font(s.strip(), font_name, orig_size)
                            for s in segs if s.strip())

    src_txt = _side(bead.src, bead.src_text, orig_font)
    tgt_txt = _side(bead.tgt, bead.tgt_text)
    blocks = []
    if first == "tgt":
        if tgt_txt:
            blocks.append(Paragraph(tgt_txt, src_style))
        if src_txt:
            blocks.append(Paragraph(src_txt, tgt_style))
    else:
        if src_txt:
            blocks.append(Paragraph(src_txt, src_style))
        if tgt_txt:
            blocks.append(Paragraph(tgt_txt, tgt_style))
    if len(blocks) == 2 and len(bead.src) <= 4 and len(bead.tgt) <= 4 \
            and len(bead.src_text) + len(bead.tgt_text) < 600:
        # A short pair -- a line against its line, a couplet against its
        # couplet -- goes over a page break whole: left, the original sat at
        # the foot of one page and its translation opened the next. A long
        # pair may still break, or a page would end in a hole.
        blocks[0].keepWithNext = True
    if alone and blocks:
        # The gap that closes a pair, so the next pair starts clear of it.
        from reportlab.lib.styles import ParagraphStyle

        last = blocks[-1]
        last.style = ParagraphStyle(f"{last.style.name}_alone", parent=last.style,
                                    spaceAfter=st["tgt"].spaceAfter)
    story.extend(blocks)
