"""Foto in chat («Alfred, cos'è questo?») e PDF scansionati: il modello di visione guarda, gli esperti rispondono.

- **Foto in chat.** L'app manda `chat.message` con `image` (JPEG in base64, ~1280 px) e il testo della domanda.
  `PhotoReader.describe` fa descrivere la foto al modello di visione (lo stesso del cibo, `GROQ_VISION_MODEL`),
  trascrivendo anche il testo visibile. La descrizione si aggiunge al messaggio («[Foto allegata: …]») e da lì
  tutto procede come un messaggio normale: il router sceglie l'esperto (un modulo → Pratiche, un guasto →
  Casa/Officina, un'etichetta → Nutrizione…), l'esperto risponde con la descrizione davanti.
  La foto NON viene salvata: in cronologia resta solo la descrizione.
- **PDF scansionati** (drive_docs.py): `ocr_pdf` disegna le pagine (pypdfium2) e le fa trascrivere al modello,
  3 alla volta, fino a `MAX_OCR_PAGES`. Così Biblioteca e analisi dei contratti leggono anche le scansioni.

Le foto del corpo NON passano di qui (restano sul server, bodyscan).
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os

log = logging.getLogger(__name__)

MAX_IMAGE_B64 = 6_000_000          # ~4,5 MB di JPEG: l'app ne manda ~400 KB
MAX_OCR_PAGES = 30
MIMES = ("image/jpeg", "image/png", "image/webp")

DESCRIBE_PROMPT = """L'utente ti manda una foto e chiede: «{question}»
Descrivi in italiano, in modo preciso e completo, ciò che serve per rispondere:
- cosa c'è nella foto (oggetti, piante, animali, cibi, dispositivi, messaggi d'errore, stato di usura o di guasto…);
- TRASCRIVI parola per parola il testo leggibile (etichette, moduli con i campi, display, cartelli, codici, numeri);
- dettagli utili (marche e modelli se visibili, misure, colori, spie accese).
Non identificare persone per nome e non dedurre dati sensibili sulle persone. Se qualcosa non si vede bene, dillo.
Non rispondere alla domanda: descrivi soltanto. Massimo 250 parole."""

OCR_PROMPT = """Trascrivi parola per parola TUTTO il testo di questa pagina, nell'ordine di lettura, mantenendo titoli,
elenchi, tabelle (righe separate da a capo, colonne da « | ») e numeri esattamente come sono. Niente commenti, niente
riassunti: solo il testo. Se la pagina è vuota scrivi (pagina vuota)."""


class PhotoError(Exception):
    """Motivo leggibile (foto non valida, modello non raggiungibile)."""


class PhotoReader:
    def __init__(self, client=None, model: str | None = None, timeout_s: float = 60):
        """`client`: AsyncOpenAI verso Groq (o compatibile). Senza, lo crea da GROQ_API_KEY."""
        self.model = model or os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")
        if client is None:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=os.getenv("GROQ_API_KEY"),
                                 timeout=timeout_s)
        self.client = client

    async def _ask(self, image_b64: str, mime: str, prompt: str, max_tokens: int) -> str:
        try:
            r = await self.client.chat.completions.create(
                model=self.model, max_tokens=max_tokens,
                messages=[{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}}]}])
        except Exception as e:  # noqa: BLE001 — rete, limiti, timeout
            raise PhotoError(f"modello di visione non raggiungibile ({type(e).__name__})") from e
        text = (r.choices[0].message.content or "").strip()
        # alcuni modelli «pensano» ad alta voce: si tiene solo la risposta
        if "</think>" in text:
            text = text.split("</think>", 1)[1].strip()
        if not text:
            raise PhotoError("il modello di visione non ha risposto")
        return text

    @staticmethod
    def check(image_b64: str, mime: str) -> None:
        if mime not in MIMES:
            raise PhotoError(f"formato non supportato ({mime})")
        if not image_b64 or len(image_b64) > MAX_IMAGE_B64:
            raise PhotoError("foto troppo grande")
        try:
            base64.b64decode(image_b64[:4000] + "=" * (-len(image_b64[:4000]) % 4), validate=True)
        except ValueError as e:
            raise PhotoError("foto non valida") from e

    async def describe(self, image_b64: str, mime: str, question: str) -> str:
        self.check(image_b64, mime)
        return await self._ask(image_b64, mime, DESCRIBE_PROMPT.format(question=question[:300]), 900)

    async def ocr_pdf(self, data: bytes, max_pages: int = MAX_OCR_PAGES) -> tuple[str, int, int]:
        """(testo, pagine lette, pagine totali) di un PDF scansionato."""
        images, total = await asyncio.to_thread(_render_pages, data, max_pages)
        sem = asyncio.Semaphore(3)

        async def page(i: int, b64: str) -> str:
            async with sem:
                try:
                    return f"[pagina {i + 1}]\n" + await self._ask(b64, "image/jpeg", OCR_PROMPT, 2500)
                except PhotoError as e:
                    log.warning("OCR pagina %d non riuscito: %s", i + 1, e)
                    return f"[pagina {i + 1}: non letta]"

        texts = await asyncio.gather(*(page(i, b) for i, b in enumerate(images)))
        return "\n\n".join(texts), len(images), total


def _render_pages(data: bytes, max_pages: int) -> tuple[list[str], int]:
    """Pagine del PDF come JPEG in base64 (lato lungo ~1600 px: il testo resta leggibile)."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(data)
    try:
        total = len(pdf)
        out = []
        for i in range(min(total, max_pages)):
            page = pdf[i]
            w, h = page.get_size()
            scale = 1600 / max(w, h, 1)
            img = page.render(scale=scale).to_pil().convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            out.append(base64.b64encode(buf.getvalue()).decode())
            page.close()
        return out, total
    finally:
        pdf.close()


def attach_description(text: str, description: str) -> str:
    """Il messaggio che vedono router, esperti e cronologia: la domanda + la descrizione della foto."""
    q = text.strip() or "Cos'è questo?"
    return f"{q}\n\n[Foto allegata dall'utente. Descrizione fatta dal modello di visione: {description.strip()}]"
