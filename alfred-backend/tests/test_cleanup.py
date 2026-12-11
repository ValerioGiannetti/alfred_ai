"""Pulizia del server: doppioni, orfani, vecchi, temporanei; cestino con recupero e scadenza."""
from __future__ import annotations

import os
import time

import pytest

from alfred_agents import cleanup as cl

NOW = time.time()


def _file(p, text, age_days=0.0):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    t = NOW - age_days * 86_400
    os.utime(p, (t, t))
    return p


@pytest.fixture
def tree(tmp_path):
    u = tmp_path / "fam_v"
    _file(u / "4-bracciale" / "README.md", "vivo")                    # progetto vivo: mai toccato
    _file(u / "9-vecchio" / "README.md", "eliminato dal database")    # orfano
    _file(u / ".tmp-4" / "x.md", "resto", age_days=1)                 # temporaneo
    os.utime(u / ".tmp-4", (NOW - 86_400, NOW - 86_400))
    _file(u / "ricerche" / "a.md", "stesso contenuto", age_days=10)
    _file(u / "ricerche" / "a-copia.md", "stesso contenuto", age_days=2)   # doppione (resta il più vecchio)
    _file(u / "scoperte" / "vecchia.md", "anni fa", age_days=400)     # vecchio
    _file(u / "ricerche" / "nuova.md", "recente", age_days=1)
    return tmp_path


async def _ids():
    return {"fam_v": {4}}


async def test_analisi_cestino_recupero_e_scadenza(tree):
    clock = [NOW]
    c = cl.Cleanup(tree, _ids, old_days=180, trash_days=30, clock=lambda: clock[0])
    rep = await c.scan()
    kinds = {x.kind: x for x in rep.candidates}
    assert set(kinds) == {"orphan", "temp", "duplicate", "old"}
    assert kinds["orphan"].path == "fam_v/9-vecchio" and kinds["temp"].path == "fam_v/.tmp-4"
    assert kinds["duplicate"].path == "fam_v/ricerche/a-copia.md" and "a.md" in kinds["duplicate"].reason
    assert kinds["old"].path == "fam_v/scoperte/vecchia.md"
    assert all("4-bracciale" not in x.path and "nuova.md" not in x.path for x in rep.candidates)
    assert "Posso liberare" in cl.report_text(rep)

    res = await c.trash(c.select(kinds=["orphan", "duplicate", "temp"]))
    assert res["moved"] == 3 and res["batch"]
    assert not (tree / "fam_v" / "9-vecchio").exists() and (tree / "fam_v" / "4-bracciale").exists()
    assert (tree / ".cestino" / res["batch"] / "fam_v" / "9-vecchio" / "README.md").exists()
    assert {x.kind for x in c.last.candidates} == {"old"}            # già spostati: tolti dall'elenco
    assert (await c.scan()).candidates[0].kind == "old"              # il cestino non viene rianalizzato

    back = await c.restore(res["batch"])
    assert back["restored"] == 3 and (tree / "fam_v" / "9-vecchio" / "README.md").exists()
    assert c.batches() == []

    await c.scan()
    res = await c.trash(c.select(kinds=["orphan"]))
    assert c.batches()[0]["count"] == 1
    assert (await c.purge())["batches"] == 0                          # non ancora scaduto
    clock[0] += 31 * 86_400
    assert (await c.purge())["batches"] == 1 and c.batches() == []
    assert await c.restore("../../etc") == {"restored": 0, "skipped": []}


async def test_memoria_vecchia_di_qdrant():
    qc = pytest.importorskip("qdrant_client")
    from qdrant_client import models

    client = qc.AsyncQdrantClient(location=":memory:")
    await client.create_collection("alfred_memories", vectors_config=models.VectorParams(size=2,
                                   distance=models.Distance.COSINE))

    class Mem:
        enabled = True
        collection = "alfred_memories_768"
    Mem.client = client
    c = cl.Cleanup(None, _ids, memory=Mem(), memory_base="alfred_memories")
    rep = await c.scan()
    assert [x.kind for x in rep.candidates] == ["collection"]


async def test_tool_solo_admin_e_card(tree):
    from alfred_agents import assistant_tools as at
    from alfred_agents.actions import ActionManager
    from alfred_agents.tools import Turn, current_turn
    c = cl.Cleanup(tree, _ids)
    cl.configure(c, lambda uid: uid == "fam_v")
    actions = ActionManager()
    at.configure(actions=actions)
    try:
        t = Turn(user_id="altro", household="fam")
        tok = current_turn.set(t)
        assert "riservata" in await cl.cleanup_scan.ainvoke({})
        current_turn.reset(tok)
        t = Turn(user_id="fam_v", household="fam")
        tok = current_turn.set(t)
        assert "Prima fai l'analisi" in await cl.cleanup_trash.ainvoke({"kinds": ["temp"]})
        text = await cl.cleanup_scan.ainvoke({})
        assert "doppioni" in text and "[" in text
        assert "Proposta mostrata" in await cl.cleanup_trash.ainvoke({"kinds": ["temp", "orphan"]})
        current_turn.reset(tok)
        p = t.proposals[0]["payload"]
        assert p["kind"] == "files.delete" and (tree / "fam_v" / "9-vecchio").exists()   # niente prima del sì
        act, res = await actions.confirm(p["proposalId"], "fam_v", True)
        assert res["status"] == "done" and "cestino" in res["message"]
        assert not (tree / "fam_v" / "9-vecchio").exists()
    finally:
        cl.configure(None)


async def test_cancellare_file_non_e_autorizzabile(tmp_path):
    import aiosqlite

    from alfred_agents.autonomy import Autonomy
    db = await aiosqlite.connect(tmp_path / "a.db")
    a = Autonomy(db)
    await a.setup()
    with pytest.raises(ValueError):
        await a.grant("u", "files.delete", {})
    await db.close()
