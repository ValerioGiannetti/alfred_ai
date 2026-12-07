"""Casa e vita quotidiana: lista della spesa condivisa, dispensa, scadenze di casa, finanze in sola lettura."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import rest_new
from alfred_agents import finance as fin
from alfred_agents import home_tools as ht
from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.briefing import briefing_text
from alfred_agents.config import Settings
from alfred_agents.finance import FinanceClient, eur
from alfred_agents.finance_mock import app as mock_app
from alfred_agents.graph import build_graph
from alfred_agents.household import Household, next_due, parse_ingredients
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import Turn, build_tools, current_turn
from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider

from test_backend import FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory, connect, send

ROOT = Path(__file__).resolve().parent.parent
T1, T2, T3 = "tok-marco", "tok-anna", "tok-altra"


# --------------------------------------------------------------------------- funzioni pure
def test_parser_e_ricorrenze():
    items = parse_ingredients("Porridge: fiocchi d'avena 60 g, latte 0,25 l e banana; 2 uova, sale q.b.")
    by = {i["name"]: i for i in items}
    assert by["Latte"]["qty"] == 250 and by["Latte"]["unit"] == "ml"
    assert by["Uova"]["qty"] == 2 and by["Uova"]["unit"] == "pz"
    assert "Banana" in by
    assert next_due(date(2026, 1, 31), "monthly", date(2026, 1, 31)) == date(2026, 2, 28)
    assert next_due(date(2026, 10, 1), "yearly", date(2027, 3, 1)) == date(2027, 10, 1)
    assert next_due(date(2026, 10, 1), "none", date(2026, 10, 1)) is None
    assert eur(-1234.5) == "-1.234,50 €"


@pytest.fixture
async def hh(tmp_path):
    store = await Store(str(tmp_path / "h.db")).open()
    h = Household(store.db)
    await h.setup()
    yield h, store
    await store.close()


async def test_spesa_unisce_quantita_e_dispensa(hh):
    h, _ = hh
    await h.shopping_add("fam", [{"name": "latte", "qty": 1, "unit": "l"}])
    await h.shopping_add("fam", [{"name": "Latte", "qty": 500, "unit": "ml"}, {"name": "mele"}])
    items = await h.shopping("fam")
    latte = next(i for i in items if i["name"].lower() == "latte")
    assert latte["qty"] == 1500 and latte["unit"] == "ml"
    assert len(items) == 2
    assert await h.shopping("altra") == []                   # ogni famiglia ha la sua lista
    await h.shopping_set_checked("fam", latte["id"], True)
    assert await h.shopping_remove("fam", checked_only=True) == 1
    assert [i["name"] for i in await h.shopping("fam")] == ["Mele"]


async def test_spesa_dal_piano_toglie_la_dispensa(hh):
    h, _ = hh
    start = date(2026, 12, 7)                                 # lunedì
    plan = {"startDate": start.isoformat(), "days": [
        {"day": "MON", "items": [{"time": "08:00", "title": "Colazione", "detail": "fiocchi d'avena 60 g, latte 200 ml"}]},
        {"day": "TUE", "items": [{"time": "08:00", "title": "Colazione", "detail": "fiocchi d'avena 60 g, 2 uova"}]}]}
    await h.pantry_set("fam", [{"name": "Fiocchi d'avena", "qty": 100, "unit": "g"}], "add")
    res = await h.shopping_from_plan("fam", plan, start, 7)
    got = {i["name"]: i for i in res["items"]}
    assert got["Fiocchi d'avena"]["qty"] == 20                # 120 g servono, 100 in dispensa
    assert got["Latte"]["qty"] == 200 and got["Uova"]["qty"] == 2
    # prima dell'inizio del programma non conta nulla
    none = await h.shopping_from_plan("fam", plan, start - timedelta(days=7), 7)
    assert none["items"] == []


async def test_scadenze_ricorrenti(hh):
    h, _ = hh
    today = date(2026, 11, 30)
    tid = await h.task_add("fam", "Revisione caldaia", "manutenzione", "2026-12-02", "yearly", None, None, 7)
    await h.task_add("fam", "Bolletta luce", "bolletta", "2027-01-20", "monthly", 80.0, None, 3)
    due = await h.tasks_due("fam", today)
    assert [d["title"] for d in due] == ["Revisione caldaia"] and due[0]["days_left"] == 2
    res = await h.task_done("fam", tid, today)
    assert res["next_due"] == "2027-12-02"
    assert await h.tasks_due("fam", today) == []


async def test_tool_spesa_e_casa(hh):
    h, store = hh
    ht.configure(household=h, store=store)
    turn = Turn(user_id="fam_marco", profile={}, household="fam", tz="Europe/Rome")
    tok = current_turn.set(turn)
    try:
        out = await ht.shopping_add.ainvoke({"items": [{"name": "Pane integrale", "qty": 500, "unit": "g"}]})
        assert "1 articoli" in out and turn.shopping_changed
        assert "Pane integrale" in await ht.shopping_list.ainvoke({})
        assert "programma alimentare attivo" in await ht.shopping_from_plan.ainvoke({"days": 7})
        out = await ht.home_task_add.ainvoke({"title": "Filtri condizionatore", "kind": "manutenzione",
                                              "due_date": "2027-04-01", "recurrence": "semiannual"})
        assert "id=" in out
        assert "Filtri condizionatore" in await ht.home_tasks.ainvoke({})
    finally:
        current_turn.reset(tok)


# --------------------------------------------------------------------------- finanze (contro il server finto)
def mock_client(token="demo", allowed=""):
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url="http://mock")
    return FinanceClient("http://mock/alfred/v1", token, allowed, http=http)


async def test_finanze_sola_lettura():
    c = mock_client(allowed="fam/marco")
    fin.configure(c)
    tok = current_turn.set(Turn(user_id="fam_marco", profile={}, household="fam", tz="Europe/Rome"))
    try:
        s = await fin.finance_summary.ainvoke({})
        assert "entrate 2.150,00 €" in s and "Budget Spesa" in s
        tx = await fin.finance_transactions.ainvoke({"q": "esselunga"})
        assert "2 movimenti" in tx
        assert "circa" in await fin.finance_subscriptions.ainvoke({})
        up = await fin.finance_upcoming.ainvoke({"days": 7})
        assert "Bolletta gas" in up and "Rata auto" not in up.split("Bolletta gas")[0]
    finally:
        current_turn.reset(tok)
    # un altro membro della famiglia non vede le finanze
    tok = current_turn.set(Turn(user_id="fam_anna", profile={}, household="fam"))
    try:
        assert "non sono condivise" in await fin.finance_summary.ainvoke({})
    finally:
        current_turn.reset(tok)
    await c.aclose()


async def test_finanze_errori():
    c = mock_client(token="sbagliato")
    fin.configure(c)
    tok = current_turn.set(Turn(user_id="fam_marco", profile={}))
    try:
        assert "token" in await fin.finance_summary.ainvoke({})
        fin.configure(FinanceClient("", ""))
        assert "non è ancora collegata" in await fin.finance_upcoming.ainvoke({})
    finally:
        current_turn.reset(tok)
        fin.configure(None)
    await c.aclose()


async def test_briefing_con_casa_e_pagamenti(hh):
    h, store = hh
    from alfred_agents.briefing import BriefingBuilder
    today = date.today()
    await h.task_add("fam", "Revisione caldaia", "manutenzione", (today + timedelta(days=1)).isoformat(), "yearly",
                     None, None, 3)
    await h.shopping_add("fam", [{"name": "Latte"}, {"name": "Uova"}])
    c = mock_client()
    b = BriefingBuilder(store, None, None, "Roma", h, c)
    data = await b.build("fam_marco", "mattino", "Europe/Rome")
    text = briefing_text(data)
    assert "Revisione caldaia" in text and "2 articoli" in text and "Bolletta gas" in text
    await c.aclose()


# --------------------------------------------------------------------------- lista condivisa via WebSocket
@pytest.fixture
def fam_env(tmp_path):
    @asynccontextmanager
    async def services():
        users = ",".join(f"{token_hash(t)}={u}" for t, u in ((T1, "fam/marco"), (T2, "fam/anna"), (T3, "altra/luca")))
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=users)
        store = await Store(settings.db_path).open()
        household = Household(store.db)
        await household.setup()
        registry = SkillRegistry(settings.skills_dir)
        concierge = ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()]))
        build_tools(registry, concierge, household=household, store=store)
        graph = build_graph(FakeBrain(), registry, history_kept=8, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, FakeMemory(), registry, FakeBrain(), graph, concierge, FakeAnalyzer(),
                            household=household)
        yield Authenticator(settings.users), svc
        await store.close()

    with TestClient(rest_new.create_app(services)) as client:
        yield client


def next_of(ws, type_, limit=20):
    for _ in range(limit):
        f = ws.receive_json()
        if f["type"] == type_:
            return f
    raise AssertionError(f"{type_} non arrivato")


def test_lista_condivisa_in_famiglia(fam_env):
    with connect(fam_env, T1) as marco, connect(fam_env, T2) as anna, connect(fam_env, T3) as luca:
        send(marco, "shopping.request", {})
        assert next_of(marco, "shopping.data")["payload"]["items"] == []
        send(marco, "shopping.update", {"op": "add", "name": "latte", "qty": 1, "unit": "l"})
        items = next_of(anna, "shopping.data")["payload"]["items"]     # arriva anche ad Anna
        assert items[0]["name"] == "Latte" and items[0]["category"]
        next_of(marco, "shopping.data")
        send(anna, "shopping.update", {"op": "check", "id": items[0]["id"]})
        assert next_of(marco, "shopping.data")["payload"]["items"][0]["checked"] is True
        next_of(anna, "shopping.data")
        send(luca, "shopping.request", {})                              # altra famiglia: lista vuota
        assert next_of(luca, "shopping.data")["payload"]["items"] == []
        send(marco, "shopping.update", {"op": "from_plan"})
        assert next_of(marco, "error")["payload"]["code"] == "no_plan"
        send(marco, "shopping.update", {"op": "boh"})
        assert next_of(marco, "error")["payload"]["code"] == "bad_request"


async def test_cuoco_con_e_senza_dieta(hh):
    h, store = hh
    ht.configure(household=h, store=store)
    turn = Turn(user_id="fam_marco", profile={"allergies": ["arachidi"], "diet": "vegetariano"}, household="fam",
                tz="Europe/Rome")
    tok = current_turn.set(turn)
    try:
        assert "dispensa è vuota" in await ht.pantry_for_recipes.ainvoke({})
        soon = (date.today() + timedelta(days=1)).isoformat()
        await h.pantry_set("fam", [{"name": "Zucchine", "qty": 400, "unit": "g", "expires": soon},
                                   {"name": "Uova", "qty": 4, "unit": "pz"}], "add")
        out = await ht.pantry_for_recipes.ainvoke({})
        assert "Nessuna dieta in corso" in out and "DA USARE PER PRIMI" in out and "Zucchine" in out
        assert "arachidi" in out and "vegetariano" in out
        # con un programma alimentare attivo: niente ricette libere, prossimo pasto e cosa manca
        from alfred_agents.plans import DAYS
        tomorrow = date.today() + timedelta(days=1)
        plan = {"startDate": date.today().isoformat(), "days": [
            {"day": DAYS[tomorrow.weekday()], "items": [{"time": "08:00", "title": "Colazione",
                                                        "detail": "2 uova, pane integrale 50 g"}]}]}
        await store.save_plan("fam_marco", "nutrition", "p1", "active", {}, plan)
        out = await ht.pantry_for_recipes.ainvoke({})
        assert out.startswith("DIETA IN CORSO") and "domani 08:00 Colazione" in out
        assert "MANCA in dispensa: Pane integrale" in out
        # programma confermato che inizia la settimana prossima: NON è una dieta in corso
        next_week = (date.today() + timedelta(days=6)).isoformat()
        await store.save_plan("fam_marco", "nutrition", "p1", "active", {}, {**plan, "startDate": next_week})
        out = await ht.pantry_for_recipes.ainvoke({})
        assert "DIETA IN CORSO" not in out and f"inizia il {next_week}" in out and "Zucchine" in out
    finally:
        current_turn.reset(tok)


def test_piano_confermato_mette_la_spesa(fam_env, tmp_path):
    from alfred_agents.plans import DayOut, PlanItemOut, PlanOut, to_app_plan
    tomorrow = date.today() + timedelta(days=1)
    src = PlanOut(title="Dieta", start_date=tomorrow.isoformat(), days=[
        DayOut(day=d, items=[PlanItemOut(time="08:00", title="Colazione", detail="fiocchi d'avena 50 g, latte 200 ml")])
        for d in ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")])
    app = to_app_plan(src, "nutrition", "nut1")
    with connect(fam_env, T1) as marco, connect(fam_env, T2) as anna:
        store = fam_env.app.state.alfred.store            # proposta salvata direttamente nello store
        fam_env.portal.call(store.save_plan, "fam_marco", "nutrition", "nut1", "proposed", src.model_dump(), app)
        send(marco, "plan.confirm", {"domain": "nutrition", "planId": "nut1", "accepted": True})
        items = next_of(anna, "shopping.data")["payload"]["items"]       # anche Anna vede la spesa
        names = {i["name"]: i for i in items}
        assert names["Fiocchi d'avena"]["qty"] == 350 and names["Latte"]["qty"] == 1400
        assert all(i["source"] == "piano" for i in items)
        reply = next_of(marco, "chat.reply")["payload"]
        assert reply["agent"] == "Spesa" and "2 ingredienti" in reply["text"]
