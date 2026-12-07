"""Viaggi: dati condivisi in famiglia, itinerario, lista bagagli, documenti, briefing, messaggi trip.*."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import rest_new
from alfred_agents import travel_tools as tt
from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.briefing import BriefingBuilder, briefing_text
from alfred_agents.config import Settings
from alfred_agents.graph import build_graph
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import Turn, build_tools, current_turn
from alfred_agents.trips import Trips, doc_problems, packing_template
from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider

from test_backend import FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory, connect, send

ROOT = Path(__file__).resolve().parent.parent
TODAY = date.today()
D = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731


class FakeWeather:
    async def between(self, place, tz, start, end):
        days = []
        d = date.fromisoformat(start)
        while d.isoformat() <= end:
            days.append({"date": d.isoformat(), "desc": "pioggia", "tmin": 3, "tmax": 9, "rain_prob": 70})
            d += timedelta(days=1)
        return place.title(), days


def test_lista_bagagli_dalle_regole():
    beach = dict(packing_template(6, ["mare"], abroad=True, tmin=22, tmax=31, flight=True))
    texts = [t for _, t in packing_template(6, ["mare"], abroad=True, tmin=22, tmax=31, flight=True)]
    assert "Costume ×2" in texts and "Crema solare" in texts and "Adattatore per le prese" in texts
    assert any("Passaporto" in t for t in texts) and "Intimo ×7" in texts
    assert "Giacca pesante" not in texts and beach
    cold = [t for _, t in packing_template(2, ["città"], tmin=2, tmax=8, rain=True)]
    assert "Giacca pesante" in cold and "Ombrello o k-way" in cold and "Patente" in cold  # in auto


def test_passaporto_sei_mesi():
    trip = {"end_date": "2027-03-10", "abroad": True}
    docs = [{"member": "Valerio", "kind": "passaporto", "expires": "2027-06-01"},
            {"member": "Anna", "kind": "carta d'identità", "expires": "2027-03-01"},
            {"member": "Luca", "kind": "passaporto", "expires": "2030-01-01"}]
    probs = doc_problems(docs, trip)
    assert len(probs) == 2 and "6 mesi" in probs[0] and "prima del rientro" in probs[1]


@pytest.fixture
async def tr(tmp_path):
    store = await Store(str(tmp_path / "t.db")).open()
    t = Trips(store.db)
    await t.setup()
    yield t, store
    await store.close()


async def test_viaggio_itinerario_e_lista(tr):
    t, _ = tr
    tid = await t.create("fam", "Val d'Orcia", "Pienza", D(5), D(7), style=["città", "relax"])
    with pytest.raises(ValueError):
        await t.add_items("fam", tid, [{"day": D(9), "title": "Fuori date"}])
    await t.add_items("fam", tid, [{"day": D(5), "time": "15:00", "title": "Pienza", "kind": "attività"},
                                   {"day": D(6), "time": "10:00", "title": "Bagno Vignoni"}])
    await t.add_items("fam", tid, [{"day": D(6), "title": "Montalcino"}], replace_days=True)
    n = await t.checklist_add("fam", tid, [("Bagaglio", "Ombrello"), ("Bagaglio", "ombrello"), ("Documenti", "CI")])
    assert n == 2
    full = await t.get("fam", tid)
    assert [i["title"] for i in full["items"]] == ["Pienza", "Montalcino"]
    assert full["checklist"][0]["category"] == "Documenti"
    assert await t.get("altra", tid) is None                      # altre famiglie non vedono
    assert not await t.checklist_set("altra", tid, full["checklist"][0]["id"], True)
    up = await t.upcoming("fam", TODAY, 14)
    assert up[0]["days_left"] == 5 and up[0]["todo"] == 2
    await t.update("fam", tid, status="cancelled")
    assert await t.list_trips("fam") == []


async def test_tool_viaggi(tr):
    t, store = tr
    tt.configure(trips=t, weather=FakeWeather())
    turn = Turn(user_id="fam_marco", profile={}, household="fam", tz="Europe/Rome")
    tok = current_turn.set(turn)
    try:
        await t.doc_set("fam", "io", "passaporto", D(60), None)   # tabella vecchia, ormai solo migrazione
        out = await tt.trip_create.ainvoke({"title": "Londra", "destination": "Londra", "start_date": D(3),
                                            "end_date": D(6), "abroad": True, "style": ["città"],
                                            "transport": "volo FCO-LHR"})
        assert "id=1" in out and "ATTENZIONE" in out and turn.trips_changed
        assert "passato" in await tt.trip_create.ainvoke({"title": "x", "destination": "x", "start_date": D(-2),
                                                          "end_date": D(1)})
        out = await tt.trip_packing.ainvoke({"trip_id": 1, "extra": ["Biglietti British Museum"]})
        assert "3–9°C" in out and "possibile pioggia" in out
        view = await tt.trip_view.ainvoke({"trip_id": 1})
        assert "Documenti:" in view and "Lista: 0/" in view
        texts = [c["text"] for c in (await t.get("fam", 1))["checklist"]]
        assert "Giacca pesante" in texts and "Biglietti British Museum" in texts
        assert any("Liquidi" in x for x in texts)
        assert "Pioggia" in (await tt.trip_weather.ainvoke({"trip_id": 1})).title()
        out = await tt.trip_add_items.ainvoke({"trip_id": 1, "items": [
            {"day": D(4), "time": "10:00", "title": "British Museum", "kind": "attività"}]})
        assert "1 tappe" in out
        assert "Londra" in await tt.trips_list.ainvoke({})
        assert "aggiornato" in await tt.trip_update.ainvoke({"trip_id": 1, "lodging": "Hotel a Bloomsbury"})
    finally:
        current_turn.reset(tok)


async def test_briefing_viaggio(tr):
    t, store = tr
    tid = await t.create("fam", "Neve", "Cortina", D(1), D(4), style=["neve"])
    await t.checklist_add("fam", tid, [("Bagaglio", "Scarponi")])
    b = BriefingBuilder(store, None, FakeWeather(), "Roma", trips=t)
    text = briefing_text(await b.build("fam_marco", "oggi", "Europe/Rome"))
    assert "Neve (Cortina) domani" in text and "1 cose" in text and "Meteo a destinazione" in text


def test_tool_viaggi_registrati():
    tools = build_tools(SkillRegistry(ROOT / "skills"))
    names = {x.name for x in tools["viaggi"]}
    assert {"trip_create", "trip_packing", "search_concierge", "propose_calendar_event"} <= names


# --------------------------------------------------------------------------- trip.* via WebSocket
@pytest.fixture
def fam_env(tmp_path):
    @asynccontextmanager
    async def services():
        users = ",".join(f"{token_hash(tok)}={u}" for tok, u in (("t1", "fam/marco"), ("t2", "fam/anna")))
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=users)
        store = await Store(settings.db_path).open()
        trips = Trips(store.db)
        await trips.setup()
        tid = await trips.create("fam", "Roma", "Roma", D(2), D(3))
        await trips.checklist_add("fam", tid, [("Bagaglio", "Ombrello")])
        registry = SkillRegistry(settings.skills_dir)
        concierge = ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()]))
        build_tools(registry, concierge, trips=trips)
        graph = build_graph(FakeBrain(), registry, history_kept=8, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, FakeMemory(), registry, FakeBrain(), graph, concierge, FakeAnalyzer(),
                            trips=trips)
        yield Authenticator(settings.users), svc
        await store.close()

    with TestClient(rest_new.create_app(services)) as client:
        yield client


def next_of(ws, type_, limit=20):
    for _ in range(limit):
        f = ws.receive_json()
        if f["type"] == type_:
            return f
    raise AssertionError(type_)


def test_viaggi_condivisi(fam_env):
    with connect(fam_env, "t1") as marco, connect(fam_env, "t2") as anna:
        send(marco, "trip.request", {})
        trip = next_of(marco, "trip.data")["payload"]["trips"][0]
        assert trip["title"] == "Roma" and trip["checklist"][0]["text"] == "Ombrello"
        send(marco, "trip.update", {"op": "check", "tripId": trip["id"], "id": trip["checklist"][0]["id"]})
        got = next_of(anna, "trip.data")["payload"]["trips"][0]
        assert got["checklist"][0]["checked"] is True
        next_of(marco, "trip.data")
        send(anna, "trip.update", {"op": "add_check", "tripId": trip["id"], "text": "Caricabatterie"})
        assert len(next_of(marco, "trip.data")["payload"]["trips"][0]["checklist"]) == 2
        next_of(anna, "trip.data")
        send(marco, "trip.update", {"op": "check", "tripId": 999, "id": 1})
        assert next_of(marco, "error")["payload"]["code"] == "not_found"
        send(marco, "trip.update", {"op": "cancel_trip", "tripId": trip["id"]})
        assert next_of(anna, "trip.data")["payload"]["trips"] == []
