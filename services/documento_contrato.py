"""Renderização local: sem carregar imagens, URLs ou código fornecido pelo cliente."""

import hashlib
import base64
import os
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path

from flask import render_template
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from pypdf import PdfReader, PdfWriter

try:
    from weasyprint import HTML as WeasyHTML
except (ImportError, OSError):  # pragma: no cover - fallback for minimal installs
    WeasyHTML = None

LEGACY_VERSION = "locacao-v1-2026-11-23"
VERSION = "2.0"
BASE_DIR = Path(__file__).resolve().parents[1]
TEMPLATES = {
    LEGACY_VERSION: "contratos/locacao_v1.html",
    VERSION: "contratos/locacao_v2.html",
}
LOGO_PATH = BASE_DIR / "static" / "images" / "locaja-logo-contract.png"


def source_sha256(version=VERSION):
    template = BASE_DIR / "templates" / TEMPLATES.get(version, TEMPLATES[LEGACY_VERSION])
    content = template.read_bytes()
    if version == VERSION and LOGO_PATH.exists():
        content += LOGO_PATH.read_bytes()
    return hashlib.sha256(content).hexdigest()


SOURCE_SHA256 = source_sha256()


def logo_data_uri():
    if not LOGO_PATH.exists():
        return None
    return "data:image/png;base64," + base64.b64encode(LOGO_PATH.read_bytes()).decode()


def sha256(value):
    return hashlib.sha256(value).hexdigest()


class TextBlocks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks, self.buffer = [], []
        self.heading = None
        self.skip = 0

    def flush(self):
        text = " ".join("".join(self.buffer).split())
        if text:
            self.blocks.append((self.heading, text))
        self.buffer = []
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "title"):
            self.skip += 1
        if not self.skip and tag in ("p", "h1", "h2", "h3", "tr", "li"):
            self.flush()
            self.heading = tag if tag.startswith("h") else None

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skip = max(0, self.skip - 1)
        elif not self.skip:
            if tag in ("th", "td"):
                self.buffer.append(" | ")
            elif tag in ("p", "h1", "h2", "h3", "tr", "li"):
                self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buffer.append(data)


def text_blocks(html):
    parser = TextBlocks()
    parser.feed(html)
    parser.flush()
    return parser.blocks


class V2PdfParser(HTMLParser):
    """Convert the institutional HTML into styled ReportLab flowables.

    ReportLab does not interpret the CSS in ``locacao_v2.html``.  The old
    implementation consequently flattened the whole document into paragraphs,
    which made the PDF look unrelated to the template.  This small parser
    keeps the document local and deterministic while preserving the important
    visual structure: headings, form tables and the embedded logo.
    """

    def __init__(self, styles):
        super().__init__(convert_charrefs=True)
        self.styles = styles
        self.story = []
        self.skip = 0
        self.tag = None
        self.buffer = []
        self.table = None
        self.row = None
        self.cell = None

    def _text(self):
        return " ".join("".join(self.buffer).split())

    def _flush_text(self):
        value = self._text()
        if value:
            style = self.styles.get(self.tag, self.styles["body"])
            self.story.extend((Paragraph(escape(value), style), Spacer(1, 2 * mm)))
        self.buffer = []
        self.tag = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "title"):
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "table":
            self._flush_text()
            self.table = []
            return
        if tag == "tr" and self.table is not None:
            self.row = []
            return
        if tag in ("td", "th") and self.row is not None:
            self.cell = []
            return
        if tag in ("h1", "h2", "h3", "p"):
            self._flush_text()
            self.tag = tag
            return
        if tag in ("div", "header", "section") and self.tag is None:
            self.tag = "p"
            return
        # Logos are drawn once by the page footer below.  Adding every HTML
        # <img> here would duplicate the watermark and letterhead in the
        # ReportLab fallback (the CSS-aware renderer handles them itself).

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("h1", "h2", "h3", "p") and self.tag == tag:
            self._flush_text()
            return
        if tag in ("div", "header", "section") and self.tag == "p":
            self._flush_text()
            return
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            value = " ".join("".join(self.cell).split())
            self.row.append(Paragraph(escape(value), self.styles["cell"]))
            self.cell = None
            return
        if tag == "tr" and self.row is not None and self.table is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
            return
        if tag == "table" and self.table is not None:
            rows = self.table
            self.table = None
            if rows:
                columns = max(len(row) for row in rows)
                for row in rows:
                    row.extend([""] * (columns - len(row)))
                table = Table(rows, colWidths=[(174 / columns) * mm] * columns, repeatRows=1)
                table.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#ccd5d0")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf2ed")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]))
                self.story.extend((table, Spacer(1, 4 * mm)))

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.tag:
            self.buffer.append(data)
        else:
            self.buffer.append(data)


def styled_v2_story(html, styles):
    parser = V2PdfParser(styles)
    parser.feed(html)
    parser._flush_text()
    return parser.story


def render(snapshot, receipt=None):
    version = str(snapshot.get("versao") or LEGACY_VERSION)
    template = TEMPLATES.get(version, TEMPLATES[LEGACY_VERSION])
    return render_template(template, **snapshot, recibo=receipt)


def _embedded_logo(html):
    marker = "data:image/png;base64,"
    start = html.find(marker)
    if start < 0:
        return None
    start += len(marker)
    end = html.find('"', start)
    try:
        return base64.b64decode(html[start:end], validate=True)
    except (ValueError, TypeError):
        return None


def make_pdf(html, signature_image=None, receipt_html=None):
    if receipt_html:
        html = html.replace("Documento apresentado para leitura. Ainda não assinado.", "")
    # Version 2 is authored as a complete HTML/CSS document.  Use a CSS-aware
    # renderer when available so the PDF matches the institutional template;
    # keep the ReportLab renderer below as a safe fallback for minimal installs.
    is_v2 = 'class="letterhead"' in html or "class='letterhead'" in html
    if is_v2 and WeasyHTML is None and os.getenv("APP_ENV", "").lower() == "production":
        raise RuntimeError(
            "O renderizador HTML/CSS do contrato não está disponível em produção."
        )
    if is_v2 and WeasyHTML is not None:
        extras = []
        if signature_image:
            encoded = base64.b64encode(signature_image).decode()
            extras.append(
                '<h2>Assinatura eletrônica do cliente</h2>'
                f'<img src="data:image/png;base64,{encoded}" '
                'style="width:100mm;height:35mm;object-fit:contain;">'
            )
        if receipt_html:
            extras.append(receipt_html)
        if extras:
            html = html.replace("</body>", "".join(extras) + "</body>")
        return WeasyHTML(string=html, base_url=str(BASE_DIR)).write_pdf()

    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles["BodyText"].fontName = "Helvetica"
    styles["BodyText"].fontSize = 10
    styles["BodyText"].leading = 14
    for name in ("Heading1", "Heading2", "Heading3"):
        styles[name].textColor = colors.HexColor("#004b31")
    if "class=\"letterhead\"" in html or "class='letterhead'" in html:
        v2_styles = {
            "body": styles["BodyText"],
            "h1": styles["Heading1"],
            "h2": styles["Heading2"],
            "h3": styles["Heading3"],
            "cell": styles["BodyText"],
        }
        # Keep the fallback legible when the host cannot load WeasyPrint's
        # native libraries.  These sizes are close to the CSS template and
        # avoid the tiny, compressed text produced by the old fallback.
        v2_styles["body"].fontSize = 10.5
        v2_styles["body"].leading = 14
        v2_styles["cell"].fontSize = 8.8
        v2_styles["cell"].leading = 11
        story = styled_v2_story(html, v2_styles)
    else:
        story = []
        for heading, value in text_blocks(html):
            style = styles[
                {"h1": "Heading1", "h2": "Heading2", "h3": "Heading3"}.get(
                    heading, "BodyText"
                )
            ]
            story.extend((Paragraph(escape(value), style), Spacer(1, 2 * mm)))

    if receipt_html:
        story.append(PageBreak())
        for heading, value in text_blocks(receipt_html):
            style = styles[{"h1": "Heading1", "h2": "Heading2", "h3": "Heading3"}.get(heading, "BodyText")]
            story.extend((Paragraph(escape(value), style), Spacer(1, 2 * mm)))

    if signature_image:
        story.extend((
            Spacer(1, 5 * mm),
            Paragraph('Assinatura eletrônica do cliente', styles['Heading2']),
            Image(BytesIO(signature_image), width=100 * mm, height=35 * mm, kind='proportional'),
        ))

    logo = _embedded_logo(html)

    def footer(canvas, document):
        if logo:
            canvas.saveState()
            canvas.setFillAlpha(0.045)
            canvas.drawImage(
                ImageReader(BytesIO(logo)), 48 * mm, 85 * mm,
                width=114 * mm, height=114 * mm,
                preserveAspectRatio=True, mask="auto",
            )
            canvas.setFillAlpha(1)
            canvas.drawImage(
                ImageReader(BytesIO(logo)), 18 * mm, 278 * mm,
                width=25 * mm, height=12 * mm,
                preserveAspectRatio=True, mask="auto",
            )
            canvas.restoreState()
        canvas.setFont("Helvetica", 8)
        canvas.drawString(
            18 * mm,
            12 * mm,
            "LocaJa - contrato individual e recibo de assinatura eletrônica",
        )
        canvas.drawRightString(192 * mm, 12 * mm, f"Página {document.page}")

    SimpleDocTemplate(
        stream,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=(26 if logo else 16) * mm,
        bottomMargin=20 * mm,
        title="Contrato de locação LocaJá",
        author="LocaJá",
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()


def append_signature_receipt(original_pdf, signature_image, receipt_html):
    """Append proof pages without rendering the accepted contract again.

    The original PDF is the artifact shown to and downloaded by the customer.
    Copying its pages into the signed file preserves their content and layout;
    only the signature/receipt pages are generated after them.
    """
    appendix_pdf = make_pdf(receipt_html, signature_image=signature_image)
    writer = PdfWriter()
    for source in (original_pdf, appendix_pdf):
        reader = PdfReader(BytesIO(source))
        for page in reader.pages:
            writer.add_page(page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
