"""Contatore dei consumi AI: token Groq a listino, secondi di GPU per l'endpoint nostro, resoconto."""
from __future__ import annotations

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from alfred_agents import usage
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn


def fake(n_in, n_out, model="openai/gpt-oss-120b", **meter_kw):
    msgs = iter([AIMessage("ok", usage_metadata={"input_tokens": n_in, "output_tokens": n_out,
                                                 "total_tokens": n_in + n_out},
                           response_metadata={"model_name": model})] * 5)
    return GenericFakeChatModel(messages=msgs, **meter_kw)


def test_listino_e_override(monkeypatch):
    c, known = usage.token_cost("openai/gpt-oss-120b", 1_000_000, 1_000_000)
    assert known and c == pytest.approx(0.33 + 0.71)
    c, known = usage.token_cost("modello/nuovo", 1_000_000, 0)
    assert not known and c == pytest.approx(0.33)
    monkeypatch.setenv("USAGE_PRICES", '{"modello/nuovo": [1, 2]}')
    assert usage.token_cost("modello/nuovo", 1_000_000, 1_000_000)[0] == pytest.approx(3)


async def test_conta_per_agente_utente_e_fornitore(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "METER", usage.UsageMeter())
    store = await Store(str(tmp_path / "a.db")).open()
    await usage.METER.setup(store.db)
    monkeypatch.setenv("LOCAL_LLM_GPU_HOURLY", "3600")          # 1 $ al secondo: conti facili
    monkeypatch.setenv("LOCAL_LLM_IDLE_S", "5")
    tok = current_turn.set(Turn(user_id="fam/marco"))
    try:
        trainer = create_agent(fake(20_000, 1_000, **usage.meter()), tools=[], system_prompt="x",
                               name="personal_trainer")
        await trainer.ainvoke({"messages": [HumanMessage("scheda")]})
        await trainer.ainvoke({"messages": [HumanMessage("ancora")]})
        router = fake(500, 50, model="llama-3.1-8b-instant", **usage.meter("smistamento"))
        await router.ainvoke("chi risponde?")
        local = create_agent(fake(9000, 800, model="meccanica", **usage.meter(provider="locale")), tools=[],
                             system_prompt="x", name="meccanica")
        await local.ainvoke({"messages": [HumanMessage("trave")]})
    finally:
        current_turn.reset(tok)
    r = await usage.METER.report(7)
    agents = {a["agent"]: a for a in r["byAgent"]}
    assert agents["personal_trainer"]["calls"] == 2 and agents["personal_trainer"]["tokensIn"] == 40_000
    assert agents["personal_trainer"]["cost"] == pytest.approx(2 * (20_000 * 0.33 + 1000 * 0.71) / 1e6, abs=1e-4)
    assert agents["smistamento"]["cost"] == pytest.approx((500 * 0.05 + 50 * 0.08) / 1e6, abs=1e-6)
    # endpoint nostro: secondi misurati + 5 s di attesa fatturata, a 1 $/s
    assert agents["meccanica"]["gpuSeconds"] >= 5 and agents["meccanica"]["cost"] >= 5
    assert {p["provider"] for p in r["byProvider"]} >= {"locale"}
    assert r["byUser"][0]["user_id"] == "fam/marco" and r["perMonth"] > 0
    assert "Proiezione" in usage.text_report(r)
    mine = await usage.METER.report(7, "altro_utente")
    assert mine["total"] == 0
    await store.close()


def test_consumi_via_websocket_e_rest(tmp_path):
    from contextlib import asynccontextmanager

    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    from alfred_agents.config import Settings
    from alfred_agents.graph import build_graph
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider
    from test_backend import ROOT, FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory, connect, send

    @asynccontextmanager
    async def services():
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=f"{token_hash('t1')}=fam/marco")
        store = await Store(settings.db_path).open()
        meter = usage.UsageMeter()
        await meter.setup(store.db)
        await meter.record("fam/marco", {"lc_agent_name": "personal_trainer"}, "openai/gpt-oss-120b", 10_000, 500, 2.0)
        old, usage.METER = usage.METER, meter
        registry = SkillRegistry(settings.skills_dir)
        graph = build_graph(FakeBrain(), registry, history_kept=8, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, FakeMemory(), registry, FakeBrain(), graph,
                            ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()])),
                            FakeAnalyzer())
        try:
            yield Authenticator(settings.users), svc
        finally:
            usage.METER = old
            await store.close()

    with TestClient(rest_new.create_app(services)) as client:
        with connect(client, "t1") as ws:
            send(ws, "usage.request", {"days": 7})
            for _ in range(20):
                f = ws.receive_json()
                if f["type"] == "usage.data":
                    break
            r = f["payload"]
            assert r["calls"] == 1 and r["byAgent"][0]["label"] == "Personal Trainer"
        assert client.get("/usage").status_code == 401
        j = client.get("/usage?days=7", headers={"Authorization": "Bearer t1"}).json()
        assert j["total"] > 0 and j["byAgent"][0]["agent"] == "personal_trainer"
