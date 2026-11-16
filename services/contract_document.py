"""Renderização local: sem carregar imagens, URLs ou código fornecido pelo cliente."""

import hashlib
from html import escape
from html.parser import HTMLParser
from io import BytesIO

from flask import render_template
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

VERSION = "locacao-v1-2026-11"
SOURCE_SHA256 = "c9806e07d5730e62d1ddb67166a352d8f11c4a1506cf09ed98fbf5855373b48e"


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
    return render_template("contratos/locacao_v1.html", **snapshot, recibo=receipt)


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
            Paragraph('Assinatura manuscrita eletrônica do cliente', styles['Heading2']),
            Image(BytesIO(signature_image), width=100 * mm, height=35 * mm, kind='proportional'),
        ))

    def footer(canvas, document):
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
        topMargin=16 * mm,
        bottomMargin=20 * mm,
        title="Contrato de locação LocaJá",
        author="LocaJá",
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()
