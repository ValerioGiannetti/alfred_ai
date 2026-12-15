"""Esperto Business: i conti della startup li fa il codice (business.py), e il router lo trova."""
from __future__ import annotations

from pathlib import Path

from alfred_agents.business import Assumptions, conti_startup, simulate
from alfred_agents.routing_cues import matches
from alfred_agents.skills import SkillRegistry


def test_prodotto_margine_pareggio_cassa():
    # 20 € di prezzo, 8 € di costo, 2.400 € fissi al mese, 5.000 € iniziali, 100 vendite al mese senza crescita
    r = simulate(Assumptions(price=20, unit_cost=8, fixed_monthly=2400, startup_cost=5000, units_month1=100))
    assert r["margine_unita"] == 12 and r["margine_pct"] == 60
    assert r["pareggio_unita_mese"] == 200
    # ogni mese: 2.000 di ricavi, 800 + 2.400 di costi → -1.200; dopo 12 mesi: -5.000 - 14.400
    assert r["mesi"][0]["utile"] == -1200
    assert r["cassa_necessaria"] == 19400 and r["mese_cassa_minima"] == 12 and r["mese_rientro"] is None


def test_crescita_e_rientro():
    r = simulate(Assumptions(price=50, unit_cost=10, fixed_monthly=3000, startup_cost=2000, units_month1=50,
                             growth_pct=20, months=12))
    assert r["mese_rientro"] is not None and r["cassa_necessaria"] > 2000
    assert r["mesi"][-1]["unita"] > r["mesi"][0]["unita"]


def test_abbonamento_ltv():
    r = simulate(Assumptions(price=30, unit_cost=5, fixed_monthly=1000, units_month1=40, cac=50, churn_pct=5,
                             subscription=True))
    assert r["durata_cliente_mesi"] == 20 and r["ltv"] == 500 and r["ltv_su_cac"] == 10
    # i clienti si accumulano (meno quelli persi)
    assert r["mesi"][2]["unita"] > r["mesi"][0]["unita"]


def test_prezzo_sotto_il_costo():
    r = simulate(Assumptions(price=5, unit_cost=8, fixed_monthly=100, units_month1=10))
    assert r["pareggio_unita_mese"] is None


async def test_tool_con_scenari():
    out = await conti_startup.ainvoke({"prezzo": 20, "costo_variabile": 8, "costi_fissi_mese": 2400,
                                       "spese_iniziali": 5000, "vendite_primo_mese": 100})
    assert "Pareggio dei costi fissi: 200.0 unità al mese" in out
    assert "Cassa necessaria nei primi 12 mesi: 19.400 €" in out
    for s in ("prezzo -10%", "vendite -30%", "costi +20%"):
        assert s in out


def test_skill_e_routing():
    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    assert "business" in reg.experts and reg.label("business") == "Business"
    assert "conti_startup" in reg.skills["business"].prompt
    assert matches("Voglio aprire una startup di droni") == ["business"]
    assert matches("Fammi il business plan per un bar") == ["business"]
    assert matches("analizza il contratto di affitto") == ["pratiche"]


def test_strumenti_dell_esperto():
    from alfred_agents.tools import build_tools
    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    names = {t.name for t in build_tools(reg)["business"]}
    assert {"conti_startup", "web_search", "deep_research", "official_search", "project_create",
            "project_note_save", "goal_create", "cerca_nei_miei_documenti"} <= names
    assert "project_delete" not in names            # Business non cancella i progetti
