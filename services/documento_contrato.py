"""Renderização local: sem carregar imagens, URLs ou código fornecido pelo cliente."""

import hashlib
import base64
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
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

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
    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles["BodyText"].fontName = "Helvetica"
    styles["BodyText"].fontSize = 10
    styles["BodyText"].leading = 14
    for name in ("Heading1", "Heading2", "Heading3"):
        styles[name].textColor = colors.HexColor("#004b31")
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
