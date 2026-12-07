"""Ricette Spoonacular: filtri dal profilo, cache, quota e 402, tool della Nutrizionista."""
from __future__ import annotations

import httpx
import pytest

from alfred_agents.recipes import (QuotaExhausted, SpoonacularClient, SpoonacularConfig, compact_recipe,
                                   format_recipes, profile_filters)
from alfred_agents.skills import SkillRegistry
from alfred_agents.tools import Turn, build_tools, current_turn, search_recipes
from pathlib import Path

RECIPE = {
    "id": 1, "title": "Chicken Quinoa Salad", "servings": 2, "readyInMinutes": 25,
    "sourceUrl": "https://example.com/chicken-quinoa", "sourceName": "Example Kitchen",
    "nutrition": {
        "nutrients": [{"name": "Calories", "amount": 512.4, "unit": "kcal"},
                      {"name": "Protein", "amount": 41.2, "unit": "g"},
                      {"name": "Carbohydrates", "amount": 45.0, "unit": "g"},
                      {"name": "Fat", "amount": 16.6, "unit": "g"}],
        "ingredients": [{"name": "chicken breast", "amount": 150, "unit": "g"},
                        {"name": "quinoa", "amount": 60, "unit": "g"}],
    },
}


def make_client(tmp_path, handler, daily=50.0):
    cfg = SpoonacularConfig(api_key="k", daily_points=daily, reserve=5, cache_db=str(tmp_path / "r.db"))
    http = httpx.AsyncClient(base_url="https://api.spoonacular.com", transport=httpx.MockTransport(handler))
    return SpoonacularClient(cfg, http)


def test_filtri_dal_profilo():
    intol, diet = profile_filters({"allergies": ["Arachidi", "intolleranza al lattosio", "noci"],
                                   "diet": "Vegetariana"})
    assert intol == ["peanut", "dairy", "tree nut"] and diet == "vegetarian"
    assert profile_filters({}) == ([], None)


def test_formato_compatto():
    r = compact_recipe(RECIPE)
    assert (r["kcal"], r["protein_g"], r["minutes"]) == (512, 41, 25)
    assert r["ingredients"] == ["chicken breast 150 g", "quinoa 60 g"]
    text = format_recipes([r])
    assert "512 kcal" in text and "https://example.com/chicken-quinoa" in text


async def test_cache_e_quota_dagli_header(tmp_path):
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        assert req.headers["x-api-key"] == "k"
        assert req.url.params["addRecipeNutrition"] == "true" and req.url.params["intolerances"] == "peanut"
        return httpx.Response(200, json={"results": [RECIPE]},
                              headers={"X-API-Quota-Request": "1.13", "X-API-Quota-Used": "12.5"})

    c = await make_client(tmp_path, handler).open()
    r1 = await c.search(query="chicken salad", intolerances="peanut", number=3)
    r2 = await c.search(query="chicken salad", intolerances="peanut", number=3)
    assert r1 == r2 and len(calls) == 1  # seconda volta dalla cache
    assert await c.points_left() == pytest.approx(37.5)
    await c.aclose()


async def test_budget_e_402(tmp_path):
    def ok(req):
        return httpx.Response(200, json={"results": []}, headers={"X-API-Quota-Used": "44"})

    c = await make_client(tmp_path, ok).open()
    await c.search(query="a")
    with pytest.raises(QuotaExhausted):  # 6 punti rimasti - stima > riserva 5: non chiama
        await c.search(query="b")
    await c.aclose()

    other = tmp_path / "altro"
    other.mkdir()
    c2 = await make_client(other, lambda r: httpx.Response(402)).open()
    with pytest.raises(QuotaExhausted):
        await c2.search(query="c")
    assert await c2.points_left() == 0  # bloccata fino a mezzanotte UTC
    await c2.aclose()


async def test_tool_nutrizionista(tmp_path):
    seen = {}

    def handler(req):
        seen.update(req.url.params)
        return httpx.Response(200, json={"results": [RECIPE]})

    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    assert all(t.name != "search_recipes" for t in build_tools(reg, None)["nutritionist"])  # senza chiave: niente tool
    c = await make_client(tmp_path, handler).open()
    tools = build_tools(reg, None, c)
    assert any(t.name == "search_recipes" for t in tools["nutritionist"])
    token = current_turn.set(Turn(user_id="u", profile={"allergies": ["glutine"], "diet": "vegana"}))
    try:
        out = await search_recipes.ainvoke({"query": "lentil soup", "meal_type": "soup", "max_calories": 600})
    finally:
        current_turn.reset(token)
    assert seen["intolerances"] == "gluten" and seen["diet"] == "vegan" and seen["maxCalories"] == "600"
    assert seen["type"] == "soup" and "Chicken Quinoa Salad" in out and "Filtri applicati" in out
    build_tools(reg, None)  # ripristina lo stato globale per gli altri test
    await c.aclose()
