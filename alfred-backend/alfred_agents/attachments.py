"""Testo degli allegati email, su richiesta: PDF (pypdf), Word .docx (XML, senza librerie), testo e CSV.

Limiti, per costo e sicurezza: file fino a 15 MB, PDF al massimo 10 pagine per lettura, 12.000 caratteri.
Niente macro, niente esecuzione: si estrae solo testo. Immagini e PDF scansionati non hanno testo.
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

MAX_BYTES = 15 * 1024 * 1024
MAX_CHARS = 12_000
MAX_PAGES = 10


class AttachmentError(Exception):
    pass


def _pages(spec: str | None, total: int) -> range:
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", spec or "")
    first = int(m.group(1)) if m else 1
    last = int(m.group(2)) if m and m.group(2) else (first if m and spec else first + MAX_PAGES - 1)
    first = max(1, min(first, total))
    last = max(first, min(last, total, first + MAX_PAGES - 1))
    return range(first - 1, last)


def _clip(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:MAX_CHARS] + ("\n[…testo troncato]" if len(text) > MAX_CHARS else "")


def extract_text(filename: str, mime: str, data: bytes, pages: str | None = None) -> tuple[str, str]:
    """(testo, descrizione) oppure AttachmentError con un motivo leggibile."""
    if len(data) > MAX_BYTES:
        raise AttachmentError("file troppo grande (oltre 15 MB)")
    name = filename.lower()
    if mime == "application/pdf" or name.endswith(".pdf"):
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise AttachmentError("PDF protetto da password")
            total = len(reader.pages)
            rng = _pages(pages, total)
            text = "\n\n".join(f"[pagina {i + 1}]\n{reader.pages[i].extract_text() or ''}" for i in rng)
        except AttachmentError:
            raise
        except Exception as e:  # noqa: BLE001 - PDF malformati
            raise AttachmentError(f"PDF non leggibile ({type(e).__name__})") from e
        if len(text.replace("[pagina", "").strip()) < 20 * len(rng):
            raise AttachmentError("il PDF sembra una scansione (immagini senza testo): non riesco a leggerlo")
        more = f", ci sono altre pagine (fino a {total})" if rng.stop < total else ""
        return _clip(text), f"PDF, pagine {rng.start + 1}-{rng.stop} di {total}{more}"
    if name.endswith(".docx") or "wordprocessingml" in mime:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml")
        except (zipfile.BadZipFile, KeyError) as e:
            raise AttachmentError("documento Word non leggibile") from e
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        root = ElementTree.fromstring(xml)
        paras = ["".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")]
        return _clip("\n".join(paras)), "documento Word"
    if mime.startswith("text/") or name.endswith((".txt", ".csv", ".md", ".ics", ".json", ".xml")):
        for enc in ("utf-8", "latin-1"):
            try:
                return _clip(data.decode(enc)), "testo"
            except UnicodeDecodeError:
                continue
    if mime.startswith("image/"):
        raise AttachmentError("è un'immagine: non leggo il testo delle immagini")
    if name.endswith((".doc", ".xls", ".xlsx", ".ppt", ".pptx", ".zip", ".rar", ".p7m")):
        raise AttachmentError("formato non supportato (leggo PDF, Word .docx e testo)")
    raise AttachmentError("formato non supportato (leggo PDF, Word .docx e testo)")
