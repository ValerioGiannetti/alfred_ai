"""Correzioni del riconoscimento del cibo: la correzione con la foto guida l'analisi, quelle passate si ricordano."""
from __future__ import annotations

import aiosqlite

from alfred_food.analyzer import FoodAnalyzer
from alfred_food.corrections import FoodCorrections
from alfred_food.prompt import user_prompt
from alfred_food.schemas import VisionItem, VisionResult

IMG = "/9j/" + "A" * 400       # base64 di un "jpeg" finto: basta che passi la validazione


class SpyVision:
    def __init__(self):
        self.calls = []

    async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal, description=None, hints=None):
        self.calls.append({"image": bool(image_b64), "description": description, "hints": hints})
        return VisionResult(is_food=True, items=[VisionItem(name_it="Risotto ai funghi", db_query="risotto",
                                                            grams=300, kcal_estimate=420, protein_g=10, carbs_g=60, fat_g=14,
                                                            confidence=0.8)], notes=None, dish_it="Risotto ai funghi")


class NoDB:
    async def lookup(self, name, query):
        return None


async def test_foto_con_correzione_e_correzioni_passate():
    vision = SpyVision()
    fa = FoodAnalyzer(vision=vision, db=NoDB())
    res = await fa.analyze("r1", {"image": IMG, "mime": "image/jpeg", "text": "è un risotto ai funghi",
                                  "learned": [{"wrong": "riso", "right": "risotto ai funghi"}]})
    call = vision.calls[0]
    assert call["image"] and call["description"] is None            # resta un'analisi della FOTO
    assert "L'UTENTE CORREGGE" in call["hints"] and "risotto ai funghi" in call["hints"]
    assert "«riso» era in realtà «risotto ai funghi»" in call["hints"]
    assert res.items[0].name == "Risotto ai funghi"
    prompt = user_prompt(None, None, None, None, call["hints"])
    assert prompt.startswith("Analizza il pasto nella foto.") and "L'UTENTE CORREGGE" in prompt


async def test_archivio_delle_correzioni(tmp_path):
    db = await aiosqlite.connect(tmp_path / "f.db")
    c = FoodCorrections(db)
    await c.setup()
    try:
        assert await c.add("u", "Riso", "Risotto ai funghi")
        assert not await c.add("u", "pane", "Pane")                    # non è una correzione
        assert await c.add("u", "riso", "Risotto alla zucca")         # stesso errore: vince l'ultima
        assert await c.recent("u") == [{"wrong": "riso", "right": "Risotto alla zucca"}]
        assert await c.recent("altro") == []
    finally:
        await db.close()
