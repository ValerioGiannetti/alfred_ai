"""Test end-to-end del backend con il protocollo dell'app, senza rete: il Brain (Groq) è finto.

Copre: autenticazione 4401, chat con ack/typing/reply, esperti in parallelo, piani strutturati → plan.data,
conferma e rifiuto, modifica di un giorno con lo stesso id, card del concierge passate dal tool, proposta di
prenotazione con consenso, foto del cibo, sessione del coach, apprendimento del profilo, messaggi duplicati.
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.brain import Assignment, ExpertResult, Learned, MemoryItem, ProfilePatch, Route
from alfred_agents.config import Settings
from alfred_agents.graph import build_graph
from alfred_agents.memory import NullMemory
from alfred_agents.plans import DayOut, ExpertOut, PlanItemOut, PlanOut
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import build_tools, propose_booking, search_concierge
from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider
from alfred_food.schemas import FoodItemOut, FoodResultOut
import rest_new

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "token-di-prova-marco"
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def nutrition_plan(dinner: str = "Salmone 150 g, patate 200 g") -> PlanOut:
    def day(d):
        return DayOut(day=d, items=[
            PlanItemOut(time="7:30", title="Colazione", detail="Avena 60 g, yogurt 150 g", kcal=450, protein_g=25),
            PlanItemOut(time="13:00", title="Pranzo", detail="Riso 80 g, pollo 150 g", kcal=700),
            PlanItemOut(time="16:30", title="Spuntino", detail="Mela, noci 15 g", kcal=200),
            PlanItemOut(time="20:00", title="Cena", detail=dinner, kcal=650),
        ])
    return PlanOut(title="Ricomposizione", target_kcal=2000, protein_g=150, carbs_g=200, fat_g=65,
                   days=[day(d) for d in DAYS])


def training_plan() -> PlanOut:
    days = []
    for d in DAYS:
        if d in ("MON", "WED", "FRI"):
            days.append(DayOut(day=d, title="Total body", items=[
                PlanItemOut(time="18:30", title="Riscaldamento", duration_min=8),
                PlanItemOut(time="18:40", title="Goblet squat", exercise="squat", sets=4, reps=10, rest_sec=90),
                PlanItemOut(title="Plank", exercise="plank", sets=3, hold_sec=40, rest_sec=45),
            ]))
        else:
            days.append(DayOut(day=d, title="Riposo", items=[]))
    return PlanOut(title="Forza base", days=days)


class FakeBrain:
    def __init__(self):
        self.ctx: dict[str, str] = {}
        self.history_len: dict[str, int] = {}
        self.learned_calls = 0

    @staticmethod
    def _last(history) -> str:
        return next(str(m.content) for m in reversed(history) if isinstance(m, HumanMessage))

    async def route(self, history, ctx):
        t = self._last(history).lower()
        if "prenota" in t or "ristorante" in t or "tour" in t:
            return Route(assignments=[Assignment(expert="concierge", task="cerca/prenota")])
        if "piano completo" in t:
            return Route(assignments=[Assignment(expert="nutritionist", task="piano"),
                                      Assignment(expert="personal_trainer", task="scheda")])
        if "cena" in t or "dieta" in t:
            return Route(assignments=[Assignment(expert="nutritionist", task="pasti")])
        if "esplodi" in t:
            return Route(assignments=[Assignment(expert="personal_trainer", task="errore")])
        return Route()

    async def run_expert(self, name, task, history, ctx):
        self.ctx[name] = ctx
        self.history_len[name] = len(history)
        t = self._last(history).lower()
        if name == "concierge":
            if "prenota" in t:
                out = await propose_booking.ainvoke({"card_id": "c1", "date": "2026-12-05", "time": "20:30",
                                                     "party_size": 2})
                return ExpertResult(name, "Concierge", "Ho preparato la proposta: confermala nell'app.",
                                    domain="concierge", out=None) if "Proposta pronta" in out else \
                    ExpertResult(name, "Concierge", out, domain="concierge")
            if "val d'orcia" in t:
                await search_concierge.ainvoke({"city": "Val d'Orcia", "type": "experience", "query": "tour"})
                return ExpertResult(name, "Concierge", "Ecco i tour.", domain="concierge")
            await search_concierge.ainvoke({"city": "qui" if " qui" in t else "Roma", "type": "restaurant",
                                            "query": "sushi"})
            return ExpertResult(name, "Concierge", "Ti propongo Sushi Roma.", domain="concierge")
        if name == "personal_trainer" and "esplodi" in t:
            raise RuntimeError("boom")
        await asyncio.sleep(0.3)  # per verificare il parallelo
        if name == "nutritionist":
            if "cena di martedì" in t:
                out = ExpertOut(message="Ho cambiato la cena di martedì.", plan_action="update",
                                replace_days=[DayOut(day="TUE", items=[
                                    PlanItemOut(time="20:00", title="Cena", detail="Orata 200 g", kcal=600)])])
            else:
                out = ExpertOut(message="Ecco il piano, confermalo nell'app.", plan_action="create",
                                plan=nutrition_plan())
            return ExpertResult(name, "Nutrizionista", out.message, "nutrition", out.plan_action, out.model_dump())
        out = ExpertOut(message="Ecco la scheda.", plan_action="create", plan=training_plan())
        return ExpertResult(name, "Personal Trainer", out.message, "training", "create", out.model_dump())

    async def chat(self, history, ctx):
        self.ctx["alfred"] = ctx
        return "Ciao Marco, come posso aiutarti?"

    async def learn(self, user_text, reply, profile, today=None):
        self.learned_calls += 1
        if "peso" in user_text:
            return Learned(profile=ProfilePatch(weight_kg=78, allergies=["arachidi"]),
                           memories=[MemoryItem(text="Preferisce cenare presto", domain="nutrition", kind="preference")])
        return Learned()

    async def coach(self, session, summary):
        return "Ottima profondità, tieni il busto più dritto."

    async def exercise(self, title, detail, profile):
        from alfred_agents.plans import ExerciseOut
        self.exercises = getattr(self, "exercises", 0) + 1
        return ExerciseOut(title=title, muscles=["quadricipiti", "glutei"], setup=["Piedi alla larghezza delle spalle"],
                           steps=["Scendi come per sederti", "Risali spingendo sui talloni"],
                           mistakes=["Ginocchia che entrano"], easier="Squat alla sedia",
                           safety=["Ginocchio: scendi solo fino a dove non fa male"] if "ginocchio" in profile else [])

    async def recipe(self, title, detail, kcal, profile):
        from alfred_agents.plans import RecipeIngredient, RecipeOut
        self.recipes = getattr(self, "recipes", 0) + 1
        return RecipeOut(title=title, servings=1, minutes=10,
                         ingredients=[RecipeIngredient(name="Avena", quantity="60 g")],
                         steps=["Porta a bollore il latte vegetale", "Aggiungi l'avena e cuoci 5 minuti"],
                         tips=["Si prepara anche la sera prima"])


class FakeConciergeService:
    def __init__(self):
        self._cards: dict[str, dict] = {}
        self.calls = 0

    async def search(self, card_type=None, city=None, query=None, center=None):
        self.calls += 1
        self.last = {"city": city, "center": center}
        cards = [{"id": "c1", "type": "restaurant", "title": "Sushi Roma", "rating": 4.6, "price": "€€",
                  "actionUrl": "https://sushiroma.example", "bookable": True}]
        for c in cards:
            self._cards[c["id"]] = c
        return {"cards": cards, "city": city}

    def card(self, card_id):
        return self._cards.get(card_id)

    async def aclose(self):
        pass


class FakeAnalyzer:
    async def analyze(self, request_id, payload):
        return FoodResultOut(requestId=request_id, items=[FoodItemOut(name="Pizza margherita", grams=300, kcal=800)],
                             totalKcal=800)

    async def aclose(self):
        pass


class FakeMemory(NullMemory):
    enabled = True

    def __init__(self):
        self.saved: list[tuple] = []

    async def remember(self, user_id, text, domain="general", kind="fact", sensitivity="normal"):
        self.saved.append((user_id, text, domain))
        return "id"

    async def recall(self, user_id, query, domain=None, k=4):
        return [{"text": t} for u, t, d in self.saved if u == user_id][:k]


@pytest.fixture
def env(tmp_path):
    brain = FakeBrain()
    memory = FakeMemory()
    holder = {}

    @asynccontextmanager
    async def services():
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=f"{token_hash(TOKEN)}=fam1/marco",
                            memory_learning=True)
        store = await Store(settings.db_path).open()
        registry = SkillRegistry(settings.skills_dir)
        concierge = ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()]))
        build_tools(registry, concierge)
        graph = build_graph(brain, registry, history_kept=8, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, memory, registry, brain, graph, concierge, FakeAnalyzer())
        holder["svc"] = svc
        yield Authenticator(settings.users), svc
        await store.close()

    app = rest_new.create_app(services)
    with TestClient(app) as client:
        yield client, brain, memory, holder


def connect(client, token=TOKEN):
    return client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {token}"})


def send(ws, type_, payload, id_=None):
    ws.send_text(json.dumps({"type": type_, "id": id_ or f"m-{time.time_ns()}", "ts": 0, "payload": payload}))


def until_idle(ws, limit=40):
    """Legge i frame fino alla fine del turno (typing false)."""
    frames = []
    for _ in range(limit):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == "chat.typing" and f["payload"].get("typing") is False:
            break
    return frames


def of(frames, type_):
    return [f for f in frames if f["type"] == type_]


def test_token_non_valido_chiude_con_4401(env):
    client, *_ = env
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect) as e:
        with connect(client, "sbagliato") as ws:
            ws.receive_text()
    assert e.value.code == 4401


def test_saluto_risponde_alfred_senza_piani(env):
    client, brain, *_ = env
    with connect(client) as ws:
        send(ws, "chat.message", {"text": "ciao Alfred"}, "msg-1")
        frames = until_idle(ws)
    assert frames[0] == {**frames[0], "type": "chat.ack", "payload": {"id": "msg-1"}}
    replies = of(frames, "chat.reply")
    assert len(replies) == 1 and replies[0]["payload"]["agent"] == "Alfred"
    assert replies[0]["payload"]["replyTo"] == "msg-1"
    assert not of(frames, "plan.data")  # un saluto non genera più un piano
    assert "## Oggi" in brain.ctx["alfred"] and "## Profilo" in brain.ctx["alfred"]


def test_piano_completo_in_parallelo_e_conferma(env):
    client, brain, _, holder = env
    with connect(client) as ws:
        t0 = time.perf_counter()
        send(ws, "chat.message", {"text": "Fammi un piano completo dieta e allenamento"})
        frames = until_idle(ws)
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.55, f"gli esperti non lavorano in parallelo ({elapsed:.2f}s)"
        typing_agents = {f["payload"].get("agent") for f in of(frames, "chat.typing")}
        assert {"Nutrizionista", "Personal Trainer"} <= typing_agents
        agents = [f["payload"]["agent"] for f in of(frames, "chat.reply")]
        assert agents == ["Nutrizionista", "Personal Trainer"]
        plans = {f["payload"]["domain"]: f["payload"] for f in of(frames, "plan.data")}
        nut, tr = plans["nutrition"], plans["training"]
        assert nut["status"] == "proposed" and len(nut["days"]) == 7
        from datetime import date as _d
        assert nut["startDate"] > _d.today().isoformat() or nut["startDate"] == _d.today().isoformat()
        mon = nut["days"][0]
        assert mon["day"] == "MON" and mon["items"][0]["time"] == "07:30"
        assert mon["items"][0]["tag"] == "450 kcal" and "P 25 g" in mon["items"][0]["detail"]
        assert mon["summary"].startswith("≈ 2000 kcal")
        squat = tr["days"][0]["items"][1]
        assert squat["exercise"] == "squat" and squat["tag"] == "4x10" and squat["kcal"] > 0
        assert "time" not in squat and squat["notify"] is False  # un solo promemoria per sessione
        assert tr["days"][0]["items"][0]["time"] == "18:30"
        assert tr["days"][0]["items"][2]["tag"] == "3x40s"

        send(ws, "plan.confirm", {"domain": "nutrition", "planId": nut["id"], "accepted": True, "reminders": []})
        send(ws, "plan.request", {"domain": "nutrition"})
        f = ws.receive_json()
        assert f["type"] == "plan.data" and f["payload"]["id"] == nut["id"] and f["payload"]["status"] == "active"

        send(ws, "plan.confirm", {"domain": "training", "planId": tr["id"], "accepted": False})
        f = ws.receive_json()
        assert f["type"] == "chat.reply" and f["payload"]["agent"] == "Personal Trainer"

        # modifica mirata: stesso id, programma attivo → l'app aggiorna senza chiedere
        send(ws, "chat.message", {"text": "Cambia la cena di martedì"})
        frames = until_idle(ws)
        upd = of(frames, "plan.data")[0]["payload"]
        assert upd["id"] == nut["id"] and upd["status"] == "active"
        tue = next(d for d in upd["days"] if d["day"] == "TUE")
        assert len(tue["items"]) == 1 and tue["items"][0]["detail"] == "Orata 200 g"
        wed = next(d for d in upd["days"] if d["day"] == "WED")
        assert len(wed["items"]) == 4  # gli altri giorni restano com'erano
        assert "Programma attuale (attivo" in brain.ctx["nutritionist"]

        # elimina dal pulsante dell'app: sparisce, plan.deleted, poi plan.empty alla richiesta
        send(ws, "plan.delete", {"domain": "nutrition"})
        f = ws.receive_json()
        assert f["type"] == "plan.deleted" and f["payload"]["domain"] == "nutrition"
        send(ws, "plan.request", {"domain": "nutrition"})
        assert ws.receive_json()["type"] == "plan.empty"


def test_concierge_card_e_prenotazione_con_consenso(env):
    client, *_ = env
    with connect(client) as ws:
        send(ws, "chat.message", {"text": "Trovami un ristorante di sushi"})
        frames = until_idle(ws)
        cards = of(frames, "concierge.cards")[0]["payload"]
        assert cards["cards"][0]["id"] == "c1" and cards["city"] == "Roma"
        assert of(frames, "chat.reply")[0]["payload"]["agent"] == "Concierge"

        send(ws, "chat.message", {"text": "Prenota il primo per sabato alle 20:30"})
        frames = until_idle(ws)
        prop = of(frames, "concierge.booking.proposal")[0]["payload"]
        assert prop["requiresConsent"] is True and prop["cardId"] == "c1"

        send(ws, "concierge.book.confirm", {"proposalId": prop["proposalId"], "consent": True})
        res = ws.receive_json()
        assert res["type"] == "concierge.booking.result" and res["payload"]["status"] == "handoff"


def test_foto_coach_e_apprendimento(env):
    client, brain, memory, holder = env
    with connect(client) as ws:
        send(ws, "food.analyze", {"image": "x"}, "req-1")
        f = ws.receive_json()
        assert f["type"] == "food.result" and f["payload"]["requestId"] == "req-1"

        send(ws, "workout.session", {"sessionId": "s1", "date": "2026-11-30", "title": "Squat", "exercise": "squat",
                                     "startedAt": 0, "endedAt": 300000, "durationSec": 300,
                                     "sets": [{"setIndex": 0, "reps": 10, "durationSec": 40}]})
        f = ws.receive_json()
        assert f["type"] == "workout.result" and "busto" in f["payload"]["feedback"]

        send(ws, "chat.message", {"text": "Il mio peso è 78 kg e sono allergico alle arachidi"})
        until_idle(ws)
    svc = holder["svc"]

    async def check():
        for _ in range(50):
            if memory.saved:
                break
            await asyncio.sleep(0.02)
        return await svc.store.profile("fam1_marco"), await svc.store.habits_summary("fam1_marco")
    profile, habits = client.portal.call(check)
    assert profile["weight_kg"] == 78 and profile["allergies"] == ["arachidi"]
    assert memory.saved[0][1] == "Preferisce cenare presto"
    assert "Sessioni con il coach: 1" in habits


def test_duplicati_errori_e_cronologia(env):
    client, brain, *_ = env
    with connect(client) as ws:
        send(ws, "chat.message", {"text": "ciao"}, "dup")
        until_idle(ws)
        send(ws, "chat.message", {"text": "ciao"}, "dup")  # ritrasmissione dell'app
        f = ws.receive_json()
        assert f["type"] == "chat.ack"
        send(ws, "ping", {})
        assert ws.receive_json()["type"] == "pong"  # niente secondo turno: il prossimo frame è il pong

        send(ws, "chat.message", {"text": "esplodi"})
        frames = until_idle(ws)
        assert "Non riesco" in of(frames, "chat.reply")[0]["payload"]["text"]

        ws.send_text("non json")
        assert ws.receive_json()["payload"]["code"] == "bad_request"
        send(ws, "tipo.sconosciuto", {})
        assert ws.receive_json()["payload"]["code"] == "unsupported"

        for i in range(6):  # cronologia tagliata a history_kept=8
            send(ws, "chat.message", {"text": f"messaggio numero {i}"})
            until_idle(ws)
        send(ws, "chat.message", {"text": "Cambia la cena di stasera"})
        until_idle(ws)
    assert brain.history_len["nutritionist"] <= 8 + 1  # 8 salvati + il messaggio corrente


def test_ricetta_del_pasto_con_cache(env):
    client, brain, *_ = env
    with connect(client) as ws:
        send(ws, "recipe.request", {"title": "Porridge", "detail": "Avena 60 g, latte di soia 200 ml", "kcal": 400},
             "r1")
        f = ws.receive_json()
        assert f["type"] == "recipe.data" and f["payload"]["requestId"] == "r1"
        assert f["payload"]["steps"][1].startswith("Aggiungi") and f["payload"]["ingredients"][0]["quantity"] == "60 g"
        send(ws, "recipe.request", {"title": "Porridge", "detail": "Avena 60 g, latte di soia 200 ml"}, "r2")
        f = ws.receive_json()
        assert f["payload"]["requestId"] == "r2" and brain.recipes == 1  # seconda volta dalla cache
        send(ws, "recipe.request", {"title": ""}, "r3")
        assert ws.receive_json()["payload"]["code"] == "bad_request"


def test_concierge_cerca_nella_zona_richiesta(env):
    client, *_ = env
    with connect(client) as ws:
        send(ws, "chat.message", {"text": "Organizzami un tour in Val d'Orcia"})
        frames = until_idle(ws)
        cards = of(frames, "concierge.cards")[0]["payload"]
        assert cards["city"] == "Val d'Orcia"  # non più Roma per default


def test_luogo_obbligatorio_nello_schema():
    from alfred_agents.tools import search_concierge
    schema = search_concierge.args_schema.model_json_schema()
    assert "city" in schema["required"]



def test_piano_assente_e_proposta_non_attiva(env):
    client, *_ = env
    with connect(client) as ws:
        send(ws, "plan.request", {"domain": "nutrition"})
        f = ws.receive_json()
        assert f == {**f, "type": "plan.empty", "payload": {"domain": "nutrition"}}  # niente caricamento infinito
        send(ws, "chat.message", {"text": "Fammi un piano completo"})
        plans = {p["payload"]["domain"]: p["payload"] for p in of(until_idle(ws), "plan.data")}
        send(ws, "plan.request", {"domain": "training"})
        f = ws.receive_json()
        assert f["type"] == "plan.data" and f["payload"]["status"] == "proposed"   # mai attivo senza conferma
        assert f["payload"]["id"] == plans["training"]["id"]


def test_posizione_nel_contesto_e_nella_ricerca(env):
    client, brain, _, holder = env
    with connect(client) as ws:
        send(ws, "device.location", {"lat": 43.0767, "lng": 11.6788, "city": "Pienza"})
        send(ws, "chat.message", {"text": "Trovami un ristorante qui"})
        frames = until_idle(ws)
    assert "## Posizione attuale" in brain.ctx["concierge"] and "Pienza" in brain.ctx["concierge"]
    svc = holder["svc"]
    # "qui" → si cerca a Pienza, attorno alla posizione del telefono
    assert svc.concierge.service.last == {"city": "Pienza", "center": (43.077, 11.679)}


def test_spiegazione_esercizio_con_cache(env):
    client, brain, _, _ = env
    with connect(client) as ws:
        send(ws, "exercise.request", {"title": "Squat", "detail": "4x10"}, "ex1")
        f = ws.receive_json()
        while f["type"] != "exercise.data":
            f = ws.receive_json()
        p = f["payload"]
        assert p["requestId"] == "ex1" and p["muscles"] == ["quadricipiti", "glutei"] and p["easier"]
        send(ws, "exercise.request", {"title": "Squat", "detail": "4x10"}, "ex2")
        f = ws.receive_json()
        while f["type"] != "exercise.data":
            f = ws.receive_json()
        assert f["payload"]["requestId"] == "ex2" and brain.exercises == 1   # dalla cache
        send(ws, "exercise.request", {"title": ""}, "ex3")
        f = ws.receive_json()
        while f["type"] != "error":
            f = ws.receive_json()
        assert f["payload"]["domain"] == "exercise"


async def test_cronologia_della_chat_per_l_app():
    """Riaprendo l'app la chat torna: ultimi messaggi dal grafo, con etichetta dell'agent e orario se c'è."""
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry

    msgs = [HumanMessage(content="cosa cucino stasera?", id="m1", additional_kwargs={"ts": 1000}),
            AIMessage(content="Frittata di zucchine: …", name="cuoco", id="a1", additional_kwargs={"ts": 2000}),
            AIMessage(content="Buongiorno!", name="proattivo", id="a2"),
            SystemMessage(content="interno", id="s1"),
            AIMessage(content="", name="cuoco", id="a3")]

    class Graph:
        async def aget_state(self, config):
            assert config["configurable"]["thread_id"] == "fam_marco"
            return SimpleNamespace(values={"messages": msgs})

    sent = []

    class Conn:
        user = SimpleNamespace(id="fam_marco")

        async def send(self, env):
            sent.append(env)

    svc = SimpleNamespace(graph=Graph(), registry=SkillRegistry(Path(__file__).resolve().parent.parent / "skills"))
    await AlfredService.on_chat_history(svc, Conn())
    env = sent[0]
    assert env["type"] == "chat.history"
    out = env["payload"]["messages"]
    assert [(m["id"], m["fromMe"], m["agent"], m["ts"]) for m in out] == [
        ("m1", True, None, 1000), ("a1", False, "Cuoco", 2000), ("a2", False, "Alfred", 0)]


async def test_cronologia_solo_di_oggi_e_precedenti():
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage, HumanMessage
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    msgs = [HumanMessage(content="vecchio senza ora", id="v0"),
            HumanMessage(content="ieri", id="y1", additional_kwargs={"ts": 1_000}),
            AIMessage(content="risposta di ieri", name="cuoco", id="y2", additional_kwargs={"ts": 1_500}),
            HumanMessage(content="oggi", id="t1", additional_kwargs={"ts": 5_000}),
            AIMessage(content="risposta di oggi", name="cuoco", id="t2", additional_kwargs={"ts": 5_500})]

    class Graph:
        async def aget_state(self, config):
            return SimpleNamespace(values={"messages": msgs})

    sent = []

    class Conn:
        user = SimpleNamespace(id="fam_marco")

        async def send(self, env):
            sent.append(env["payload"])

    svc = SimpleNamespace(graph=Graph(), registry=SkillRegistry(Path(__file__).resolve().parent.parent / "skills"))
    await AlfredService.on_chat_history(svc, Conn(), since=5_000)
    assert [m["id"] for m in sent[-1]["messages"]] == ["t1", "t2"] and sent[-1]["hasMore"]
    await AlfredService.on_chat_history(svc, Conn(), before=5_000, limit=20)
    assert [m["id"] for m in sent[-1]["messages"]] == ["v0", "y1", "y2"] and not sent[-1]["hasMore"]
    await AlfredService.on_chat_history(svc, Conn(), before=5_000, limit=2)
    assert [m["id"] for m in sent[-1]["messages"]] == ["y1", "y2"] and sent[-1]["hasMore"]


async def test_nuova_conversazione_svuota_la_cronologia():
    """Su un grafo LangGraph vero (checkpointer in memoria): via i messaggi, il resto dello stato resta."""
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.checkpoint.memory import MemorySaver
    from alfred_agents.graph import build_graph
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    graph = build_graph(brain=None, registry=reg, checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": "fam_marco"}}
    await graph.aupdate_state(cfg, {"messages": [HumanMessage(content="ciao", id="a"),
                                                 AIMessage(content="ciao!", id="b")]}, as_node="finish")
    assert len((await graph.aget_state(cfg)).values["messages"]) == 2
    out = []

    class Hub:
        async def broadcast(self, uid, env):
            out.append((uid, env["type"]))

    svc = SimpleNamespace(graph=graph, hub=Hub())
    await AlfredService.on_chat_clear(svc, SimpleNamespace(user=SimpleNamespace(id="fam_marco")))
    assert (await graph.aget_state(cfg)).values["messages"] == []
    assert out == [("fam_marco", "chat.cleared")]
    other = {"configurable": {"thread_id": "fam_giulia"}}
    assert not (await graph.aget_state(other)).values   # gli altri utenti non toccati


async def test_stesso_id_tra_risposta_e_cronologia():
    """Grafo vero: la risposta che va all'app e quella salvata in cronologia hanno lo stesso id e un orario,
    così riaprendo l'app (coda + cronologia di oggi) lo stesso messaggio non compare due volte."""
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.checkpoint.memory import MemorySaver
    from alfred_agents.graph import RESET, build_graph
    from alfred_agents.skills import SkillRegistry

    class FakeBrain:
        async def route(self, messages, ctx):
            return SimpleNamespace(assignments=[])

        async def chat(self, messages, ctx):
            return "[ROUTER] Ciao Valerio!"

    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    graph = build_graph(brain=FakeBrain(), registry=reg, checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": "fam_marco"}}
    out = await graph.ainvoke({"messages": [HumanMessage(content="ciao", id="m1")], "ctx": "", "results": RESET},
                              cfg)
    r = out["results"][-1]
    ai = [m for m in (await graph.aget_state(cfg)).values["messages"] if isinstance(m, AIMessage)][-1]
    assert r["id"] and ai.id == r["id"] and ai.additional_kwargs["ts"] > 0
    assert r["message"] == ai.content == "Ciao Valerio!"          # etichetta tolta in entrambi


async def test_briefing_stesso_id_in_chat_e_cronologia():
    from types import SimpleNamespace
    from alfred_agents.service import AlfredService
    sent, saved = [], []

    class Hub:
        async def broadcast(self, uid, env):
            sent.append(env)

    class Graph:
        async def aupdate_state(self, cfg, values, as_node):
            saved.extend(values["messages"])

    class Briefing:
        async def build(self, uid, kind, tz):
            return {"kind": kind, "now": "2026-12-04 07:30", "tz": tz, "target_day": "Venerdì 2026-12-04",
                    "target": "2026-12-04"}

    class Brain:
        async def compose(self, skill, instruction, data):
            return "Buongiorno!"

    async def push(*a, **k):
        return True

    svc = SimpleNamespace(briefing=Briefing(), brain=Brain(), hub=Hub(), graph=Graph(), push=push,
                          registry=SimpleNamespace(label=lambda n: "Briefing"))
    await AlfredService.deliver_briefing(svc, "fam_marco", "mattino", "Europe/Rome")
    assert saved[0].id == sent[0]["id"] and saved[0].additional_kwargs["ts"] == sent[0]["ts"]


def test_ricordi_con_la_data_nel_contesto():
    from alfred_agents.service import _mem_line
    import time as _t
    ts = int(_t.mktime((2026, 11, 28, 12, 0, 0, 0, 0, -1)) * 1000)
    assert _mem_line({"text": "Ha un colloquio da Acme", "ts": ts}) == "(salvato il 28/11/2026) Ha un colloquio da Acme"
    assert "data sconosciuta" in _mem_line({"text": "x"})


async def test_eventi_vecchi_non_tornano():
    """Un evento salvato più di un mese fa non torna nel contesto; preferenze e fatti sì."""
    import time as _t
    from types import SimpleNamespace
    from alfred_agents.memory import EVENT_TTL_DAYS, Memory
    now = _t.time() * 1000
    old = now - (EVENT_TTL_DAYS + 5) * 86_400_000
    pts = [SimpleNamespace(id=1, score=0.9, payload={"text": "Il 1/10 colloquio", "kind": "event", "ts": old}),
           SimpleNamespace(id=2, score=0.8, payload={"text": "Preferisce la sera", "kind": "preference", "ts": old}),
           SimpleNamespace(id=3, score=0.7, payload={"text": "Ieri dentista", "kind": "event", "ts": now})]

    class Client:
        async def query_points(self, *a, **k):
            return SimpleNamespace(points=pts)

    from qdrant_client import models

    class Embedder:
        async def dense(self, texts):
            return [[0.1]]

        async def sparse_query(self, text):
            return models.SparseVector(indices=[1], values=[1.0])

    m = object.__new__(Memory)
    m.client, m.collection, m.embedder = Client(), "x", Embedder()
    texts = [r["text"] for r in await m.recall("fam_marco", "colloquio", k=5)]
    assert "Il 1/10 colloquio" not in texts and "Preferisce la sera" in texts and "Ieri dentista" in texts
