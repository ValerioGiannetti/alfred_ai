"""Aggiornamento automatico dell'app Android: manifest, APK solo per la famiglia, annuncio una volta sola."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from alfred_agents.app_updates import AppUpdates


def publish(folder: Path, code: int, data: bytes = b"PK\x03\x04 apk finto", size: int | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "alfred.apk").write_bytes(data)
    (folder / "version.json").write_text(json.dumps({
        "versionCode": code, "versionName": f"1.0.{code}", "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data) if size is None else size, "notes": "Smistamento per ogni dominio"}))


def test_manifest_valido_e_apk_completo(tmp_path):
    up = AppUpdates(tmp_path)
    assert up.latest() is None                                   # niente pubblicato
    publish(tmp_path, 157)
    rel = up.latest()
    assert rel.version_code == 157 and rel.version_name == "1.0.157"
    assert rel.to_dict()["url"] == "/app/android/alfred.apk"
    publish(tmp_path, 158, size=999)                             # APK a metà: non si annuncia
    assert up.latest() is None
    (tmp_path / "version.json").write_text("{rotto")
    assert up.latest() is None


async def test_annuncio_una_volta_sola_anche_dopo_un_riavvio(tmp_path):
    publish(tmp_path, 157)
    seen = []

    async def announce(rel):
        seen.append(rel.version_code)

    async def run_once():
        task = asyncio.create_task(AppUpdates(tmp_path).watch(announce, interval=0.01))
        await asyncio.sleep(0.05)
        task.cancel()
    await run_once()
    await run_once()                                             # "riavvio del server": nessun doppione
    assert seen == [157]
    publish(tmp_path, 158)
    await run_once()
    assert seen == [157, 158]


def test_apk_solo_con_il_token_della_famiglia(tmp_path):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    token = "token-di-prova-aggiornamento"
    data = b"PK\x03\x04" + b"x" * 5000
    publish(tmp_path, 160, data)
    svc = SimpleNamespace(app_updates=AppUpdates(tmp_path), tasks=[])

    @asynccontextmanager
    async def services():
        yield Authenticator(f"{token_hash(token)}=fam1/marco"), svc

    with TestClient(rest_new.create_app(services)) as c:
        assert c.get("/app/android/latest.json").status_code == 401
        assert c.get("/app/android/alfred.apk", headers={"Authorization": "Bearer sbagliato"}).status_code == 401
        h = {"Authorization": f"Bearer {token}"}
        info = c.get("/app/android/latest.json", headers=h).json()
        assert info["versionCode"] == 160 and info["sha256"] == hashlib.sha256(data).hexdigest()
        r = c.get("/app/android/alfred.apk", headers=h)
        assert r.status_code == 200 and r.content == data
        assert r.headers["content-type"] == "application/vnd.android.package-archive"
        (tmp_path / "version.json").unlink()
        assert c.get("/app/android/latest.json", headers=h).status_code == 404
