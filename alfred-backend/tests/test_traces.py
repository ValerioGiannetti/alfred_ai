"""Tracce, giudizi e modelli locali per esperto (con Groq di riserva)."""
from __future__ import annotations

from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, messages_from_dict

from alfred_agents.brain import make_trace
from alfred_agents.config import parse_expert_models
from alfred_agents.service import AlfredService
from alfred_agents.store import Store
from alfred_agents.traces import TraceStore, quality

import pytest

UID = "fam_valerio"


@pytest.fixture
async def ts(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    t = TraceStore(store.db)
    await t.setup()
    yield t
    await store.close()


def _trace(reply="Ecco la ricetta."):
    return make_trace("Sei il cuoco.", "cuoco", "qwen/qwen3.8-27b",
                      [HumanMessage(content="cosa cucino?"), AIMessage(content=reply)])


async def test_traccia_e_giudizi(ts):
    await ts.add("m1", UID, "cuoco", "cosa cucino?", "Ecco la ricetta.", _trace())
    await ts.add("m2", UID, "cuoco", "e per dolce?", "Tiramisù.", _trace("Tiramisù."))
    assert await ts.rate(UID, "m1", 1)
    assert not await ts.rate("altro_utente", "m2", -1)                 # solo sulle proprie risposte
    assert await ts.rate(UID, "m2", -1, "troppo zucchero")
    rows = await ts.rows()
    assert [quality(r) for r in rows] == ["good", "bad"] and rows[1]["comment"] == "troppo zucchero"
    assert rows[0]["prompt"] == "Sei il cuoco." and rows[0]["model"] == "qwen/qwen3.8-27b"
    msgs = messages_from_dict(rows[0]["messages"])                   # si ricostruiscono i messaggi originali
    assert isinstance(msgs[-1], AIMessage) and msgs[-1].content == "Ecco la ricetta."
    assert (await ts.stats())["cuoco"] == {"total": 2, "up": 1, "down": 1, "corrected": 0}


async def test_correzione_implicita(ts):
    await ts.add("m1", UID, "agenda", "sposta la riunione", "Spostata a lunedì.", _trace())
    assert await ts.mark_correction(UID, "Grazie mille") == 0
    assert await ts.mark_correction(UID, "No, intendevo martedì") == 1
    row = (await ts.rows())[0]
    assert row["signal"] == "corrected" and row["correction"] == "No, intendevo martedì" and quality(row) == "bad"
    # una correzione molto più tardi non tocca risposte vecchie
    assert await ts.mark_correction(UID, "no, sbagliato", now_ms=row["ts"] + 2 * 3600_000) == 0


async def test_disattivabile(tmp_path):
    store = await Store(str(tmp_path / "b.db")).open()
    t = TraceStore(store.db, enabled=False)
    await t.setup()
    await t.add("m1", UID, "cuoco", "x", "y", _trace())
    assert await t.rows() == []
    await store.close()


async def test_feedback_dall_app(ts):
    await ts.add("m1", UID, "cuoco", "x", "y", _trace())
    errors = []

    async def send(e):
        errors.append(e)

    results = []

    async def broadcast(uid, env):
        results.append(env)

    svc = SimpleNamespace(traces=ts, hub=SimpleNamespace(broadcast=broadcast))
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=send)
    await AlfredService.on_feedback(svc, conn, {"payload": {"id": "m1", "rating": -1, "comment": "lenta"}})
    assert (await ts.rows())[0]["rating"] == -1
    assert results[-1]["type"] == "chat.feedback.result" and results[-1]["payload"] == {"id": "m1", "rating": -1,
                                                                                        "ok": True}
    # risposta senza traccia (es. un errore): l'app lo sa e toglie il giudizio
    await AlfredService.on_feedback(svc, conn, {"payload": {"id": "zz", "rating": 1}})
    assert results[-1]["payload"]["ok"] is False
    assert await ts.ratings(UID, ["m1", "zz"]) == {"m1": -1}
    await AlfredService.on_feedback(svc, conn, {"payload": {"id": "m1", "rating": "boh"}})
    assert errors and errors[-1]["payload"]["code"] == "bad_request"
    await AlfredService.on_feedback(svc, conn, {"payload": {"id": "m1", "rating": 0}})   # giudizio tolto
    assert (await ts.rows())[0]["rating"] is None


def test_parse_expert_models():
    assert parse_expert_models('{"cuoco": "cuoco-v2", "alfred": "carattere"}') == {"cuoco": "cuoco-v2",
                                                                                  "alfred": "carattere"}
    assert parse_expert_models(" cuoco:cuoco , istruzione : scienze ,rotto") == {"cuoco": "cuoco",
                                                                                 "istruzione": "scienze"}
    assert parse_expert_models("") == {}


class _Agent:
    def __init__(self, reply=None, fail=None):
        self.reply, self.fail, self.calls = reply, fail, 0

    async def ainvoke(self, inp):
        self.calls += 1
        if self.fail:
            raise self.fail
        return {"messages": [*inp["messages"], AIMessage(content=self.reply)]}


async def test_modello_locale_con_riserva_groq():
    from alfred_agents.brain import GroqBrain
    b = object.__new__(GroqBrain)
    b.settings = SimpleNamespace(model="qwen/qwen3.8-27b")
    groq = _Agent("da Groq")
    b.local_agents, b.local_names = {"cuoco": _Agent("dal LoRA")}, {"cuoco": "local:cuoco"}
    res, model = await b._run_with_fallback("cuoco", groq, [HumanMessage(content="ciao")])
    assert res["messages"][-1].content == "dal LoRA" and model == "local:cuoco" and groq.calls == 0
    b.local_agents["cuoco"] = _Agent(fail=TimeoutError("server di casa spento"))
    res, model = await b._run_with_fallback("cuoco", groq, [HumanMessage(content="ciao")])
    assert res["messages"][-1].content == "da Groq" and model == "qwen/qwen3.8-27b"
    res, model = await b._run_with_fallback("agenda", groq, [HumanMessage(content="ciao")])  # senza LoRA
    assert model == "qwen/qwen3.8-27b"


async def test_tracce_salvate_dopo_il_turno(ts):
    svc = SimpleNamespace(traces=ts)
    results = [{"id": "r1", "name": "cuoco", "message": "Ricetta", "trace": _trace("Ricetta")},
               {"id": "r2", "name": "agenda", "message": "", "trace": _trace()},          # senza testo: no
               {"id": "r3", "name": "alfred", "message": "Ciao", "trace": None}]          # senza traccia: no
    await AlfredService._save_traces(svc, UID, "cosa cucino?", results)
    rows = await ts.rows()
    assert [r["id"] for r in rows] == ["r1"] and rows[0]["user_text"] == "cosa cucino?"
