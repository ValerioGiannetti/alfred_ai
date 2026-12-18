"""Piani di business salvati: versioni, tabelle dal calcolo, tool, PDF, messaggi dell'app e copia su Drive."""
from __future__ import annotations

from dataclasses import asdict
from types import SimpleNamespace

import pytest

from alfred_agents import business_plans as bp
from alfred_agents.business import Assumptions, conti_startup
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"
A = Assumptions(price=800, unit_cost=80, fixed_monthly=250, startup_cost=509, units_month1=1, growth_pct=15,
                churn_pct=3, subscription=True)


@pytest.fixture
async def plans(tmp_path):
    s = await Store(str(tmp_path / "a.db")).open()
    p = bp.BusinessPlans(s.db, clock=lambda: 1766000000)
    await p.setup()
    yield p
    bp.configure(None)
    await s.close()


async def test_versioni_per_progetto_e_proprietario(plans):
    r1 = await plans.add(UID, "Consulenza AI per PMI", "sintesi", A)
    r2 = await plans.add(UID, "consulenza ai  per pmi", "con prezzo più basso", A)
    r3 = await plans.add(UID, "Altro", "x", A)
    assert (r1["version"], r2["version"], r3["version"]) == (1, 2, 1)
    assert r1["project"] == r2["project"]
    assert await plans.get("altro_utente", r1["id"]) is None
    assert [x["id"] for x in await plans.list(UID)] and len(await plans.list("altro_utente")) == 0
    assert not await plans.delete("altro_utente", r1["id"])
    assert await plans.delete(UID, r1["id"]) and await plans.get(UID, r1["id"]) is None


async def test_tabelle_e_scheda_dal_calcolo(plans):
    r = await plans.add(UID, "Consulenza", "L'idea **in breve**.", A)
    item = bp.BusinessPlans.app_item(r, full=True)
    k = bp.key_numbers(A)
    assert item["cash"] == k["cassa_necessaria"] and item["payback"] == k["mese_rientro"]
    md = item["markdown"]
    for title in ("Ipotesi", "Metriche chiave", "Mese per mese", "Se va peggio"):
        assert title in md
    assert md.count("\n| ") > 15 and "in breve" in md and bp.NOTE in md
    assert "markdown" not in bp.BusinessPlans.app_item(r)


async def test_tool_salva_solo_dopo_i_conti(plans):
    bp.configure(plans)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="salvalo"))
    try:
        out = await bp.salva_piano_business.ainvoke({"titolo": "Consulenza", "sintesi": "x"})
        assert "conti_startup" in out and await plans.list(UID) == []
        report = await conti_startup.ainvoke({"prezzo": 800, "costo_variabile": 80, "costi_fissi_mese": 250,
                                              "spese_iniziali": 509, "vendite_primo_mese": 1,
                                              "crescita_mensile_pct": 15, "abbandono_mensile_pct": 3, "abbonamento": True})
        assert report
        t = current_turn.get()
        assert t.business_calc and t.business_calc["price"] == 800
        out = await bp.salva_piano_business.ainvoke({"titolo": "Consulenza", "sintesi": "Sintesi"})
        assert "versione 1" in out and t.business_plan["title"] == "Consulenza"
        saved = (await plans.list(UID))[0]
        assert bp.assumptions_of(saved) == Assumptions(**t.business_calc)
    finally:
        current_turn.reset(tok)


async def test_pdf(plans):
    from alfred_agents.business_pdf import build, file_name
    r = await plans.add(UID, "Consulenza AI / PMI", "Sintesi con **grassetto** e <tag>.", A)
    data = build(r)
    assert data.startswith(b"%PDF") and len(data) > 3000
    assert file_name(r) == "piano-consulenza-ai-pmi-v1.pdf"


async def test_messaggi_dell_app_e_drive(plans, tmp_path):
    from alfred_agents.service import AlfredService
    sent, out, uploads = [], [], []

    async def broadcast(uid, env):
        sent.append(env)

    async def send(env):
        out.append(env)

    folders = {}

    async def find_folder(uid, name, parent=None):
        return folders.get((name, parent))

    async def create_folder(uid, name, parent=None):
        folders[(name, parent)] = f"f_{name}"
        return f"f_{name}"

    async def upload(uid, path, folder, mime):
        uploads.append((path.name, folder, mime, path.read_bytes()[:4]))
        return {"id": "drv1"}

    google = SimpleNamespace(enabled=True, drive=SimpleNamespace(find_folder=find_folder, create_folder=create_folder,
                                                                 upload=upload))
    r = await plans.add(UID, "Consulenza", "Sintesi", A)
    svc = SimpleNamespace(business_plans=plans, google=google, hub=SimpleNamespace(broadcast=broadcast))
    svc.business_to_drive = lambda uid, x: AlfredService.business_to_drive(svc, uid, x)
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=send)

    await AlfredService.on_business(svc, conn, {"type": "business.request", "payload": {}})
    assert out[-1]["type"] == "business.list" and out[-1]["payload"]["plans"][0]["title"] == "Consulenza"
    await AlfredService.on_business(svc, conn, {"type": "business.get", "payload": {"id": r["id"]}})
    assert out[-1]["type"] == "business.item" and "Mese per mese" in out[-1]["payload"]["markdown"]
    await AlfredService.on_business(svc, conn, {"type": "business.update", "payload": {"id": r["id"], "op": "drive"}})
    assert uploads == [("piano-consulenza-v1.pdf", "f_Business", "application/pdf", b"%PDF")]
    assert folders[("Business", "f_Alfred")] == "f_Business"
    assert "Alfred › Business" in out[-1]["payload"]["text"]
    assert sent[-1]["payload"]["plans"][0]["onDrive"] is True
    await AlfredService.on_business(svc, conn, {"type": "business.update", "payload": {"id": r["id"], "op": "delete"}})
    assert sent[-1]["payload"]["plans"] == []
    await AlfredService.on_business(svc, conn, {"type": "business.get", "payload": {"id": "x"}})
    assert out[-1]["payload"]["code"] == "bad_request"
    await AlfredService.on_business(svc, conn, {"type": "business.get", "payload": {"id": r["id"]}})
    assert out[-1]["payload"]["code"] == "not_found"


async def test_drive_senza_google(plans):
    from alfred_agents.service import AlfredService
    r = await plans.add(UID, "Consulenza", "Sintesi", A)
    svc = SimpleNamespace(business_plans=plans, google=None)
    msg = await AlfredService.business_to_drive(svc, UID, r)
    assert "Google non è collegato" in msg


def test_business_ha_il_tool():
    from pathlib import Path

    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    reg = SkillRegistry(Path(__file__).resolve().parents[1] / "skills")
    names = [t.name for t in build_tools(reg, None)["business"]]
    assert "salva_piano_business" in names and "conti_startup" in names
    assert asdict(A)["price"] == 800
