"""Dispensa: scadenze stimate, "ho fatto la spesa", codici a barre (Open Food Facts simulato), messaggi pantry.*."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

import rest_new
from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.briefing import BriefingBuilder, briefing_text
from alfred_agents.config import Settings
from alfred_agents.graph import build_graph
from alfred_agents.household import Household, estimate_expiry
from alfred_agents.products import Products, parse_quantity
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import build_tools
from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider

from test_backend import FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory, connect, send

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 11, 30)


def off_mock(calls):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        assert "Alfred" in req.headers["user-agent"]
        if "8000500310427" in req.url.path:
            return httpx.Response(200, json={"status": 1, "product": {
                "product_name": "Latte UHT parzialmente scremato", "brands": "Granarolo,Altro", "quantity": "1 l",
                "categories_tags": ["en:dairies", "en:milks", "en:uht-milks"]}})
        if "8076809513388" in req.url.path:
            return httpx.Response(200, json={"status": 1, "product": {
                "product_name_it": "Fusilli n.98", "product_name": "Fusilli", "quantity": "500 g",
                "categories_tags": ["en:pastas"]}})
        return httpx.Response(404, json={"status": 0, "status_verbose": "product not found"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_quantita_e_stime():
    assert parse_quantity("1 l") == (1000, "ml") and parse_quantity("6 x 125 g") == (750, "g")
    assert parse_quantity("500gr") == (500, "g") and parse_quantity("6 uova") == (6, "pz")
    assert estimate_expiry("Latte", TODAY) == "2026-12-06"
    assert estimate_expiry("Latte", TODAY, "uht milks") == "2027-02-28"
    assert estimate_expiry("Detersivo", TODAY) is None


@pytest.fixture
async def db(tmp_path):
    store = await Store(str(tmp_path / "p.db")).open()
    h = Household(store.db)
    await h.setup()
    await h.setup()                       # la migrazione delle colonne è idempotente
    yield h, store
    await store.close()


async def test_codice_a_barre_e_memoria_della_famiglia(db):
    h, store = db
    calls = []
    p = Products(store=store, http=off_mock(calls))
    r = await p.lookup("8000500310427", "fam", TODAY)
    assert r["found"] and r["name"] == "Latte UHT parzialmente scremato" and r["brand"] == "Granarolo"
    assert r["qty"] == 1000 and r["unit"] == "ml" and r["category"] == "Latticini e alternative"
    assert r["shelf_days"] == 90                       # UHT, non latte fresco
    await p.lookup("8000500310427", "fam", TODAY)
    assert len(calls) == 1                             # dalla cache
    pasta = await p.lookup("8076809513388", "fam", TODAY)
    assert pasta["name"] == "Fusilli n.98" and pasta["shelf_days"] == 365
    missing = await p.lookup("8000000000001", "fam", TODAY)
    assert missing["found"] is False
    await p.remember("fam", "8000000000001", "Sugo della nonna", 400, "g")
    mine = await p.lookup("8000000000001", "fam", TODAY)
    assert mine["found"] and mine["source"] == "famiglia" and mine["name"] == "Sugo della nonna"
    assert (await p.lookup("12", "fam"))["found"] is False
    await p.aclose()


async def test_ho_fatto_la_spesa_e_scadenze(db):
    h, _ = db
    await h.shopping_add("fam", [{"name": "Latte", "qty": 1, "unit": "l"}, {"name": "Pollo"}, {"name": "Pasta"}])
    items = await h.shopping("fam")
    for i in items:
        if i["name"] != "Pasta":
            await h.shopping_set_checked("fam", i["id"], True)
    moved = await h.shopping_done("fam", TODAY)
    assert {m["name"] for m in moved} == {"Latte", "Pollo"}
    assert [i["name"] for i in await h.shopping("fam")] == ["Pasta"]
    pantry = {p["name"]: p for p in await h.pantry("fam")}
    assert pantry["Pollo"]["expires"] == "2026-12-02" and pantry["Pollo"]["estimated"]
    assert pantry["Latte"]["qty"] == 1000
    # data letta dalla confezione: sostituisce la stima
    await h.pantry_edit("fam", pantry["Latte"]["id"], expires="2026-12-04")
    latte = next(p for p in await h.pantry("fam") if p["name"] == "Latte")
    assert latte["expires"] == "2026-12-04" and not latte["estimated"]
    # nuova confezione con scadenza più lontana: resta la più vicina
    await h.pantry_set("fam", [{"name": "Latte", "qty": 1000, "unit": "ml", "expires": "2026-12-10"}], "add")
    latte = next(p for p in await h.pantry("fam") if p["name"] == "Latte")
    assert latte["expires"] == "2026-12-04" and latte["qty"] == 2000
    exp = await h.pantry_expiring("fam", TODAY, 2)
    assert [p["name"] for p in exp] == ["Pollo"]


async def test_briefing_alimenti_in_scadenza(db):
    h, store = db
    today = date.today()
    await h.pantry_set("fam", [{"name": "Mozzarella", "expires": (today + timedelta(days=1)).isoformat()},
                               {"name": "Pasta", "expires": (today + timedelta(days=300)).isoformat()}], "add")
    b = BriefingBuilder(store, None, None, "Roma", h)
    text = briefing_text(await b.build("fam_marco", "mattino", "Europe/Rome"))
    assert "Mozzarella (domani)" in text and "Pasta" not in text.split("da usare presto")[1]


@pytest.fixture
def ws_env(tmp_path):
    calls = []

    @asynccontextmanager
    async def services():
        users = ",".join(f"{token_hash(t)}={u}" for t, u in (("t1", "fam/marco"), ("t2", "fam/anna")))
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
                            household=household, products=Products(store=store, http=off_mock(calls)))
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


def test_scanner_e_dispensa_condivisa(ws_env):
    with connect(ws_env, "t1") as marco, connect(ws_env, "t2") as anna:
        send(marco, "product.lookup", {"barcode": "8076809513388"}, "lk1")
        prod = next_of(marco, "product.data")["payload"]
        assert prod["requestId"] == "lk1" and prod["name"] == "Fusilli n.98" and prod["expires_estimate"]
        # aggiunta con la data letta dalla confezione
        send(marco, "pantry.update", {"op": "add", "name": prod["name"], "qty": 500, "unit": "g",
                                      "barcode": "8076809513388", "expires": "2027-10-31"})
        items = next_of(anna, "pantry.data")["payload"]["items"]
        assert items[0]["expires"] == "2027-10-31" and items[0]["estimated"] is False
        next_of(marco, "pantry.data")
        # senza data: stimata
        send(anna, "pantry.update", {"op": "add", "name": "Pollo"})
        items = next_of(marco, "pantry.data")["payload"]["items"]
        pollo = next(i for i in items if i["name"] == "Pollo")
        assert pollo["estimated"] is True
        next_of(anna, "pantry.data")
        send(marco, "pantry.update", {"op": "consume", "id": pollo["id"]})
        assert all(i["name"] != "Pollo" for i in next_of(anna, "pantry.data")["payload"]["items"])
        next_of(marco, "pantry.data")
        # "ho fatto la spesa" senza spuntati → errore, con spuntati → in dispensa
        send(marco, "shopping.update", {"op": "done"})
        assert next_of(marco, "error")["payload"]["code"] == "nothing_checked"
        send(marco, "shopping.update", {"op": "add", "name": "Yogurt"})
        yid = next_of(marco, "shopping.data")["payload"]["items"][0]["id"]
        send(marco, "shopping.update", {"op": "check", "id": yid})
        next_of(marco, "shopping.data")
        send(marco, "shopping.update", {"op": "done"})
        pantry = next_of(marco, "pantry.data")["payload"]["items"]
        assert any(i["name"] == "Yogurt" and i["estimated"] for i in pantry)
        assert next_of(marco, "shopping.data")["payload"]["items"] == []
