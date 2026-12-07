"""Allegati email: elenco nel messaggio e testo di PDF, Word e testo semplice."""
from __future__ import annotations

import base64
import io
import zipfile

import pytest

from alfred_agents.attachments import AttachmentError, extract_text
from alfred_google.gmail import list_attachments


def make_pdf(pages: list[str]) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        c.drawString(72, 720, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def make_docx(paras: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_pdf_pagine_e_limiti():
    pytest.importorskip("reportlab")
    data = make_pdf([f"Bolletta luce pagina {i} importo 86,40 euro" for i in range(1, 15)])
    text, info = extract_text("bolletta.pdf", "application/pdf", data)
    assert "pagina 1" in text and "86,40" in text and "pagine 1-10 di 14" in info and "altre pagine" in info
    text, info = extract_text("bolletta.pdf", "application/pdf", data, "12-20")
    assert "pagina 12" in text and "pagina 11" not in text and "12-14 di 14" in info


def test_word_testo_e_formati_non_supportati():
    text, info = extract_text("contratto.docx", "application/octet-stream",
                              make_docx(["Art. 1 Durata", "Recesso con 30 giorni di preavviso"]))
    assert "Recesso con 30 giorni" in text and info == "documento Word"
    assert extract_text("note.txt", "text/plain", "àèì ok".encode())[0] == "àèì ok"
    with pytest.raises(AttachmentError, match="immagine"):
        extract_text("foto.jpg", "image/jpeg", b"\xff\xd8")
    with pytest.raises(AttachmentError, match="non supportato"):
        extract_text("vecchio.doc", "application/msword", b"x")
    with pytest.raises(AttachmentError, match="non leggibile"):
        extract_text("rotto.pdf", "application/pdf", b"%PDF-rotto")


def test_elenco_allegati_nel_messaggio():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(b"ciao").decode()}},
        {"mimeType": "application/pdf", "filename": "fattura.pdf", "body": {"attachmentId": "A1", "size": 52000}},
        {"mimeType": "multipart/related", "parts": [
            {"mimeType": "image/png", "filename": "logo.png", "body": {"attachmentId": "A2", "size": 900}}]}]}
    atts = list_attachments(payload)
    assert [(a["index"], a["filename"], a["attachment_id"]) for a in atts] == [(1, "fattura.pdf", "A1"),
                                                                              (2, "logo.png", "A2")]
