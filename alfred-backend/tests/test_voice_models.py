"""Modelli vocali serviti dal server (voice_models.py): download una volta, manifest, endpoint solo famiglia."""
from __future__ import annotations

import hashlib
import io
import zipfile
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from alfred_agents.voice_models import MODELS, VoiceModels


def fake_zip(version: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(f"{version}/am/final.mdl", b"modello" * 100)
        z.writestr(f"{version}/conf/model.conf", "x")
    return b.getvalue()


def source(calls: list, broken: str | None = None):
    def handler(req: httpx.Request):
        version = req.url.path.rsplit("/", 1)[-1].removesuffix(".zip")
        calls.append(version)
        if version == broken:
            return httpx.Response(200, content=b"non uno zip")
        return httpx.Response(200, content=fake_zip(version))
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_scarica_una_volta_e_manifest(tmp_path):
    calls = []
    vm = VoiceModels(tmp_path, http=source(calls))
    assert vm.manifest() == []
    assert sorted(await vm.ensure()) == sorted(MODELS)
    m = {x["name"]: x for x in vm.manifest()}
    assert set(m) == set(MODELS)
    data = vm.path("model-it").read_bytes()
    assert m["model-it"]["sha256"] == hashlib.sha256(data).hexdigest() and m["model-it"]["size"] == len(data)
    assert m["model-it"]["url"] == "/voice/models/model-it.zip" and m["model-it"]["version"] == MODELS["model-it"]
    assert await vm.ensure() == [] and len(calls) == 3                     # già presenti: niente download


async def test_zip_sbagliato_scartato(tmp_path):
    vm = VoiceModels(tmp_path, http=source([], broken=MODELS["model-en"]))
    done = await vm.ensure()
    assert "model-en" not in done and {x["name"] for x in vm.manifest()} == {"model-it", "model-spk"}
    assert not list(tmp_path.glob("*.part"))


async def test_endpoint(tmp_path):
    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    vm = VoiceModels(tmp_path, http=source([]))
    await vm.ensure()
    tok = "token-modelli"

    @asynccontextmanager
    async def services():
        yield Authenticator(f"{token_hash(tok)}=fam1/marco"), SimpleNamespace(voice_models=vm, tasks=[])

    with TestClient(rest_new.create_app(services)) as c:
        h = {"Authorization": f"Bearer {tok}"}
        assert c.get("/voice/models").status_code == 401
        assert len(c.get("/voice/models", headers=h).json()["models"]) == 3
        r = c.get("/voice/models/model-spk.zip", headers=h)
        assert r.status_code == 200 and r.content == vm.path("model-spk").read_bytes()
        assert c.get("/voice/models/model-spk.zip").status_code == 401
        assert c.get("/voice/models/..%2Fsegreto.zip", headers=h).status_code == 404
        assert c.get("/voice/models/model-xx.zip", headers=h).status_code == 404
