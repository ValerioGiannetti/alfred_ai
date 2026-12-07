"""Test senza rete: modello vision finto + USDA simulato con httpx.MockTransport."""
import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from alfred_food import FoodAnalyzer, FoodConfig, handle_food_analyze
from alfred_food.nutrition_db import NutritionDB, parse_usda_food
from alfred_food.schemas import VisionItem, VisionResult
from alfred_food.vision import AnthropicVision, OpenAIVision, VisionError, parse_vision_output

IMG = base64.b64encode(b"\xff\xd8\xff fake jpeg").decode()


def usda_food(fdc, desc, kcal, p, c, f, energy_id=1008):
    return {"fdcId": fdc, "description": desc, "foodNutrients": [
        {"nutrientId": energy_id, "unitName": "KCAL", "value": kcal},
        {"nutrientId": 1062, "unitName": "kJ", "value": kcal * 4.184},
        {"nutrientId": 1003, "unitName": "G", "value": p},
        {"nutrientId": 1005, "unitName": "G", "value": c},
        {"nutrientId": 1004, "unitName": "G", "value": f},
    ]}


USDA = {
    "spaghetti, cooked": [usda_food(1, "Spaghetti, cooked, unenriched", 158, 5.8, 30.9, 0.9)],
    "rice, white, cooked": [usda_food(2, "Rice, white, raw", 365, 7.1, 80, 0.7)],  # match sbagliato apposta
    "olive oil": [usda_food(3, "Oil, olive, salad or cooking", 884, 0, 0, 100, energy_id=2047)],
}


class FakeVision:
    def __init__(self, result: VisionResult):
        self.result = result
        self.calls = []

    async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal):
        self.calls.append((detected, meal_hint, planned_kcal))
        return self.result


def make(tmp_path, vision_result, usda=USDA, key="k"):
    calls = []

    def respond(req: httpx.Request):
        body = json.loads(req.content)
        calls.append(body["query"])
        return httpx.Response(200, json={"foods": usda.get(body["query"], [])})

    cfg = FoodConfig(usda_api_key=key, cache_db=str(tmp_path / "c.sqlite3"))
    db = NutritionDB(cfg, http=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    return FoodAnalyzer(cfg, vision=FakeVision(vision_result), db=db), calls


def item(name, q, g, kcal, conf=0.8):
    return VisionItem(name, q, g, conf, kcal, 1.0, 2.0, 3.0)


def test_parse_usda_prefers_kcal():
    p = parse_usda_food(USDA["olive oil"][0])
    assert p.kcal == 884 and p.fat == 100


def test_combina_database_e_grammi(tmp_path):
    vr = VisionResult(True, "Spaghetti al pomodoro", [
        item("Spaghetti", "spaghetti, cooked", 200, 330),
        item("Olio d'oliva", "olive oil", 10, 90, conf=0.4),
    ], notes="Porzione media")
    an, _ = make(tmp_path, vr)
    r = asyncio.run(an.analyze("req-1", {"image": IMG}))
    assert r.requestId == "req-1"
    assert [i.kcal for i in r.items] == [316, 88]          # 158*2, 884*0.1
    assert r.totalKcal == 404
    assert r.items[0].carbs == pytest.approx(61.8)
    assert r.items[0].source.startswith("usda:1")
    assert "stimati" not in (r.notes or "")


def test_match_incoerente_usa_la_stima(tmp_path):
    # il database restituisce riso CRUDO (365 kcal/100g): con 180 g → 657 kcal contro una stima di 230
    vr = VisionResult(True, "Riso", [item("Riso bianco", "rice, white, cooked", 180, 230)])
    an, _ = make(tmp_path, vr)
    r = asyncio.run(an.analyze("r", {"image": IMG}))
    assert r.items[0].kcal == 230 and r.items[0].source == "model"
    assert r.items[0].confidence == pytest.approx(0.64)
    assert "Riso bianco" in r.notes


def test_alimento_non_trovato_e_cache(tmp_path):
    vr = VisionResult(True, "Tiramisù", [item("Tiramisù", "tiramisu", 120, 340)])
    an, calls = make(tmp_path, vr)
    asyncio.run(an.analyze("a", {"image": IMG}))
    asyncio.run(an.analyze("b", {"image": IMG}))
    assert calls == ["tiramisu"]  # il "non trovato" è in cache: una sola chiamata USDA


def test_senza_chiave_usda(tmp_path):
    vr = VisionResult(True, "Pasta", [item("Spaghetti", "spaghetti, cooked", 200, 330)])
    an, calls = make(tmp_path, vr, key=None)
    r = asyncio.run(an.analyze("a", {"image": IMG}))
    assert calls == [] and r.items[0].kcal == 330


def test_tabella_locale_ha_priorita(tmp_path):
    csv_path = tmp_path / "crea.csv"
    csv_path.write_text("nome;kcal;proteine;carboidrati;grassi\nSpaghetti cotti;137;4,7;29,5;0,5\n", encoding="utf-8")
    vr = VisionResult(True, "Pasta", [item("Spaghetti cotti", "spaghetti, cooked", 200, 300)])
    calls = []
    cfg = FoodConfig(usda_api_key="k", cache_db=str(tmp_path / "c.sqlite3"), local_table_csv=str(csv_path))
    db = NutritionDB(cfg, http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: calls.append(1))))
    r = asyncio.run(FoodAnalyzer(cfg, vision=FakeVision(vr), db=db).analyze("a", {"image": IMG}))
    assert r.items[0].kcal == 274 and r.items[0].source == "local:Spaghetti cotti" and calls == []


def test_ws_envelope_ok_ed_errori(tmp_path):
    vr = VisionResult(True, "Pasta", [item("Spaghetti", "spaghetti, cooked", 100, 160)])
    an, _ = make(tmp_path, vr)
    env = {"type": "food.analyze", "id": "abc", "payload": {
        "image": IMG, "detected": [{"name": "Spaghetti", "confidence": 0.8}], "mealHint": "13:00 Pranzo"}}
    out = asyncio.run(handle_food_analyze(env, an))
    assert out["type"] == "food.result"
    assert out["payload"]["requestId"] == "abc" and out["payload"]["totalKcal"] == 158
    assert an.vision.calls[0][1] == "13:00 Pranzo"

    bad = asyncio.run(handle_food_analyze({"id": "x", "payload": {"image": "%%%"}}, an))
    assert bad["type"] == "error" and bad["payload"]["domain"] == "food"

    class Broken:
        async def analyze(self, *a, **k):
            raise VisionError("down")
    an.vision = Broken()
    err = asyncio.run(handle_food_analyze(env, an))
    assert err["payload"]["code"] == "vision_unavailable"


def test_niente_cibo(tmp_path):
    an, _ = make(tmp_path, VisionResult(False, "", [], notes="È una tastiera"))
    r = asyncio.run(an.analyze("a", {"image": IMG})).to_payload()
    assert r["items"] == [] and r["notes"] == "È una tastiera"


def test_parse_vision_difensivo():
    vr = parse_vision_output({"is_food": True, "dish_it": "x", "items": [
        {"name_it": "Pane", "db_query": "bread", "grams": "60", "confidence": 3, "kcal_estimate": None},
        {"name_it": "", "grams": 10}, "spazzatura", {"name_it": "Zero", "grams": 0},
    ]})
    assert len(vr.items) == 1 and vr.items[0].grams == 60 and vr.items[0].confidence == 1.0


# ---------- provider con client finti: verifica la forma delle richieste ----------

def test_anthropic_forza_il_tool():
    captured = {}

    class Msgs:
        async def create(self, **kw):
            captured.update(kw)
            block = SimpleNamespace(type="tool_use", name="report_meal", input={
                "is_food": True, "dish_it": "Pizza", "notes": "", "items": [
                    {"name_it": "Pizza margherita", "db_query": "pizza, cheese", "grams": 300, "confidence": 0.8,
                     "kcal_estimate": 800, "protein_g": 30, "carbs_g": 100, "fat_g": 28}]})
            return SimpleNamespace(content=[block])

    v = AnthropicVision(FoodConfig(), client=SimpleNamespace(messages=Msgs()))
    r = asyncio.run(v.analyze(IMG, "image/jpeg", None, None, None))
    assert r.items[0].name_it == "Pizza margherita"
    assert captured["tool_choice"] == {"type": "tool", "name": "report_meal"}
    assert captured["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"


def test_openai_json_schema_strict():
    captured = {}

    class Completions:
        async def create(self, **kw):
            captured.update(kw)
            msg = SimpleNamespace(content=json.dumps({"is_food": False, "dish_it": "", "items": [], "notes": "vuoto"}))
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    v = OpenAIVision(FoodConfig(), client=SimpleNamespace(chat=SimpleNamespace(completions=Completions())))
    r = asyncio.run(v.analyze(IMG, "image/jpeg", None, None, None))
    assert r.is_food is False
    assert captured["response_format"]["json_schema"]["strict"] is True
    assert captured["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_pasto_descritto_a_parole():
    from alfred_food.analyzer import FoodAnalyzer, FoodInputError
    from alfred_food.schemas import VisionItem, VisionResult
    from alfred_food.config import FoodConfig

    seen = {}

    class TextVision:
        async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal, description=None):
            seen.update(image=image_b64, description=description)
            return VisionResult(is_food=True, dish_it="latte e cereali", notes="", items=[
                VisionItem("latte parzialmente scremato", "milk, reduced fat", 250, 0.6, 115, 8, 12, 4),
                VisionItem("cereali", "breakfast cereal", 40, 0.5, 150, 3, 33, 1)])

    class NoDB:
        async def lookup(self, name, query):
            return None

        async def aclose(self):
            pass

    a = FoodAnalyzer(FoodConfig(), vision=TextVision(), db=NoDB())
    r = await a.analyze("r1", {"text": "una tazza di latte e cereali"})
    assert seen == {"image": None, "description": "una tazza di latte e cereali"}
    assert r.totalKcal == 265 and r.notes.startswith("Stima dalla descrizione")
    with pytest.raises(FoodInputError):
        await a.analyze("r2", {"text": "x" * 600})
    with pytest.raises(FoodInputError):
        await a.analyze("r3", {})


def test_prompt_senza_foto():
    from alfred_food.prompt import user_prompt
    p = user_prompt(None, None, None, "latte e cereali")
    assert "NON è in foto" in p and "latte e cereali" in p and "Analizza il pasto nella foto" not in p


async def test_pasto_dalla_chat_va_all_app():
    from types import SimpleNamespace
    from alfred_agents.service import AlfredService
    from alfred_food.schemas import FoodItemOut, FoodResultOut

    sent = []

    class Food:
        async def analyze(self, rid, payload):
            assert payload == {"text": "latte e cereali"}
            return FoodResultOut(requestId=rid, items=[FoodItemOut(name="latte", grams=250, kcal=115, protein=8.0,
                                 carbs=12.0, fat=4.0, confidence=0.6, source="model")], totalKcal=115)

    class Hub:
        async def broadcast(self, uid, env):
            sent.append((uid, env))

    class Store:
        async def timezone(self, uid, default):
            return "Europe/Rome"

    svc = SimpleNamespace(food=Food(), hub=Hub(), store=Store(), s=SimpleNamespace(timezone="Europe/Rome"))
    text = await AlfredService.log_meal_from_chat(svc, "fam_marco", "latte e cereali", 1, "Colazione")
    uid, env = sent[0]
    p = env["payload"]
    assert uid == "fam_marco" and env["type"] == "meal.add"
    assert p["kcal"] == 115 and p["plannedTitle"] == "Colazione" and p["items"][0]["name"] == "latte"
    assert "ieri" in text and "115 kcal" in text
