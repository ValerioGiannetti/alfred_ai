"""Ricettario di famiglia: ricette recenti e salvate, strumenti del cuoco, messaggi dell'app."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from alfred_agents import home_tools as ht
from alfred_agents.cookbook import RECENT_DAYS, Cookbook, missing_ingredients
from alfred_agents.household import Household
from alfred_agents.service import AlfredService
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

FRITTATA = {"title": "Frittata di zucchine", "servings": 2, "minutes": 20, "kcal": 320,
            "ingredients": [{"name": "Zucchine", "quantity": "300 g"}, {"name": "Uova", "quantity": "4"},
                            {"name": "Parmigiano", "quantity": "30 g"}, {"name": "Olio", "quantity": "1 cucchiaio"}],
            "steps": ["Taglia le zucchine a rondelle", "Cuocile 5 minuti", "Aggiungi le uova sbattute"],
            "tips": ["Ottima anche fredda"], "tags": ["Veloce", "vegetariana"]}


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "c.db")).open()
    book = Cookbook(store.db)
    await book.setup()
    house = Household(store.db)
    await house.setup()
    yield book, house, store
    await store.close()


async def test_recenti_salvate_e_famiglia(env):
    book, _, _ = env
    rid = await book.add("fam", FRITTATA)
    data = await book.app_data("fam")
    assert [r["title"] for r in data["recent"]] == ["Frittata di zucchine"] and data["saved"] == []
    r = data["recent"][0]
    assert r["tags"] == ["vegetariana", "veloce"] and r["ingredients"][0] == {"name": "Zucchine", "quantity": "300 g"}
    assert await book.set_saved("fam", rid, True, "fam_marco")
    data = await book.app_data("fam")
    assert data["saved"][0]["savedBy"] == "marco" and data["recent"] == []
    assert (await book.app_data("altra"))["saved"] == []                 # altra famiglia
    assert not await book.set_saved("altra", rid, False)
    # stessa ricetta riproposta: niente doppione, resta salvata
    assert await book.add("fam", {**FRITTATA, "minutes": 25}) == rid
    assert (await book.app_data("fam"))["saved"][0]["minutes"] == 25


async def test_le_recenti_scadono_le_salvate_no(env):
    book, _, _ = env
    old = int((time.time() - (RECENT_DAYS + 1) * 86400) * 1000)
    a = await book.add("fam", FRITTATA)
    b = await book.add("fam", {**FRITTATA, "title": "Pasta al pomodoro"})
    await book.set_saved("fam", b, True, "fam_marco")
    await book.db.execute("UPDATE recipes SET created=?", (old,))
    await book.db.commit()
    data = await book.app_data("fam")
    assert [r["title"] for r in data["saved"]] == ["Pasta al pomodoro"] and data["recent"] == []
    assert await book.get("fam", a) is None


async def test_ricette_non_valide(env):
    book, _, _ = env
    with pytest.raises(ValueError):
        await book.add("fam", {"title": "", "ingredients": FRITTATA["ingredients"], "steps": ["x"]})
    with pytest.raises(ValueError):
        await book.add("fam", {"title": "Vuota", "ingredients": [], "steps": []})


def test_ingredienti_mancanti():
    pantry = [{"name": "Zucchine"}, {"name": "Uova fresche"}]
    assert [i["name"] for i in missing_ingredients(FRITTATA, pantry)] == ["Parmigiano"]   # l'olio si dà per scontato


async def test_strumenti_del_cuoco(env):
    book, house, store = env
    ht.configure(household=house, store=store, cookbook=book)
    turn = Turn(user_id="fam_marco", household="fam", tz="Europe/Rome")
    tok = current_turn.set(turn)
    try:
        out = await ht.recipe_card.ainvoke({**FRITTATA})
        assert "NON ripetere" in out and turn.recipe_cards[0]["title"] == "Frittata di zucchine"
        await house.pantry_set("fam", [{"name": "Zucchine", "qty": 400, "unit": "g"}, {"name": "Uova", "qty": 6}])
        out = await ht.saved_recipes.ainvoke({"query": "frittate"})
        assert "Frittata di zucchine (recente" in out and "manca: Parmigiano" in out
        assert "Nessuna ricetta" in await ht.saved_recipes.ainvoke({"query": "lasagne"})
        rid = turn.recipe_cards[0]["id"]
        turn.recipe_cards.clear()
        assert "mostrata" in await ht.recipe_show.ainvoke({"recipe_id": rid})
        assert turn.recipe_cards[0]["id"] == rid
    finally:
        current_turn.reset(tok)


async def test_messaggi_dell_app(env):
    book, house, _ = env
    sent, family = [], []

    class Hub:
        async def broadcast_family(self, fam, e):
            family.append(e)

    class Conn:
        user = SimpleNamespace(id="fam_marco", family_id="fam", member_id="marco")

        async def send(self, e):
            sent.append(e)

    svc = SimpleNamespace(cookbook=book, household=house, hub=Hub())
    svc._recipes_env = lambda fam: AlfredService._recipes_env(svc, fam)
    svc._shopping_env = lambda fam: AlfredService._shopping_env(svc, fam)

    async def call(op, **kw):
        await AlfredService.on_recipes(svc, Conn(), {"type": "recipes.update", "payload": {"op": op, **kw}})

    await call("add", recipe=FRITTATA)                                 # ⭐ dalla ricetta di un pasto del programma
    saved = family[-1]["payload"]["saved"]
    assert family[-1]["type"] == "recipes.data" and saved[0]["source"] == "programma"
    rid = saved[0]["id"]
    await house.pantry_set("fam", [{"name": "Zucchine", "qty": 400, "unit": "g"}, {"name": "Uova", "qty": 6}])
    await call("to_shopping", id=rid)
    assert family[-1]["type"] == "shopping.data"
    assert [(i["name"], i["qty"], i["unit"]) for i in family[-1]["payload"]["items"]] == [("Parmigiano", 30, "g")]
    assert "Aggiunti alla spesa: Parmigiano" in sent[-1]["payload"]["message"]
    await call("unsave", id=rid)
    assert family[-1]["payload"]["saved"] == [] and family[-1]["payload"]["recent"][0]["id"] == rid
    await call("delete", id=rid)
    assert family[-1]["payload"]["recent"] == []
    await call("delete", id=rid)
    assert sent[-1]["payload"]["code"] == "not_found"
    await call("boh")
    assert sent[-1]["payload"]["code"] == "bad_request"
