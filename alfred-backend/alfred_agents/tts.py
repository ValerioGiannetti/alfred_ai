"""Voce di Alfred generata sul server con Google Cloud Text-to-Speech (Chirp 3 HD o Neural2).

Il telefono divide quello che deve dire in frasi e chiede l'audio di una frase alla volta (POST /voice/tts): parla
appena è pronta la PRIMA frase, mentre scarica le successive. Se il server non risponde (rete, chiave, limite del
mese), il telefono usa la sua voce di Android: Alfred non resta mai muto.

- Voce: `GOOGLE_TTS_VOICE` (predefinita it-IT-Chirp3-HD-Charon, maschile); l'app può sceglierne un'altra italiana.
- Accesso: `GOOGLE_TTS_API_KEY` (chiave API con la sola "Cloud Text-to-Speech API"), oppure l'account di servizio
  di Firebase già configurato (FIREBASE_SERVICE_ACCOUNT) con l'ambito cloud-platform.
- Costi sotto controllo: caratteri contati per mese (`tts_usage.json`); oltre `TTS_MONTHLY_CHARS` (predefinito
  900.000) il server risponde 429 e il telefono usa la voce di Android fino al mese dopo.
- Cache su disco (`tts_cache/`): le frasi che si ripetono (saluti, "un momento, signore") non si pagano due volte.
  Al massimo `TTS_CACHE_MB` (200) MB, si tolgono prima i file usati meno di recente.
Spiegazione completa in alfred-backend/docs/VOCE.md.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
DEFAULT_VOICE = "it-IT-Chirp3-HD-Charon"
VOICE_RE = re.compile(r"^it-IT-[A-Za-z0-9-]{2,40}$")
MAX_TEXT = 600
# voci tra cui scegliere nell'app (Chirp 3 HD: le stesse 30 voci in tutte le lingue supportate)
VOICES = [
    {"name": "it-IT-Chirp3-HD-Charon", "label": "Charon", "gender": "M"},
    {"name": "it-IT-Chirp3-HD-Orus", "label": "Orus", "gender": "M"},
    {"name": "it-IT-Chirp3-HD-Iapetus", "label": "Iapetus", "gender": "M"},
    {"name": "it-IT-Chirp3-HD-Fenrir", "label": "Fenrir", "gender": "M"},
    {"name": "it-IT-Chirp3-HD-Kore", "label": "Kore", "gender": "F"},
    {"name": "it-IT-Chirp3-HD-Aoede", "label": "Aoede", "gender": "F"},
    {"name": "it-IT-Chirp3-HD-Leda", "label": "Leda", "gender": "F"},
]


class LimitReached(Exception):
    pass


class GoogleTTS:
    def __init__(self, folder: Path, api_key: str | None = None, sa=None, voice: str = DEFAULT_VOICE,
                 monthly_chars: int = 900_000, cache_mb: int = 200, http: httpx.AsyncClient | None = None,
                 clock=time.time):
        self.folder = Path(folder)
        self.cache = self.folder / "tts_cache"
        self.usage_file = self.folder / "tts_usage.json"
        self.api_key, self.sa, self.voice = api_key, sa, voice
        self.monthly_chars, self.cache_bytes = monthly_chars, cache_mb * 1024 * 1024
        self.http = http or httpx.AsyncClient(timeout=10)
        self.clock = clock

    @classmethod
    def from_env(cls, folder: Path) -> "GoogleTTS | None":
        key = os.getenv("GOOGLE_TTS_API_KEY") or None
        sa = None
        if not key and os.getenv("FIREBASE_SERVICE_ACCOUNT"):
            from .fcm import FcmSender

            class _CloudSA(FcmSender):
                scope = CLOUD_SCOPE
            sa = _CloudSA.from_env()
        if not key and sa is None:
            return None
        if os.getenv("VOICE_TTS", "google").lower() in ("off", "0", "false", "android"):
            return None
        return cls(folder, key, sa, os.getenv("GOOGLE_TTS_VOICE", DEFAULT_VOICE),
                   int(os.getenv("TTS_MONTHLY_CHARS", "900000")), int(os.getenv("TTS_CACHE_MB", "200")))

    # ---------------------------------------------------------------- consumi
    def _month(self) -> str:
        return datetime.fromtimestamp(self.clock()).strftime("%Y-%m")

    def usage(self) -> dict:
        try:
            u = json.loads(self.usage_file.read_text())
        except (OSError, ValueError):
            u = {}
        return u if u.get("month") == self._month() else {"month": self._month(), "chars": 0, "requests": 0,
                                                          "cached": 0}

    def _count(self, chars: int, cached: bool) -> None:
        u = self.usage()
        if cached:
            u["cached"] = u.get("cached", 0) + 1
        else:
            u["chars"] += chars
            u["requests"] += 1
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.usage_file.write_text(json.dumps(u))
        except OSError:
            log.warning("Consumi della voce non salvati")

    # ---------------------------------------------------------------- sintesi
    async def synth(self, text: str, voice: str | None = None, rate: float = 1.0) -> bytes:
        """MP3 della frase. Prima la cache; poi Google, se non si è superato il limite del mese."""
        text = re.sub(r"\s+", " ", text or "").strip()[:MAX_TEXT]
        if not text:
            raise ValueError("testo vuoto")
        voice = voice if voice and VOICE_RE.match(voice) else self.voice
        rate = min(2.0, max(0.5, float(rate or 1.0)))
        key = hashlib.sha256(f"{voice}|{rate:.2f}|{text}".encode()).hexdigest()
        f = self.cache / f"{key[:2]}/{key}.mp3"
        if f.is_file():
            os.utime(f)                             # usato adesso: resta in cache
            self._count(len(text), cached=True)
            return f.read_bytes()
        if self.usage()["chars"] + len(text) > self.monthly_chars:
            raise LimitReached(f"limite di {self.monthly_chars} caratteri al mese raggiunto")
        body = {"input": {"text": text}, "voice": {"languageCode": "it-IT", "name": voice},
                "audioConfig": {"audioEncoding": "MP3", "speakingRate": rate}}
        headers, params = {}, {}
        if self.api_key:
            params["key"] = self.api_key
        else:
            headers["Authorization"] = f"Bearer {await self.sa._access_token()}"
        r = await self.http.post(URL, json=body, params=params, headers=headers)
        if r.status_code >= 400:
            log.warning("Google TTS %s: %s", r.status_code, r.text[:200])
        r.raise_for_status()
        audio = base64.b64decode(r.json()["audioContent"])
        self._count(len(text), cached=False)
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(audio)
            self._prune()
        except OSError:
            log.warning("Cache della voce non scritta")
        return audio

    def _prune(self) -> None:
        files = [p for p in self.cache.rglob("*.mp3")]
        total = sum(p.stat().st_size for p in files)
        if total <= self.cache_bytes:
            return
        for p in sorted(files, key=lambda p: p.stat().st_mtime):
            total -= p.stat().st_size
            p.unlink(missing_ok=True)
            if total <= self.cache_bytes * 0.8:
                break

    async def aclose(self) -> None:
        await self.http.aclose()
