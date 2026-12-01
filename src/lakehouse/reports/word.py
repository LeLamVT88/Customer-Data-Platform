"""Shared layout and CLI helpers for the Lakehouse Word reports."""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from src.lakehouse import REPO_ROOT

# The document is written in Vietnamese, so the Latin font must carry the
# Vietnamese glyphs. Calibri does; Times New Roman does as well.
BODY_FONT = "Calibri"
MONO_FONT = "Consolas"

# Palette, kept close to the existing report so the two documents read as
# one set.
INK = RGBColor(0x1A, 0x1A, 0x1A)
MUTED = RGBColor(0x5A, 0x5A, 0x5A)
ACCENT = RGBColor(0x1F, 0x4E, 0x79)
RULE = "D9D9D9"
BAND = "F4F6F8"


# ── low level helpers ────────────────────────────────────────────────────────

def set_run_font(run, name: str = BODY_FONT, size: Pt | None = None,
                 bold: bool | None = None, color: RGBColor | None = None,
                 italic: bool | None = None) -> None:
    """Apply a font to a run, including the east-asian slot.

    Word picks the font per script. Setting only ``run.font.name`` leaves
    Vietnamese text on the theme default, which is why the ``w:eastAsia``
    and ``w:cs`` slots are set as well.
    """
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)
    if size is not None:
        run.font.size = size
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color


def shade(cell, hex_fill: str) -> None:
    """Fill a table cell with a background colour."""
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def cell_borders(cell, color: str = RULE, size: int = 4) -> None:
    """Draw hairline borders around a table cell."""
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), str(size))
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), color)
        borders.append(element)
    tc_pr.append(borders)


def no_borders(table) -> None:
    """Remove every border from a table, used for the rule lines."""
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "none")
        element.set(qn("w:sz"), "0")
        borders.append(element)
    tbl_pr.append(borders)


def paragraph_rule(doc, color: str = RULE, space_after: int = 8):
    """Return a 1x1 table used as a horizontal rule."""
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    no_borders(table)
    cell = table.cell(0, 0)
    shade(cell, color)
    cell.text = ""
    # A single cell with a 1pt height reads as a rule.
    row = table.rows[0]
    row.height = Pt(1)
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(space_after)
    return table


def repeat_header(row) -> None:
    """Mark a table row as a repeating header across pages."""
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def keep_with_next(paragraph) -> None:
    """Keep a paragraph glued to the one that follows."""
    paragraph.paragraph_format.keep_with_next = True


# ── document building blocks ────────────────────────────────────────────────

class Builder:
    """Thin wrapper that keeps the docx call sites readable."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc
        self._prepare_styles()

    def save(self, output: Path) -> Path:
        output.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(str(output))
        return output

    def _prepare_styles(self) -> None:
        normal = self.doc.styles["Normal"]
        normal.font.name = BODY_FONT
        normal.font.size = Pt(10.5)
        normal.font.color.rgb = INK
        rpr = normal.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), BODY_FONT)
        normal.paragraph_format.space_after = Pt(6)
        normal.paragraph_format.line_spacing = 1.15

    # ── text ──
    def title(self, text: str, subtitle: str | None = None) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(4)
        set_run_font(paragraph.add_run(text), size=Pt(24), bold=True, color=ACCENT)

        if subtitle:
            sub = self.doc.add_paragraph()
            sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
            sub.paragraph_format.space_after = Pt(2)
            set_run_font(sub.add_run(subtitle), size=Pt(12), color=MUTED)

        meta = self.doc.add_paragraph()
        meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
        meta.paragraph_format.space_after = Pt(14)
        set_run_font(meta.add_run("Customer Data Platform · Lakehouse Iceberg"),
                     size=Pt(9.5), color=MUTED, italic=True)
        paragraph_rule(self.doc, RULE, 12)

    def heading(self, text: str, level: int = 1) -> None:
        sizes = {1: 15, 2: 12.5, 3: 11}
        paragraph = self.doc.add_paragraph()
        paragraph.paragraph_format.space_before = Pt(16 if level == 1 else 12)
        paragraph.paragraph_format.space_after = Pt(6)
        keep_with_next(paragraph)
        set_run_font(
            paragraph.add_run(text),
            size=Pt(sizes.get(level, 11)),
            bold=True,
            color=ACCENT if level == 1 else INK,
        )
        if level == 1:
            paragraph_rule(self.doc, RULE, 8)

    def para(self, text: str, size: Pt | None = None, color: RGBColor | None = None,
             italic: bool = False, space_after: int = 6) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(space_after)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        set_run_font(paragraph.add_run(text), size=size, color=color, italic=italic)

    def rich(self, parts: list[tuple[str, dict]], size: Pt | None = None,
             space_after: int = 6) -> None:
        """Add a paragraph made of styled fragments.

        Each fragment is a (text, options) pair. The options may carry
        ``mono``, ``bold``, ``italic`` and ``color``.
        """
        paragraph = self.doc.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(space_after)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        for text, options in parts:
            mono = options.get("mono")
            run = paragraph.add_run(text)
            set_run_font(
                run,
                name=MONO_FONT if mono else BODY_FONT,
                size=Pt(size.pt - 0.5) if (mono and size) else size,
                bold=options.get("bold"),
                italic=options.get("italic"),
                color=options.get("color", MUTED if mono else INK),
            )

    def bullets(self, items: list[str], style: str = "List Bullet") -> None:
        for item in items:
            paragraph = self.doc.add_paragraph(style=style)
            paragraph.paragraph_format.space_after = Pt(2)
            paragraph.paragraph_format.left_indent = Cm(0.7)
            set_run_font(paragraph.add_run(item), size=Pt(10.5))

    def code_block(self, lines: list[str]) -> None:
        """Render a fenced block in a shaded single-cell table."""
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        cell = table.cell(0, 0)
        shade(cell, BAND)
        cell_borders(cell)
        first = True
        for line in lines:
            paragraph = cell.paragraphs[0] if first else cell.add_paragraph()
            first = False
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            set_run_font(paragraph.add_run(line), name=MONO_FONT, size=Pt(9))
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def callout(self, label: str, text: str) -> None:
        """A boxed note: a label in bold followed by an explanation."""
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        cell = table.cell(0, 0)
        shade(cell, BAND)
        cell_borders(cell)
        paragraph = cell.paragraphs[0]
        paragraph.paragraph_format.space_before = Pt(2)
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        set_run_font(paragraph.add_run(f"{label} "), size=Pt(10.5), bold=True, color=ACCENT)
        set_run_font(paragraph.add_run(text), size=Pt(10.5))
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def table(self, headers: list[str], rows: list[list[str]],
              widths: list[float] | None = None, mono_cols: tuple[int, ...] = (),
              font_size: float = 9.5) -> None:
        """Add a grid table with a shaded, repeating header row."""
        table = self.doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.LEFT

        header_cells = table.rows[0].cells
        for index, title in enumerate(headers):
            cell = header_cells[index]
            shade(cell, BAND)
            cell_borders(cell)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = Pt(2)
            paragraph.paragraph_format.space_after = Pt(2)
            set_run_font(paragraph.add_run(title), size=Pt(font_size), bold=True, color=INK)
        repeat_header(table.rows[0])

        for values in rows:
            cells = table.add_row().cells
            for index, value in enumerate(values):
                cell = cells[index]
                cell_borders(cell)
                paragraph = cell.paragraphs[0]
                paragraph.paragraph_format.space_before = Pt(2)
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                mono = index in mono_cols
                set_run_font(
                    paragraph.add_run(value),
                    name=MONO_FONT if mono else BODY_FONT,
                    size=Pt(font_size - 0.5 if mono else font_size),
                    color=MUTED if mono else INK,
                )

        if widths:
            for row in table.rows:
                for index, width in enumerate(widths):
                    row.cells[index].width = Cm(width)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def page_break(self) -> None:
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


# ── the document ─────────────────────────────────────────────────────────────

def add_page_footer(section, label: str) -> None:
    """Add a centred footer with the page number.

    Word needs the field codes to be inserted as XML; a plain run with a
    literal number would stay frozen on every page.
    """
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    set_run_font(paragraph.add_run(f"{label}  ·  trang "), size=Pt(8.5), color=MUTED)

    run = paragraph.add_run()
    set_run_font(run, size=Pt(8.5), color=MUTED)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")

    run._element.append(begin)
    run._element.append(instruction)
    run._element.append(end)


def new_report(footer: str) -> Builder:
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.left_margin, section.right_margin = Cm(2.2), Cm(2.0)
    section.top_margin, section.bottom_margin = Cm(2.0), Cm(1.9)
    add_page_footer(section, footer)
    return Builder(document)


def report_cli(build, description: str, filename: str) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "docs" / filename)
    output = build(parser.parse_args().output.expanduser().resolve())
    print(f"Wrote {output} ({output.stat().st_size / 1024:.1f} KB)")
    return 0
