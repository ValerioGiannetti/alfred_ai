"""Voce più naturale, lato server.

1. Trascrizione dei comandi vocali con Whisper di Groq (`transcribe`): dopo «Alfred» il telefono registra il comando
   (Vosk continua a decidere quando hai finito di parlare e a controllare che sia la tua voce) e manda l'audio a
   POST /voice/transcribe. Molto più preciso di Vosk sull'italiano; se la rete o Groq non rispondono, il telefono
   usa il testo di Vosk. L'audio non viene salvato: va a Groq e la trascrizione torna al telefono.
2. Versione parlata delle risposte (`spoken_text`): per i messaggi vocali la risposta in chat resta intera, ma il
   telefono legge una versione breve e pulita (niente simboli, elenchi, link, codice): le prime frasi fino a
   SPOKEN_MAX caratteri, poi «Le ho messo il resto in chat». Nessuna chiamata al modello: niente attesa in più.
Spiegazione completa in docs/VOCE.md.
"""
from __future__ import annotations

import io
import logging
import os
import re
import struct
import time

import httpx

log = logging.getLogger(__name__)

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
MAX_AUDIO = 3 * 1024 * 1024            # ~95 s di audio 16 kHz mono 16 bit: un comando non è mai così lungo
MIN_AUDIO = 16_000                     # mezzo secondo
SPOKEN_MAX = 300
# parole che Whisper deve conoscere (nomi propri della casa): aiutano la trascrizione
STT_PROMPT = "Alfred, signore, Officina, DevOps, briefing, scheda di allenamento, lista della spesa."


def enabled() -> bool:
    return os.getenv("VOICE_STT", "groq").lower() not in ("off", "0", "false", "vosk") and bool(os.getenv("GROQ_API_KEY"))


def wav_from_pcm(pcm: bytes, rate: int = 16_000) -> bytes:
    """PCM 16 bit mono → file WAV (intestazione RIFF)."""
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm))
    return head + pcm


async def transcribe(audio: bytes, http: httpx.AsyncClient | None = None) -> str:
    """Testo del comando (italiano). Accetta WAV o PCM grezzo 16 kHz mono 16 bit."""
    if not audio.startswith(b"RIFF"):
        audio = wav_from_pcm(audio)
    own = http is None
    http = http or httpx.AsyncClient(timeout=15)
    t0 = time.perf_counter()
    try:
        r = await http.post(GROQ_STT_URL, headers={"Authorization": f"Bearer {os.getenv('GROQ_API_KEY', '')}"},
                            files={"file": ("comando.wav", io.BytesIO(audio), "audio/wav")},
                            data={"model": STT_MODEL, "language": "it", "response_format": "json",
                                  "temperature": "0", "prompt": STT_PROMPT})
        r.raise_for_status()
        text = (r.json().get("text") or "").strip()
    finally:
        if own:
            await http.aclose()
    log.info("Trascrizione vocale: %.1f s di audio in %.2f s", max(0, len(audio) - 44) / 32_000,
             time.perf_counter() - t0)
    return clean_transcript(text)


# Whisper, sul silenzio o sul rumore, a volte "inventa" frasi tipiche dei sottotitoli: si scartano
HALLUCINATIONS = re.compile(r"^(?:sottotitoli\b.*|grazie (?:a tutti )?per (?:la visione|l'ascolto)\.?|"
                            r".*amara\.org.*|\.+|…)$", re.I)


def clean_transcript(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return "" if HALLUCINATIONS.match(t) else t


def spoken_text(text: str, limit: int = SPOKEN_MAX) -> str:
    """La versione da leggere ad alta voce: senza markdown, elenchi, link e codice; se è lunga, le prime frasi."""
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)                 # blocchi di codice
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)                     # link markdown → solo il testo
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"^\s*(?:#{1,6}\s*|[-*•]\s+|\d+[.)]\s+|>\s*)", "", t, flags=re.M)   # titoli, elenchi, citazioni
    t = re.sub(r"[*_~#|]+", "", t)
    t = re.sub(r"([.:;!?,…])\s*\n\s*", r"\1 ", t.strip())               # a capo dopo la punteggiatura: spazio
    t = re.sub(r"\s*\n\s*", ". ", t)                                    # altrimenti fine frase
    t = re.sub(r"\.\s*\.", ".", t)
    t = re.sub(r"\s+", " ", t).strip(" .")
    t = re.sub(r"\s*(?:Fonte|Fonti|Link)\s*:\s*(?=\.|$)", "", t, flags=re.I)   # resti di "Fonte: <link>"
    t = re.sub(r":\s*(?=\.|$)", "", t).strip(" .")
    if not t:
        return ""
    t += "."
    if len(t) <= limit:
        return t
    sentences = re.split(r"(?<=[.!?…])\s+", t)
    out = ""
    for s in sentences:
        if len(out) + len(s) + 1 > limit:
            break
        out = f"{out} {s}".strip()
    if not out:                               # una frase sola lunghissima: si taglia a una parola
        out = t[:limit].rsplit(" ", 1)[0] + "…"
    return out + " Le ho messo il resto in chat."
