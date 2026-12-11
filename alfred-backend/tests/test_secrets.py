"""Controllo delle chiavi: impronte, età, chiavi esposte, chiavi nei log — senza mai mostrare un valore."""
from __future__ import annotations

import time

from alfred_agents import secrets_audit as sa
from alfred_agents.store import Store

GROQ = "gsk_" + "A" * 40
QDRANT = "qdrant-segreta-123456"


class FakeDocker:
    enabled = True

    def __init__(self, logs):
        self._logs = logs

    async def containers(self):
        return [{"id": k, "name": k} for k in self._logs]

    async def logs(self, cid, tail=200, since_s=None):
        return self._logs[cid]


async def test_impronte_esposte_e_rotazione(tmp_path, monkeypatch):
    for n in sa.SECRET_NAMES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", GROQ)
    monkeypatch.setenv("QDRANT_API_KEY", QDRANT)
    store = await Store(str(tmp_path / "a.db")).open()
    audit = sa.SecretsAudit(store.db, rotate_days=180)
    await audit.setup()
    r = await audit.report()
    assert {k["name"] for k in r["keys"]} == {"GROQ_API_KEY", "QDRANT_API_KEY"}
    assert all(not k["due"] for k in r["keys"])
    text = sa.report_text(r)
    assert GROQ not in text and QDRANT not in text and sa.fingerprint(GROQ) in text

    assert await audit.mark_exposed(["Groq", "qdrant"]) == ["GROQ_API_KEY", "QDRANT_API_KEY"]
    probs = await audit.problems()
    assert any("Groq esposta" in p for p in probs) and any("Qdrant esposta" in p for p in probs)

    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "B" * 40)          # rotazione: impronta nuova, problema risolto
    probs = await audit.problems()
    assert not any("Groq" in p for p in probs) and any("Qdrant" in p for p in probs)

    await store.db.execute("UPDATE secret_fingerprints SET first_seen=? WHERE name='GROQ_API_KEY'",
                           (time.time() - 200 * 86400,))
    await store.db.commit()
    assert any("Groq non cambiata da 200 giorni" in p for p in await audit.problems())
    await store.close()


async def test_chiavi_nei_log(tmp_path, monkeypatch):
    for n in sa.SECRET_NAMES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("QDRANT_API_KEY", QDRANT)
    store = await Store(str(tmp_path / "a.db")).open()
    audit = sa.SecretsAudit(store.db)
    await audit.setup()
    docker = FakeDocker({"alfred": f"avvio... api_key={QDRANT}\nok", "web": "token ghp_" + "x" * 30,
                         "qdrant": "tutto normale"})
    r = await audit.report(docker, force_scan=True)
    assert r["leaks"]["alfred"] == {"QDRANT_API_KEY": 1}
    assert r["leaks"]["web"] == {"forma GitHub": 1} and "qdrant" not in r["leaks"]
    assert next(k for k in r["keys"] if k["name"] == "QDRANT_API_KEY")["in_logs"]
    text = sa.report_text(r)
    assert QDRANT not in text and "ghp_" not in text
    assert any("nei log" in p for p in await audit.problems(docker))
    await store.close()
