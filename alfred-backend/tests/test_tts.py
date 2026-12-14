"""Voce di Alfred dal server (tts.py): Google TTS, cache, limite mensile, endpoint solo per la famiglia."""
from __future__ import annotations

import base64
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from alfred_agents.tts import DEFAULT_VOICE, GoogleTTS, LimitReached


def google(calls: list, status: int = 200):
    def handler(req: httpx.Request):
        body = json.loads(req.content)
        calls.append({"body": body, "key": req.url.params.get("key"), "auth": req.headers.get("authorization")})
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "API disabilitata"}})
        return httpx.Response(200, json={"audioContent": base64.b64encode(b"ID3-mp3-" + body["input"]["text"].encode()).decode()})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_sintesi_cache_e_voce(tmp_path):
    calls = []
    t = GoogleTTS(tmp_path, api_key="AIza-prova", http=google(calls))
    a = await t.synth("Signore,  come posso aiutarla?")
    assert a == b"ID3-mp3-Signore, come posso aiutarla?"
    assert calls[0]["key"] == "AIza-prova" and calls[0]["body"]["voice"] == {"languageCode": "it-IT",
                                                                             "name": DEFAULT_VOICE}
    assert calls[0]["body"]["audioConfig"]["audioEncoding"] == "MP3"
    assert await t.synth("Signore, come posso aiutarla?") == a and len(calls) == 1          # dalla cache
    await t.synth("Un momento.", voice="it-IT-Chirp3-HD-Kore", rate=1.1)
    assert calls[1]["body"]["voice"]["name"] == "it-IT-Chirp3-HD-Kore"
    assert calls[1]["body"]["audioConfig"]["speakingRate"] == 1.1
    await t.synth("Un momento.", voice="en-US-qualcosa; DROP")                              # voce non valida
    assert calls[2]["body"]["voice"]["name"] == DEFAULT_VOICE
    u = t.usage()
    assert u["chars"] == len("Signore, come posso aiutarla?") + 2 * len("Un momento.") and u["cached"] == 1


async def test_limite_mensile(tmp_path):
    t = GoogleTTS(tmp_path, api_key="k", monthly_chars=20, http=google([]))
    await t.synth("Dieci car.")
    with pytest.raises(LimitReached):
        await t.synth("Questa frase supera il limite")
    assert await t.synth("Dieci car.")                          # in cache: si può ancora


async def test_cache_limitata(tmp_path):
    t = GoogleTTS(tmp_path, api_key="k", cache_mb=0, http=google([]))
    t.cache_bytes = 60
    for i in range(6):
        await t.synth(f"Frase numero {i} abbastanza lunga")
    files = list((tmp_path / "tts_cache").rglob("*.mp3"))
    assert 0 < len(files) < 6


async def test_account_di_servizio(tmp_path):
    calls = []

    class SA:
        async def _access_token(self):
            return "ya29.token"
    t = GoogleTTS(tmp_path, sa=SA(), http=google(calls))
    await t.synth("ciao")
    assert calls[0]["auth"] == "Bearer ya29.token" and calls[0]["key"] is None


def test_endpoint(tmp_path, monkeypatch):
    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    tok = "token-voce"
    t = GoogleTTS(tmp_path, api_key="k", monthly_chars=40, http=google([]))
    svc = SimpleNamespace(tts=t, tasks=[])

    @asynccontextmanager
    async def services():
        yield Authenticator(f"{token_hash(tok)}=fam1/marco"), svc

    with TestClient(rest_new.create_app(services)) as c:
        h = {"Authorization": f"Bearer {tok}"}
        assert c.post("/voice/tts", json={"text": "ciao"}).status_code == 401
        r = c.post("/voice/tts", json={"text": "Buongiorno signore."}, headers=h)
        assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
        assert c.post("/voice/tts", json={"text": ""}, headers=h).status_code == 400
        assert c.post("/voice/tts", json={"text": "x" * 700}, headers=h).status_code == 400
        assert c.post("/voice/tts", json={"text": "Una frase che supera il limite del mese"},
                      headers=h).status_code == 429
        info = c.get("/voice/tts/info", headers=h).json()
        assert info["enabled"] and info["usage"]["limit"] == 40 and any(v["gender"] == "F" for v in info["voices"])
        svc.tts = None
        assert c.post("/voice/tts", json={"text": "ciao"}, headers=h).status_code == 503
        assert c.get("/voice/tts/info", headers=h).json()["enabled"] is False
    svc.tts = GoogleTTS(tmp_path / "b", api_key="k", http=google([], status=403))
    with TestClient(rest_new.create_app(services)) as c:
        assert c.post("/voice/tts", json={"text": "ciao"}, headers=h).status_code == 502
