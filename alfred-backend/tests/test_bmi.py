"""BMI: calcolo, fasce, minori, contesto del modello, tool e messaggi dell'app."""
from __future__ import annotations

import pytest

from alfred_agents.bmi import compute, text
from alfred_agents.store import Store, profile_text


@pytest.mark.parametrize("w,h,bmi,cat", [
    (70, 175, 22.9, "normopeso"), (50, 175, 16.3, "sottopeso"), (85, 175, 27.8, "sovrappeso"),
    (100, 175, 32.7, "obesità di classe I"), (115, 175, 37.6, "obesità di classe II"),
    (130, 175, 42.4, "obesità di classe III"),
])
def test_fasce_oms(w, h, bmi, cat):
    r = compute(w, h, 40)
    assert (r.bmi, r.category) == (bmi, cat)
    assert (r.healthyMinKg, r.healthyMaxKg) == (56.7, 76.3)


def test_limiti_esatti():
    assert compute(18.5 * 4, 200).category == "normopeso"      # 18,5 → normopeso
    assert compute(25 * 4, 200).category == "sovrappeso"       # 25,0 → sovrappeso


def test_minori_niente_fasce_degli_adulti():
    r = compute(45, 160, 14)
    assert r.bmi == 17.6 and r.category is None and "pediatra" in r.note
    assert "percentili" in text(r)


def test_note_anziani_e_valori_estremi():
    assert "65 anni" in compute(80, 170, 70).note
    assert "medico" in compute(45, 175, 30).note
    assert "medico" not in compute(70, 175, 30).note


@pytest.mark.parametrize("w,h", [(None, 175), (70, None), (5, 175), (70, 40), ("abc", 175)])
def test_dati_mancanti_o_assurdi(w, h):
    assert compute(w, h) is None


def test_bmi_nel_contesto_del_modello():
    t = profile_text({"weight_kg": 70, "height_cm": 175, "age": 40})
    assert "BMI 22.9 (normopeso)" in t and "56.7-76.3 kg" in t
    assert "BMI" not in profile_text({"weight_kg": 70})


async def test_tool_calculate_bmi():
    from alfred_agents.tools import Turn, calculate_bmi, current_turn as TURN
    tok = TURN.set(Turn(user_id="fam_marco", profile={"height_cm": 180, "age": 35}))
    try:
        assert "Mancano il peso" in await calculate_bmi.ainvoke({})
        out = await calculate_bmi.ainvoke({"weight_kg": 81})
        assert out.startswith("BMI 25.0 (sovrappeso)") and "muscoli" in out
    finally:
        TURN.reset(tok)


async def test_messaggi_body_dall_app(tmp_path):
    from types import SimpleNamespace
    from alfred_agents.service import AlfredService
    store = await Store(str(tmp_path / "b.db")).open()
    sent = []

    class Hub:
        async def broadcast(self, uid, env):
            sent.append(env)

    class Conn:
        user = SimpleNamespace(id="fam_marco")

        async def send(self, env):
            sent.append(env)

    svc = SimpleNamespace(store=store, hub=Hub())
    svc._body_env = lambda uid: AlfredService._body_env(svc, uid)
    await AlfredService.on_body(svc, Conn(), {"type": "body.update", "payload": {"weightKg": 72.36, "heightCm": 178}})
    await AlfredService.on_body(svc, Conn(), {"type": "body.update", "payload": {"weightKg": 71.8}})
    p = sent[-1]["payload"]
    assert sent[-1]["type"] == "body.data"
    assert (p["weightKg"], p["heightCm"], p["bmi"], p["category"]) == (71.8, 178, 22.7, "normopeso")
    assert [h["weightKg"] for h in p["history"]] == [71.8]       # stesso giorno: vale l'ultima pesata
    await AlfredService.on_body(svc, Conn(), {"type": "body.update", "payload": {"weightKg": 3}})
    assert sent[-1]["type"] == "error" and (await store.profile("fam_marco"))["weight_kg"] == 71.8
    await store.close()


def test_fabbisogno_per_l_app():
    from alfred_agents.service import kcal_need
    full = {"weight_kg": 80, "height_cm": 180, "age": 40, "sex": "M", "activity_level": "moderato"}
    n = kcal_need(full)
    bmr = 10 * 80 + 6.25 * 180 - 5 * 40 + 5                      # Mifflin-St Jeor, uomo: 1730
    assert n["needMissing"] == [] and n["need"]["bmr"] == round(bmr)
    assert n["need"]["tdee"] == round(bmr * 1.55)                 # attività moderata
    assert abs(n["need"]["targetKcal"] - round(bmr * 1.55)) <= 5 and n["need"]["goal"] == "mantenimento"
    n = kcal_need({**full, "goal": "dimagrimento"})
    assert n["need"]["targetKcal"] < 2300
    n = kcal_need({"weight_kg": 70})
    assert n["need"]["method"] == "stima approssimata" and n["needMissing"] == ["altezza", "età", "sesso", "attività"]
    assert kcal_need({"weight_kg": 50, "age": 15})["need"] is None          # minorenne
    assert kcal_need({})["need"] is None


async def test_profilo_dal_foglio_bmi(tmp_path):
    from types import SimpleNamespace
    from alfred_agents.service import AlfredService
    store = await Store(str(tmp_path / "n.db")).open()
    sent = []

    class Hub:
        async def broadcast(self, uid, env):
            sent.append(env)

    class Conn:
        user = SimpleNamespace(id="fam_marco")

        async def send(self, env):
            sent.append(env)

    svc = SimpleNamespace(store=store, hub=Hub())
    svc._body_env = lambda uid: AlfredService._body_env(svc, uid)
    await AlfredService.on_body(svc, Conn(), {"type": "body.update", "payload": {
        "weightKg": 80, "heightCm": 180, "age": 40, "sex": "M", "activityLevel": "moderato", "goal": "mantenimento"}})
    p = sent[-1]["payload"]
    assert (p["sex"], p["activityLevel"], p["goal"]) == ("M", "moderato", "mantenimento")
    assert p["need"]["tdee"] == round(1730 * 1.55) and p["needMissing"] == []
    await AlfredService.on_body(svc, Conn(), {"type": "body.update", "payload": {"activityLevel": "tantissimo"}})
    assert sent[-1]["type"] == "error"
    await store.close()
