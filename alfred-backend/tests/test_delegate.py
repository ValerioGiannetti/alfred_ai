"""Alfred ingaggia un esperto in background e la risposta arriva davvero (anche se Alfred promette senza ingaggiare).

Percorso completo con il protocollo dell'app e un Brain finto: il router non sceglie nessuno, Alfred risponde
«ho ingaggiato DevOps…», poi arriva il messaggio di DevOps, che finisce anche nella cronologia.
"""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import rest_new
from alfred_agents import delegate as delegate_mod
from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.brain import ExpertResult, Learned, Route
from alfred_agents.config import Settings
from alfred_agents.graph import build_graph
from alfred_agents.memory import NullMemory
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import Turn, build_tools, current_turn

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "token-di-prova-marco"


class Brain:
    """Il router non sceglie mai nessuno; Alfred ingaggia (o promette e basta, a seconda del messaggio)."""

    def __init__(self):
        self.expert_calls: list[tuple[str, str, int]] = []
        self.fail = False

    @staticmethod
    def _last(history) -> str:
        return next(str(m.content) for m in reversed(history) if isinstance(m, HumanMessage))

    async def route(self, history, ctx):
        return Route()

    async def chat(self, history, ctx):
        t = self._last(history).lower()
        if "ingaggia" in t:
            out = await delegate_mod.ingaggia_esperto.ainvoke({"esperto": "DevOps", "compito": "quali container "
                                                                                              "sono fermi"})
            assert "ingaggiato" in out
            return "Ho ingaggiato DevOps, signore: tra poco la risposta."
        if "promessa" in t:     # il vecchio errore: promette senza ingaggiare
            return "Serve il DevOps, che li sta già controllando: le arriverà la risposta."
        return "Buongiorno, signore."

    async def run_expert(self, name, task, history, ctx):
        self.expert_calls.append((name, task, len(history)))
        if self.fail:
            raise RuntimeError("docker non raggiungibile")
        return ExpertResult(name, "DevOps", "Fermi: practiko (exited 2 ore fa). Gli altri sono attivi.",
                            domain="devops")

    async def learn(self, *a, **k):
        return Learned()


@pytest.fixture
def env(tmp_path):
    brain = Brain()
    holder = {}

    @asynccontextmanager
    async def services():
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=f"{token_hash(TOKEN)}=fam1/marco",
                            memory_learning=False)
        store = await Store(settings.db_path).open()
        registry = SkillRegistry(settings.skills_dir)
        build_tools(registry, None)
        graph = build_graph(brain, registry, history_kept=20, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, NullMemory(), registry, brain, graph)
        delegate_mod.configure(svc.delegate, {n: sk.label for n, sk in registry.experts.items()})
        holder["svc"], holder["tmp"] = svc, tmp_path
        yield Authenticator(settings.users), svc
        delegate_mod.configure(None)
        await store.close()

    app = rest_new.create_app(services)
    with TestClient(app) as client:
        yield client, brain, holder


def send(ws, text):
    ws.send_text(json.dumps({"type": "chat.message", "id": f"m-{time.time_ns()}", "ts": 0,
                             "payload": {"text": text}}))


def replies_until(ws, n, limit=60):
    """Legge i frame finché non sono arrivate n risposte in chat (e il typing successivo è finito)."""
    got, frames = [], []
    for _ in range(limit):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == "chat.reply":
            got.append(f["payload"])
        if len(got) >= n and f["type"] == "chat.typing" and f["payload"].get("typing") is False:
            break
    return got, frames


def test_alfred_ingaggia_devops_e_la_risposta_arriva(env):
    client, brain, holder = env
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        send(ws, "Quali container si sono fermati? ingaggia chi serve")
        got, frames = replies_until(ws, 2)
    assert got[0]["agent"] == "Alfred" and "ingaggiato DevOps" in got[0]["text"]
    assert got[1]["agent"] == "DevOps" and "practiko" in got[1]["text"]
    # mentre lavora, l'app vede "DevOps sta scrivendo…"
    assert any(f["type"] == "chat.typing" and f["payload"].get("agent") == "DevOps" for f in frames)
    # l'esperto è partito dall'ultima domanda dell'utente, non dal «ho ingaggiato…» di Alfred
    name, task, hist = brain.expert_calls[0]
    assert name == "devops" and task == "quali container sono fermi"
    # la frase è diventata un esempio per il router
    learned = (holder["tmp"] / "router_seed_learned.jsonl").read_text(encoding="utf-8")
    assert "container" in learned and '"devops"' in learned


def test_promessa_senza_ingaggio_viene_mantenuta(env):
    client, brain, _ = env
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        send(ws, "Quali container si sono fermati? (promessa)")
        got, _ = replies_until(ws, 2)
    assert got[0]["agent"] == "Alfred"
    assert got[1]["agent"] == "DevOps" and "practiko" in got[1]["text"]
    assert [c[0] for c in brain.expert_calls] == ["devops"]


def test_esperto_che_fallisce_manda_comunque_un_messaggio(env):
    client, brain, _ = env
    brain.fail = True
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        send(ws, "Quali container si sono fermati? ingaggia chi serve")
        got, _ = replies_until(ws, 2)
    assert got[1]["agent"] == "DevOps" and "Non riesco a completare" in got[1]["text"]


def test_saluto_non_ingaggia_nessuno(env):
    client, brain, _ = env
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        send(ws, "Buongiorno Alfred, tutto bene?")
        got, _ = replies_until(ws, 1)
    assert got[0]["agent"] == "Alfred" and brain.expert_calls == []


async def test_strumento_nome_doppioni_e_limite():
    calls = []

    async def runner(uid, expert, task, text):
        calls.append(expert)
    delegate_mod.configure(runner, {"devops": "DevOps", "agenda": "Agenda", "comunicazioni": "Comunicazioni",
                                    "nutritionist": "Nutrizionista"})
    token = current_turn.set(Turn(user_id="fam1_marco", user_text="controlla il server"))
    try:
        ing = delegate_mod.ingaggia_esperto
        assert "ingaggiato" in await ing.ainvoke({"esperto": "DevOps", "compito": "stato"})
        assert "già al lavoro" in await ing.ainvoke({"esperto": "devops", "compito": "stato"})
        assert "ingaggiato" in await ing.ainvoke({"esperto": "posta", "compito": "email"})   # alias
        assert "non ingaggiare altri" in await ing.ainvoke({"esperto": "agenda", "compito": "x"})
        assert "Nessun esperto «meteo»" in await ing.ainvoke({"esperto": "meteo", "compito": "x"})
        assert delegate_mod.resolve("Nutrizionista") == delegate_mod.resolve("dieta") == "nutritionist"
    finally:
        current_turn.reset(token)
        delegate_mod.configure(None)
    assert calls == ["devops", "comunicazioni"]


def test_passo_di_un_obiettivo_arriva_in_chat_e_in_cronologia(env):
    """Obiettivi (goals.py): il passo gira in background con l'esperto giusto e arriva in chat come messaggio."""
    from alfred_agents import goals as gm
    client, brain, holder = env
    svc = holder["svc"]

    async def setup_and_tick():
        svc.goals = gm.GoalStore(svc.store.db)
        await svc.goals.setup()
        gid = await svc.goals.create("fam1_marco", "Server più robusto", "Backup e monitoraggio", None, [
            {"title": "Controllare i container", "expert": "devops", "instruction": "Elenca quelli fermi", "due": 0}])
        notes = []

        async def notify(uid, title, text):
            notes.append(title)
        runner = gm.GoalRunner(svc.goals, svc.run_goal_step, notify)
        await runner.tick()
        return gid, notes

    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        gid, notes = client.portal.call(setup_and_tick)
        got = []
        for _ in range(30):
            f = ws.receive_json()
            if f["type"] == "chat.reply":
                got.append(f["payload"])
                break
    assert got[0]["agent"] == "DevOps" and "🎯 Server più robusto" in got[0]["text"] and "practiko" in got[0]["text"]
    name, task, hist = brain.expert_calls[-1]
    assert name == "devops" and "ORA fai il passo 1" in task and hist == 1
    assert "Piano completato" in notes[0]
