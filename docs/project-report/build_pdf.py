"""Build the technical report PDF from its Markdown source.

This is a report-production helper only; it is not an Experiment Auditor runtime
dependency. It uses ReportLab plus the supplied screenshot assets.
"""
from __future__ import annotations

import html
import re
import textwrap
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Flowable, Image, KeepTogether, ListFlowable,
                                ListItem, LongTable, PageBreak, Paragraph,
                                Preformatted, SimpleDocTemplate, Spacer, Table,
                                TableStyle)


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "Experiment_Auditor_Technical_Report.md"
OUTPUT = ROOT / "Experiment_Auditor_Technical_Report.pdf"
INK = colors.HexColor("#172b40")
MUTED = colors.HexColor("#55697d")
BLUE = colors.HexColor("#1558a6")
PALE = colors.HexColor("#eef4fa")
RULE = colors.HexColor("#d7e0e9")
CODE_BG = colors.HexColor("#10202e")


def register_fonts():
    """Use embedded Unicode Arial on macOS, with built-in PDF fonts as fallback."""
    normal = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
    bold = Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
    italic = Path("/System/Library/Fonts/Supplemental/Arial Italic.ttf")
    bold_italic = Path("/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf")
    if all(path.exists() for path in (normal, bold, italic, bold_italic)):
        pdfmetrics.registerFont(TTFont("ReportArial", str(normal)))
        pdfmetrics.registerFont(TTFont("ReportArial-Bold", str(bold)))
        pdfmetrics.registerFont(TTFont("ReportArial-Italic", str(italic)))
        pdfmetrics.registerFont(TTFont("ReportArial-BoldItalic", str(bold_italic)))
        pdfmetrics.registerFontFamily("ReportArial", normal="ReportArial",
                                      bold="ReportArial-Bold", italic="ReportArial-Italic",
                                      boldItalic="ReportArial-BoldItalic")
        return "ReportArial", "ReportArial-Bold", "ReportArial-Italic"
    return "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"


REGULAR, BOLD, ITALIC = register_fonts()


def inline_markup(value: str) -> str:
    """Convert the limited inline Markdown used by this report to ReportLab markup."""
    links = []

    def stash_link(match):
        label, url = match.group(1), match.group(2)
        links.append((html.escape(url, quote=True), html.escape(label)))
        return f"\x00LINK{len(links) - 1}\x00"

    value = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", stash_link, value)
    value = html.escape(value, quote=False)
    value = re.sub(r"`([^`]+)`", lambda m: f'<font name="Courier">{m.group(1)}</font>', value)
    value = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", value)
    value = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", value)
    value = re.sub(r"&lt;(https?://[^&]+)&gt;",
                   lambda m: f'<link href="{m.group(1)}" color="#1558a6">{m.group(1)}</link>',
                   value)
    for index, (url, label) in enumerate(links):
        value = value.replace(f"\x00LINK{index}\x00",
                              f'<link href="{url}" color="#1558a6">{label}</link>')
    return value


def make_styles():
    base = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle("ReportTitle", parent=base["Title"],
                                fontName=BOLD, fontSize=23.5, leading=27,
                                textColor=INK, alignment=TA_LEFT, spaceAfter=8),
        "h1": ParagraphStyle("ReportH1", parent=base["Heading1"],
                             fontName=BOLD, fontSize=18, leading=21,
                             textColor=INK, spaceBefore=13, spaceAfter=7,
                             keepWithNext=True),
        "h2": ParagraphStyle("ReportH2", parent=base["Heading2"],
                             fontName=BOLD, fontSize=13, leading=15.5,
                             textColor=BLUE, spaceBefore=10, spaceAfter=5,
                             keepWithNext=True),
        "h3": ParagraphStyle("ReportH3", parent=base["Heading3"],
                             fontName=BOLD, fontSize=10.2, leading=12.2,
                             textColor=INK, spaceBefore=8, spaceAfter=4,
                             keepWithNext=True),
        "body": ParagraphStyle("ReportBody", parent=base["BodyText"],
                               fontName=REGULAR, fontSize=8.8, leading=11.7,
                               textColor=INK, spaceAfter=6, alignment=TA_LEFT,
                               splitLongWords=True, allowWidows=0, allowOrphans=0),
        "meta": ParagraphStyle("ReportMeta", parent=base["BodyText"],
                               fontName=REGULAR, fontSize=8.3, leading=10.4,
                               textColor=MUTED, spaceAfter=2),
        "caption": ParagraphStyle("FigureCaption", parent=base["BodyText"],
                                  fontName=ITALIC, fontSize=7.8, leading=10,
                                  textColor=MUTED, alignment=TA_CENTER,
                                  spaceBefore=3, spaceAfter=8),
        "quote": ParagraphStyle("ReportQuote", parent=base["BodyText"],
                                fontName=ITALIC, fontSize=9, leading=12,
                                textColor=INK, leftIndent=7, rightIndent=7,
                                spaceAfter=0),
        "table": ParagraphStyle("ReportTable", parent=base["BodyText"],
                               fontName=REGULAR, fontSize=7.35, leading=9.1,
                               textColor=INK, spaceAfter=0, splitLongWords=True),
        "table_small": ParagraphStyle("ReportTableSmall", parent=base["BodyText"],
                                      fontName=REGULAR, fontSize=6.55, leading=8.1,
                                      textColor=INK, spaceAfter=0, splitLongWords=True),
        "table_head": ParagraphStyle("ReportTableHead", parent=base["BodyText"],
                                     fontName=BOLD, fontSize=7.25, leading=8.8,
                                     textColor=colors.white, spaceAfter=0,
                                     splitLongWords=True),
        "table_head_small": ParagraphStyle("ReportTableHeadSmall", parent=base["BodyText"],
                                            fontName=BOLD, fontSize=6.3, leading=7.6,
                                            textColor=colors.white, spaceAfter=0,
                                            splitLongWords=True),
    }
    return styles


STYLES = make_styles()


class ArchitectureDiagram(Flowable):
    """Compact vector rendering of the Markdown Mermaid architecture diagram."""
    def __init__(self, width):
        super().__init__()
        self.width = width
        self.height = 250

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        scale = self.width / 520.0
        canvas.saveState()
        canvas.scale(scale, scale)

        def box(x, y, w, h, title, body, fill=PALE):
            canvas.setFillColor(fill)
            canvas.setStrokeColor(RULE)
            canvas.roundRect(x, y, w, h, 6, stroke=1, fill=1)
            p = Paragraph(f"<b>{html.escape(title)}</b><br/>{html.escape(body)}",
                          ParagraphStyle("DiagramBox", fontName=REGULAR,
                                         fontSize=7.2, leading=9,
                                         textColor=INK, alignment=TA_CENTER))
            pw, ph = p.wrap(w - 8, h - 6)
            p.drawOn(canvas, x + (w - pw) / 2, y + (h - ph) / 2)

        def arrow(x1, y1, x2, y2):
            canvas.setStrokeColor(MUTED)
            canvas.setFillColor(MUTED)
            canvas.setLineWidth(0.85)
            canvas.line(x1, y1, x2, y2)
            dx, dy = x2 - x1, y2 - y1
            length = max((dx * dx + dy * dy) ** 0.5, 0.001)
            ux, uy = dx / length, dy / length
            px, py = -uy, ux
            bx, by = x2 - 5 * ux, y2 - 5 * uy
            canvas.line(x2, y2, bx + 2.3 * px, by + 2.3 * py)
            canvas.line(x2, y2, bx - 2.3 * px, by - 2.3 * py)

        def elbow(points):
            canvas.setStrokeColor(MUTED)
            canvas.setLineWidth(0.85)
            for start, end in zip(points, points[1:]):
                canvas.line(start[0], start[1], end[0], end[1])
            arrow(*points[-2], *points[-1])

        # Evidence intake and claim interpretation are separate lanes.
        row1, row2 = 208, 156
        box(4, row1, 111, 38, "Input records", "Run CSV + optional notes")
        box(137, row1, 111, 38, "Import preview", "Validate rows and fields")
        box(270, row1, 111, 38, "ProjectStore", "Isolated rows and notes")
        box(403, row1, 111, 38, "Evidence source", "Project records")
        arrow(115, row1 + 19, 137, row1 + 19)
        arrow(248, row1 + 19, 270, row1 + 19)
        arrow(381, row1 + 19, 403, row1 + 19)

        box(4, row2, 111, 38, "Reviewer question", "Natural-language claim", fill=colors.HexColor("#f4f1e8"))
        box(137, row2, 111, 38, "Ollama", "Structured claim fields", fill=colors.HexColor("#f4f1e8"))
        box(270, row2, 111, 38, "Python checks", "Schema, Decimal, title", fill=colors.HexColor("#f4f1e8"))
        box(403, row2, 111, 38, "Retrieval", "Runs + note passages")
        arrow(115, row2 + 19, 137, row2 + 19)
        arrow(248, row2 + 19, 270, row2 + 19)
        arrow(381, row2 + 19, 403, row2 + 19)

        box(181, 106, 158, 34, "Resolve evidence", "One pair, or clarify / stop")
        # The imported project supplies records to retrieval; the question fields
        # flow horizontally into it on the claim lane above.
        arrow(458, row1, 458, row2 + 38)
        elbow([(458, row2), (458, 123), (339, 123)])
        arrow(260, 106, 260, 92)

        box(38, 58, 444, 34, "Workflow", "Fixed calls compare directly; agent may inspect, compare, or stop before comparison",
            fill=colors.HexColor("#f4f1e8"))
        arrow(260, 58, 87, 38)
        box(5, 4, 165, 34, "Python compare()", "Exact field gate + verdict")
        box(180, 4, 165, 34, "Explanation", "Validate or factual fallback")
        box(355, 4, 160, 34, "Portable reports", "JSON + standalone HTML")
        arrow(170, 21, 180, 21)
        arrow(345, 21, 355, 21)
        canvas.restoreState()


def code_block(text, available_width):
    lines = []
    for raw in text.expandtabs(4).splitlines():
        if not raw:
            lines.append("")
            continue
        indent = len(raw) - len(raw.lstrip())
        lines.extend(textwrap.wrap(raw, width=98, subsequent_indent=" " * indent,
                                   replace_whitespace=False, drop_whitespace=False,
                                   break_long_words=True, break_on_hyphens=False) or [""])
    pre_style = ParagraphStyle("CodeText", fontName="Courier", fontSize=7.1,
                               leading=9.2, textColor=colors.HexColor("#f0f5fa"))
    pre = Preformatted("\n".join(lines), pre_style)
    table = Table([[pre]], colWidths=[available_width])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
        ("BOX", (0, 0), (-1, -1), 0.4, CODE_BG),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return table


def parse_table_row(line):
    cells = line.strip().strip("|").split("|")
    return [cell.strip().replace("\\|", "|") for cell in cells]


def make_markdown_table(rows, available_width):
    column_count = len(rows[0])
    small = column_count >= 6
    body_style = STYLES["table_small" if small else "table"]
    head_style = STYLES["table_head_small" if small else "table_head"]
    data = []
    for row_index, row in enumerate(rows):
        style = head_style if row_index == 0 else body_style
        data.append([Paragraph(inline_markup(cell), style) for cell in row])

    if column_count == 2:
        left = 1.7 * inch if available_width > 500 else available_width * 0.28
        widths = [left, available_width - left]
    elif column_count == 3:
        widths = [available_width * .38, available_width * .29, available_width * .33]
    elif column_count == 7:
        weights = [.85, 1.0, 1.12, .9, 1.22, .85, .85]
        widths = [available_width * w / sum(weights) for w in weights]
    else:
        widths = [available_width / column_count] * column_count

    table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT",
                      splitByRow=1, spaceBefore=2, spaceAfter=8)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("GRID", (0, 0), (-1, -1), 0.35, RULE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4.2),
        ("TOPPADDING", (0, 0), (-1, -1), 4.1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.1),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fb")]),
    ]))
    return table


def image_flowable(path: Path, available_width: float, is_first: bool):
    image = Image(str(path))
    max_height = (5.0 if is_first else 5.6) * inch
    max_width = (5.45 if is_first else 6.8) * inch
    scale = min(max_width / image.imageWidth, max_height / image.imageHeight)
    image.drawWidth = image.imageWidth * scale
    image.drawHeight = image.imageHeight * scale
    image.hAlign = "CENTER"
    return image


def build_story(source: str, available_width: float):
    lines = source.splitlines()
    story = []
    i = 0
    figure_count = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        if not line:
            i += 1
            continue

        if line.startswith("```"):
            lang = line[3:].strip().casefold()
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if lang == "mermaid":
                story.append(ArchitectureDiagram(available_width))
                story.append(Spacer(1, 6))
            else:
                story.append(code_block("\n".join(block), available_width))
                story.append(Spacer(1, 6))
            continue

        image_match = re.match(r"!\[([^]]*)\]\(([^)]+)\)", line)
        if image_match:
            figure_count += 1
            image_path = (ROOT / image_match.group(2)).resolve()
            if not image_path.exists():
                raise FileNotFoundError(f"Markdown image does not exist: {image_path}")
            story.append(image_flowable(image_path, available_width, figure_count == 1))
            story.append(Spacer(1, 2))
            i += 1
            continue

        if re.fullmatch(r"-{3,}", line):
            story.append(Spacer(1, 5))
            story.append(Table([[""]], colWidths=[available_width], rowHeights=[1],
                               style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), RULE)])))
            story.append(Spacer(1, 6))
            i += 1
            continue

        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            text = inline_markup(heading.group(2))
            if level == 1 and not story:
                story.append(Paragraph(text, STYLES["title"]))
            else:
                key = {1: "h1", 2: "h2", 3: "h3"}[level]
                story.append(Paragraph(text, STYLES[key]))
            i += 1
            continue

        if line.startswith("|"):
            raw_rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = parse_table_row(lines[i])
                if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                    raw_rows.append(cells)
                i += 1
            story.append(make_markdown_table(raw_rows, available_width))
            story.append(Spacer(1, 5))
            continue

        if line.startswith(">"):
            quote_parts = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_parts.append(lines[i].strip()[1:].strip())
                i += 1
            quote = Paragraph(inline_markup(" ".join(quote_parts)), STYLES["quote"])
            t = Table([[quote]], colWidths=[available_width])
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), PALE),
                ("LINEBEFORE", (0, 0), (0, -1), 2.2, BLUE),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.extend([t, Spacer(1, 4)])
            continue

        if re.match(r"^\*Figure\s+\d+\.", line):
            story.append(Paragraph(inline_markup(line[1:-1] if line.endswith("*") else line),
                                   STYLES["caption"]))
            i += 1
            continue

        if line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].strip().startswith("- "):
                item_text = lines[i].strip()[2:]
                items.append(ListItem(Paragraph(inline_markup(item_text), STYLES["body"]),
                                      leftIndent=8))
                i += 1
            story.append(ListFlowable(items, bulletType="bullet", start="circle",
                                      leftIndent=15, bulletFontName=REGULAR,
                                      bulletFontSize=6, bulletColor=BLUE,
                                      spaceAfter=5))
            continue

        # Treat short bold metadata lines as a compact information block.
        if line.startswith("**") and line.endswith("  "):
            story.append(Paragraph(inline_markup(line.replace("  ", " ")), STYLES["meta"]))
            i += 1
            continue

        paragraph = [line]
        i += 1
        while i < len(lines):
            following = lines[i].strip()
            if (not following or following.startswith(("#", "```", "|", ">", "- ", "!["))
                    or re.fullmatch(r"-{3,}", following)
                    or re.match(r"^\*Figure\s+\d+\.", following)):
                break
            paragraph.append(following)
            i += 1
        joined = " ".join(paragraph).replace("  ", " ")
        is_meta = (joined.startswith("**Prepared for:**")
                   or joined.startswith("**Project version:**")
                   or joined.startswith("**Report date:**")
                   or joined.startswith("**Verified local model tag:**")
                   or joined.startswith("**Product scope:**"))
        story.append(Paragraph(inline_markup(joined), STYLES["meta"] if is_meta else STYLES["body"]))

    return story


def decorate_page(canvas, doc):
    canvas.saveState()
    page_width, page_height = letter
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.45)
    canvas.line(doc.leftMargin, 0.48 * inch, page_width - doc.rightMargin, 0.48 * inch)
    canvas.setFont(REGULAR, 7)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 0.31 * inch, "EXPERIMENT AUDITOR  ·  TECHNICAL REPORT")
    canvas.drawRightString(page_width - doc.rightMargin, 0.31 * inch,
                           f"RIJUL RAJ V  ·  {doc.page}")
    canvas.restoreState()


def main():
    source = SOURCE.read_text(encoding="utf-8")
    document = SimpleDocTemplate(
        str(OUTPUT), pagesize=letter,
        rightMargin=0.66 * inch, leftMargin=0.66 * inch,
        topMargin=0.58 * inch, bottomMargin=0.66 * inch,
        title="Experiment Auditor — Technical Project Report",
        author="Rijul Raj V",
        subject="Experiment Auditor v2.0.0 architecture, evaluation, and reproduction",
    )
    story = build_story(source, document.width)
    document.build(story, onFirstPage=decorate_page, onLaterPages=decorate_page)
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
