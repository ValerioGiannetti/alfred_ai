"""Testo degli allegati email: PDF (pypdf), Word .docx ed Excel .xlsx (XML, senza librerie), testo e CSV.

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


def _pages(spec: str | None, total: int, max_pages: int = MAX_PAGES) -> range:
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", spec or "")
    first = int(m.group(1)) if m else 1
    last = int(m.group(2)) if m and m.group(2) else (first if m and spec else first + max_pages - 1)
    first = max(1, min(first, total))
    last = max(first, min(last, total, first + max_pages - 1))
    return range(first - 1, last)


def _clip(text: str, max_chars: int = MAX_CHARS) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars] + ("\n[…testo troncato]" if len(text) > max_chars else "")


def extract_text(filename: str, mime: str, data: bytes, pages: str | None = None, *, max_chars: int = MAX_CHARS,
                 max_pages: int = MAX_PAGES, max_bytes: int = MAX_BYTES) -> tuple[str, str]:
    """(testo, descrizione) oppure AttachmentError con un motivo leggibile.
    I limiti di default sono quelli degli allegati email; i documenti di Drive (drive_docs.py) li alzano per
    leggere un contratto o un manuale per intero."""
    if len(data) > max_bytes:
        raise AttachmentError(f"file troppo grande (oltre {max_bytes // (1024 * 1024)} MB)")
    name = filename.lower()
    if mime == "application/pdf" or name.endswith(".pdf"):
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise AttachmentError("PDF protetto da password")
            total = len(reader.pages)
            rng = _pages(pages, total, max_pages)
            text = "\n\n".join(f"[pagina {i + 1}]\n{reader.pages[i].extract_text() or ''}" for i in rng)
        except AttachmentError:
            raise
        except Exception as e:  # noqa: BLE001 - PDF malformati
            raise AttachmentError(f"PDF non leggibile ({type(e).__name__})") from e
        if len(text.replace("[pagina", "").strip()) < 20 * len(rng):
            raise AttachmentError("il PDF sembra una scansione (immagini senza testo): non riesco a leggerlo")
        more = f", ci sono altre pagine (fino a {total})" if rng.stop < total else ""
        return _clip(text, max_chars), f"PDF, pagine {rng.start + 1}-{rng.stop} di {total}{more}"
    if name.endswith(".docx") or "wordprocessingml" in mime:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml")
        except (zipfile.BadZipFile, KeyError) as e:
            raise AttachmentError("documento Word non leggibile") from e
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        root = ElementTree.fromstring(xml)
        paras = ["".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")]
        return _clip("\n".join(paras), max_chars), "documento Word"
    if name.endswith(".xlsx") or "spreadsheetml" in mime:
        return _xlsx(data, max_chars), "foglio Excel"
    if mime.startswith("text/") or name.endswith((".txt", ".csv", ".md", ".ics", ".json", ".xml")):
        for enc in ("utf-8", "latin-1"):
            try:
                return _clip(data.decode(enc), max_chars), "testo"
            except UnicodeDecodeError:
                continue
    if mime.startswith("image/"):
        raise AttachmentError("è un'immagine: non leggo il testo delle immagini")
    raise AttachmentError("formato non supportato (leggo PDF, Word .docx, Excel .xlsx e testo)")


def _xlsx(data: bytes, max_chars: int = MAX_CHARS) -> str:
    """Celle dei fogli Excel come righe separate da " | " (valori, non formule)."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in z.namelist():
                root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
                shared = ["".join(t.text or "" for t in si.iter(f"{ns}t")) for si in root.iter(f"{ns}si")]
            sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
            out = []
            for n in sheets[:5]:
                out.append(f"[foglio {n.rsplit('sheet', 1)[1][:-4]}]")
                for row in ElementTree.fromstring(z.read(n)).iter(f"{ns}row"):
                    cells = []
                    for c in row.iter(f"{ns}c"):
                        v = c.find(f"{ns}v")
                        txt = "".join(t.text or "" for t in c.iter(f"{ns}t")) if c.get("t") == "inlineStr" else \
                            (v.text if v is not None else "")
                        if c.get("t") == "s" and txt and txt.isdigit() and int(txt) < len(shared):
                            txt = shared[int(txt)]
                        cells.append(txt or "")
                    if any(cells):
                        out.append(" | ".join(cells).rstrip(" |"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as e:
        raise AttachmentError("foglio Excel non leggibile") from e
    return _clip("\n".join(out), max_chars)
