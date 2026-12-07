import asyncio

from alfred_training import COMPENDIUM_2024, choose_activity, estimate, handle_workout_session, rule_feedback


def session(**kw):
    base = {
        "sessionId": "s1", "date": "2026-11-28", "title": "Squat", "exercise": "squat",
        "startedAt": 0, "endedAt": 600_000, "durationSec": 600, "weightKg": 80,
        "sets": [
            {"setIndex": 1, "reps": 10, "targetReps": 10, "durationSec": 40, "avgRepSec": 2.5, "faults": {"torso": 2}},
            {"setIndex": 2, "reps": 10, "targetReps": 10, "durationSec": 42, "avgRepSec": 2.6},
            {"setIndex": 3, "reps": 8, "targetReps": 10, "partialReps": 2, "durationSec": 45, "avgRepSec": 2.8},
        ],
    }
    base.update(kw)
    return {"type": "workout.session", "id": "e1", "payload": base}


def test_valori_compendium_ufficiali():
    assert COMPENDIUM_2024["02052"].met == 5.0
    assert COMPENDIUM_2024["02056"].met == 3.0
    assert COMPENDIUM_2024["02024"].met == 2.8


def test_scelta_attivita():
    assert choose_activity("squat", "Squat a corpo libero").code == "02056"
    assert choose_activity("squat", "Squat con bilanciere", "4x8 a 60 kg").code == "02052"
    assert choose_activity("plank", "Plank").code == "02024"
    assert choose_activity("push_up", "Piegamenti").code == "02022"
    assert choose_activity("push_up", "Piegamenti", high_intensity=True).code == "02020"
    assert choose_activity("sconosciuto", "Hip thrust con bilanciere").code == "02054"


def test_formula_met():
    e = estimate(COMPENDIUM_2024["02056"], 600, 80)  # 3.0 × 80 × 1/6 h
    assert e.kcal == 40 and e.net_kcal == round(2.0 * 80 / 6)
    assert not e.weight_assumed
    assert estimate(COMPENDIUM_2024["02056"], 600, None).weight_assumed


def test_envelope_completo():
    out = asyncio.run(handle_workout_session(session()))
    p = out["payload"]
    assert out["type"] == "workout.result" and p["sessionId"] == "s1"
    assert p["kcal"] == 40 and p["met"] == 3.0
    assert "28 ripetizioni su 30" in p["feedback"]
    assert "2 ripetizioni incomplete" in p["feedback"]
    assert "busto si inclina" in p["feedback"]
    assert "02056" in p["notes"]


def test_peso_mancante_e_nota():
    out = asyncio.run(handle_workout_session(session(weightKg=None)))
    assert out["payload"]["kcal"] == 35  # 3.0 × 70 × 1/6
    assert "70 kg" in out["payload"]["notes"]


def test_alta_intensita_da_recuperi_brevi():
    sets = [{"setIndex": i, "reps": 15, "durationSec": 50} for i in range(4)]
    out = asyncio.run(handle_workout_session(session(durationSec=240, sets=sets, title="Squat")))
    assert out["payload"]["met"] == 6.5  # 02057: corpo libero ad alta intensità


def test_plank_feedback():
    sets = [{"setIndex": 1, "reps": 0, "holdSec": 30, "durationSec": 35, "faults": {"hips": 1}}]
    fb = rule_feedback("plank", sets)
    assert "30 s di tenuta" in fb and "bacino" in fb


def test_coach_fn_personalizzato_e_fallback():
    async def coach(sess, summary):
        return f"Ottimo! {summary['kcal']} kcal"
    out = asyncio.run(handle_workout_session(session(), coach_fn=coach))
    assert out["payload"]["feedback"] == "Ottimo! 40 kcal"

    async def broken(sess, summary):
        raise RuntimeError("LLM giù")
    out = asyncio.run(handle_workout_session(session(), coach_fn=broken))
    assert "ripetizioni" in out["payload"]["feedback"]


def test_errore_senza_session_id():
    out = asyncio.run(handle_workout_session({"payload": {}}))
    assert out["type"] == "error" and out["payload"]["domain"] == "training"
