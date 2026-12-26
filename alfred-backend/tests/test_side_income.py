"""Seconda entrata (side_income.py): conti e classifica fatti dal codice, profilo, scelta, incassi, giudizio,
briefing del primo del mese, dati per l'app."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from alfred_agents import side_income as I
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"
PROFILE = {"skills": ["Python", "AI"], "hours_week": 8, "budget": 300, "risk": "basso", "goal_month": 800}


def idea(**kw):
    base = {"price": 600, "hours_per_unit": 12, "units_month": 2, "startup_cost": 50, "weeks_to_first_euro": 3,
            "risk": "basso", "skills_fit": 0.9, "fixed_hours_month": 4, "monthly_costs": 20}
    return {**base, **kw}


def test_conti_e_limite_delle_ore():
    e = I.evaluate(idea(), PROFILE)
    assert e["monthly"] == 1180 and e["hours_month"] == 28 and e["eur_hour"] == pytest.approx(42.14, abs=0.01)
    assert "raggiunge l'obiettivo di 800 € al mese" == e["why"][0] and "usa bene le tue competenze" in e["why"]
    # 8 ore/settimana ≈ 34,6 ore al mese: 10 progetti da 12 ore non ci stanno
    e2 = I.evaluate(idea(units_month=10), PROFILE)
    assert e2["units"] == pytest.approx((8 * 4.33 - 4) / 12, abs=0.05) and "non 10" in e2["why"][1]


def test_punteggio_budget_rischio_velocita():
    good = I.evaluate(idea(), PROFILE)["score"]
    over = I.evaluate(idea(startup_cost=2000), PROFILE)
    risky = I.evaluate(idea(risk="alto"), PROFILE)
    slow = I.evaluate(idea(weeks_to_first_euro=20), PROFILE)["score"]
    cheap = I.evaluate(idea(price=60, hours_per_unit=10, units_month=3, fixed_hours_month=0, monthly_costs=0), PROFILE)
    assert good > slow and good - over["score"] == 25 and good - risky["score"] == 30
    assert any("budget" in w for w in over["why"]) and any("rischio alto" in w for w in risky["why"])
    assert any("pagato poco: 6 €" in w for w in cheap["why"])
    assert 0 <= cheap["score"] <= 100


def test_giudizio():
    assert "Nessun incasso" in I.verdict([], 800)
    up = [{"month": f"2026-0{i}", "amount": a, "hours": 10} for i, a in enumerate([100, 300, 500], 1)]
    assert "in crescita" in I.verdict(up, 800) and "50 € l'ora" in I.verdict(up, 800)
    down = [{"month": f"2026-0{i}", "amount": a, "hours": 40} for i, a in enumerate([500, 300, 100], 1)]
    v = I.verdict(down, 800)
    assert "in calo" in v and "poco per il tempo" in v
    flat = [{"month": f"2026-0{i}", "amount": a, "hours": 0} for i, a in enumerate([50, 40, 60], 1)]
    assert "lontano dall'obiettivo" in I.verdict(flat, 800)
    assert "obiettivo raggiunto" in I.verdict([{"month": "2026-01", "amount": 900, "hours": 20}], 800)


@pytest.fixture
async def store(tmp_path):
    s = await Store(str(tmp_path / "a.db")).open()
    clock = SimpleNamespace(t=1_766_000_000.0)          # dicembre 2025
    st = I.IncomeStore(s.db, clock=lambda: clock.t)
    await st.setup()
    changes = []

    async def changed(uid):
        changes.append(uid)
    I.configure(st, changed)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="x"))
    yield SimpleNamespace(st=st, changes=changes)
    current_turn.reset(tok)
    I.configure(None)
    await s.close()


def tool_idea(titolo, **kw):
    base = {"titolo": titolo, "tipo": "servizio", "descrizione": "x", "prezzo": 600, "unita": "progetto",
            "ore_per_unita": 12, "unita_al_mese": 2, "spesa_iniziale": 50, "settimane_primo_euro": 3,
            "rischio": "basso", "uso_competenze": 0.9}
    return {**base, **kw}


async def test_percorso_completo(store):
    out = await I.entrata_valuta.ainvoke({"idee": [tool_idea("A")]})
    assert "Manca il profilo" in out
    out = await I.entrata_profilo.ainvoke({"competenze": ["Python", "AI"], "ore_settimana": 8, "budget": 300,
                                           "rischio": "basso", "obiettivo_mensile": 800})
    assert "Profilo salvato" in out
    out = await I.entrata_valuta.ainvoke({"idee": [
        tool_idea("Corso online", tipo="contenuti", prezzo=49, ore_per_unita=0, ore_fisse_mese=10, unita_al_mese=8,
                  settimane_primo_euro=10, spesa_iniziale=200, uso_competenze=0.7, rischio="medio"),
        tool_idea("Automazioni AI per PMI"),
        tool_idea("SaaS", tipo="saas", prezzo=29, ore_per_unita=0.5, unita_al_mese=15, spesa_iniziale=1500,
                  settimane_primo_euro=16, rischio="alto")]})
    assert "| Idea |" in out
    ideas = await store.st.ideas(UID)
    assert ideas[0]["title"] == "Automazioni AI per PMI" and ideas[-1]["title"] == "SaaS"
    assert "Automazioni AI per PMI" in out.split("\n")[2]                    # prima riga della tabella
    # nuove proposte: le vecchie non scelte spariscono
    await I.entrata_valuta.ainvoke({"idee": [tool_idea("Automazioni AI per PMI"), tool_idea("Siti per ristoranti",
                                                                                              prezzo=900)]})
    ideas = await store.st.ideas(UID)
    assert len(ideas) == 2
    chosen = next(i for i in ideas if i["title"] == "Automazioni AI per PMI")
    out = await I.entrata_scegli.ainvoke({"numero": chosen["id"]})
    assert "goal_create" in out and "TEST VELOCE" in out
    assert (await store.st.ideas(UID, "scelta"))[0]["id"] == chosen["id"]
    assert "Nessuna idea" in await I.entrata_scegli.ainvoke({"numero": 999})
    out = await I.entrata_guadagno.ainvoke({"importo": 300, "ore": 10, "nota": "sito pizzeria"})
    assert "Questo mese: 300 €" in out
    await I.entrata_guadagno.ainvoke({"importo": 200, "ore": 5, "data": "2025-11-20"})
    assert "Data non valida" in await I.entrata_guadagno.ainvoke({"importo": 1, "data": "ieri"})
    out = await I.entrata_andamento.ainvoke({})
    assert "Automazioni AI per PMI" in out and "2025-11: 200 €" in out and "2025-12: 300 €" in out
    data = await store.st.app_data(UID)
    assert data["profile"]["goalMonth"] == 800 and data["months"][-1]["amount"] == 300
    assert data["ideas"][0]["status"] == "scelta" and data["verdict"]
    assert len(store.changes) >= 5


async def test_briefing_del_primo_del_mese(store):
    await store.st.set_profile(UID, PROFILE)
    assert await store.st.briefing(UID, date(2025, 12, 15)) is None
    assert "nessun incasso" in await store.st.briefing(UID, date(2025, 12, 1))
    await store.st.log(UID, 450, 9, "x", "2025-11-10")
    line = await store.st.briefing(UID, date(2025, 12, 1))
    assert line.startswith("Seconda entrata, mese scorso: 450 €") and "50 € l'ora" in line
    assert await store.st.briefing("altro", date(2025, 12, 1)) is None


def test_routing_e_tool():
    from pathlib import Path

    from alfred_agents.routing_cues import CUES
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    for s in ("vorrei una seconda entrata", "come posso guadagnare extra con l'AI?", "ho guadagnato 300 euro col sito"):
        assert CUES["business"].search(s), s
    names = {t.name for t in build_tools(SkillRegistry(Path(__file__).resolve().parents[1] / "skills"), None)["business"]}
    assert {"entrata_profilo", "entrata_valuta", "entrata_guadagno", "goal_create", "trova_lead"} <= names
