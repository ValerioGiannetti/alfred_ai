"""Voce più naturale, lato server (voice.py): trascrizione con Whisper di Groq e versione parlata delle risposte."""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from alfred_agents import voice
from tests.test_delegate import TOKEN, env, replies_until  # noqa: F401


def test_versione_parlata_breve_e_pulita():
    assert voice.spoken_text("Domani **piove** al 80%.") == "Domani piove al 80%."
    md = "## Le notizie\n- Prima notizia importante\n- Seconda notizia\n\nFonte: https://ansa.it/x"
    out = voice.spoken_text(md)
    assert "#" not in out and "-" not in out and "http" not in out and "Prima notizia importante" in out
    assert voice.spoken_text("Ecco il codice:\n```python\nprint(1)\n```\nL'ho salvato nel progetto.") == \
        "Ecco il codice: L'ho salvato nel progetto."
    long = " ".join(f"Questa è la frase numero {i} della risposta." for i in range(30))
    out = voice.spoken_text(long)
    assert len(out) <= voice.SPOKEN_MAX + 40 and out.endswith("Le ho messo il resto in chat.")
    assert out.startswith("Questa è la frase numero 0")
    assert voice.spoken_text("") == ""
    one = "parola " * 100
    assert voice.spoken_text(one).endswith("… Le ho messo il resto in chat.")


def test_trascrizioni_inventate_scartate():
    assert voice.clean_transcript("  Che tempo   fa domani?  ") == "Che tempo fa domani?"
    assert voice.clean_transcript("Sottotitoli creati dalla comunità Amara.org") == ""
    assert voice.clean_transcript("Grazie per la visione.") == ""


def test_wav():
    pcm = b"\x00\x01" * 16000
    wav = voice.wav_from_pcm(pcm)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" and len(wav) == 44 + len(pcm)


async def test_trascrizione_con_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_prova")
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        body = req.content
        seen["model"] = b"whisper-large-v3-turbo" in body and b'name="language"' in body and b"\r\n\r\nit\r\n" in body
        seen["wav"] = b"RIFF" in body
        return httpx.Response(200, json={"text": " Aggiungi il latte alla lista della spesa. "})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
        text = await voice.transcribe(b"\x00\x00" * 20000, h)
    assert text == "Aggiungi il latte alla lista della spesa."
    assert seen == {"auth": "Bearer gsk_prova", "model": True, "wav": True}


def test_endpoint_solo_famiglia_e_limiti(monkeypatch):
    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    monkeypatch.setenv("GROQ_API_KEY", "gsk_prova")
    tok = "token-voce"

    async def fake(audio, http=None):
        return "che tempo fa"
    monkeypatch.setattr(voice, "transcribe", fake)

    @asynccontextmanager
    async def services():
        yield Authenticator(f"{token_hash(tok)}=fam1/marco"), SimpleNamespace(tasks=[])

    with TestClient(rest_new.create_app(services)) as c:
        audio = b"\x00\x00" * 16000
        assert c.post("/voice/transcribe", content=audio).status_code == 401
        h = {"Authorization": f"Bearer {tok}"}
        assert c.post("/voice/transcribe", content=audio, headers=h).json() == {"text": "che tempo fa"}
        assert c.post("/voice/transcribe", content=b"\x00" * 100, headers=h).json() == {"text": ""}
        assert c.post("/voice/transcribe", content=b"\x00" * (voice.MAX_AUDIO + 1), headers=h).status_code == 413
        monkeypatch.setenv("VOICE_STT", "off")
        assert c.post("/voice/transcribe", content=audio, headers=h).status_code == 503


def test_risposta_vocale_ha_la_versione_parlata(env):  # noqa: F811
    client, brain, _ = env
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        ws.send_text(json.dumps({"type": "chat.message", "id": f"m-{time.time_ns()}", "ts": 0,
                                 "payload": {"text": "Ciao Alfred", "source": "voice"}}))
        got, _ = replies_until(ws, 1)
        assert got[0]["speak"] == "Buongiorno, signore."
        ws.send_text(json.dumps({"type": "chat.message", "id": f"m-{time.time_ns()}", "ts": 0,
                                 "payload": {"text": "Ciao Alfred"}}))
        got, _ = replies_until(ws, 1)
        assert "speak" not in got[0]                          # scritto: niente versione parlata
