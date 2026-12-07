"""Documenti personali: cifratura, permessi, promemoria e soprattutto ISOLAMENTO dai modelli."""
from __future__ import annotations

import ast
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiosqlite
import pytest
from cryptography.fernet import Fernet

from alfred_agents.documents import DocumentReminders, Documents, due_threshold, reminder_text, thresholds

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 2)
KEY = Fernet.generate_key().decode()


@pytest.fixture
async def docs(tmp_path):
    db = await aiosqlite.connect(str(tmp_path / "d.db"))
    d = Documents(db, KEY)
    await d.setup()
    yield d
    await db.close()


# --------------------------------------------------------------------------- isolamento
LLM_SIDE = ["brain.py", "tools.py", "assistant_tools.py", "travel_tools.py", "briefing.py", "memory.py", "graph.py",
            "proactive.py", "habits.py", "study.py", "paperwork.py", "lenient.py", "plans.py"]


@pytest.mark.parametrize("name", LLM_SIDE)
def test_i_moduli_dei_modelli_non_vedono_i_documenti(name):
    src = (ROOT / "alfred_agents" / name).read_text()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").endswith("documents"), f"{name} importa documents"
            assert "documents" not in [a.name for a in node.names], f"{name} importa documents"
        if isinstance(node, ast.Import):
            assert not any(a.name.endswith("documents") for a in node.names)
        # nessun accesso a svc.documents / self.documents
        if isinstance(node, ast.Attribute) and node.attr == "documents":
            pytest.fail(f"{name} usa .documents")


def test_il_contesto_del_modello_non_usa_i_documenti():
    """In service.py i documenti compaiono solo negli handler dell'app, mai in _context / _run_turn / _learn."""
    tree = ast.parse((ROOT / "alfred_agents" / "service.py").read_text())
    for fn in ast.walk(tree):
        if isinstance(fn, ast.AsyncFunctionDef) and fn.name in ("_context", "_run_turn", "_learn", "deliver_briefing"):
            src = ast.unparse(fn)
            assert "documents" not in src and "DOCUMENTS" not in src, fn.name


def test_nessun_tool_dei_documenti_per_gli_agent():
    from alfred_agents.travel_tools import TRAVEL_TOOLS
    assert not [t.name for t in TRAVEL_TOOLS if "document" in t.name]


# --------------------------------------------------------------------------- dati
async def test_numero_e_note_cifrati_e_permessi(docs):
    did = await docs.save("fam", "fam_marco", {"kind": "passaporto", "holder": "Marco", "number": "YA1234567",
                                               "notes": "rilasciato a Roma", "expires": "2027-03-10"})
    cur = await docs.db.execute("SELECT number_enc, notes_enc FROM documents")
    raw = await cur.fetchone()
    assert "YA1234567" not in raw[0] and "Roma" not in raw[1]            # nel database solo testo cifrato
    mine = await docs.visible("fam", "fam_marco", TODAY)
    assert mine[0]["number"] == "YA1234567" and mine[0]["status"] == "soon" and mine[0]["mine"]
    assert await docs.visible("fam", "fam_giulia", TODAY) == []          # non condiviso
    assert await docs.save("fam", "fam_giulia", {"id": did, "kind": "patente", "holder": "x"}) is None
    assert not await docs.delete("fam", "fam_giulia", did)
    await docs.save("fam", "fam_marco", {"id": did, "kind": "passaporto", "holder": "Marco", "number": "YA1234567",
                                         "expires": "2027-03-10", "shared": True})
    seen = await docs.visible("fam", "fam_giulia", TODAY)
    assert seen[0]["holder"] == "Marco" and not seen[0]["mine"]
    assert await docs.visible("altra", "altra_x", TODAY) == []           # altra famiglia
    with pytest.raises(ValueError):
        await docs.save("fam", "fam_marco", {"kind": "patente", "holder": "Marco", "expires": "10/03/2027"})


async def test_senza_chiave_niente_numeri(tmp_path):
    db = await aiosqlite.connect(str(tmp_path / "n.db"))
    d = Documents(db, None)
    await d.setup()
    await d.save("fam", "fam_marco", {"kind": "patente", "holder": "Marco", "number": "U1X", "expires": "2030-01-01"})
    row = (await d.visible("fam", "fam_marco", TODAY))[0]
    assert row["number"] is None and row["expires"] == "2030-01-01"
    assert (await d.app_data("fam", "fam_marco", TODAY))["secretsEnabled"] is False
    await db.close()


# --------------------------------------------------------------------------- promemoria
def test_soglie():
    assert thresholds("passaporto") == [180, 90, 30, 7, 1, 0]
    assert thresholds("tessera sanitaria") == [30, 7, 1, 0]
    assert due_threshold("patente", 120, []) is None
    assert due_threshold("patente", 85, []) == 90
    assert due_threshold("patente", 5, [90]) == 7          # saltate 30: un solo avviso, quello più vicino
    assert due_threshold("patente", 5, [90, 7]) is None
    t, b = reminder_text("carta d'identità", "Giulia", date(2026, 12, 9), 7)
    assert t == "La carta d'identità di Giulia scade tra 7 giorni" and "09/12/2026" in b


async def test_promemoria_fuori_dalla_chat(docs):
    await docs.save("fam", "fam_marco", {"kind": "patente", "holder": "Marco", "expires": (TODAY + timedelta(days=20)).isoformat()})
    await docs.save("fam", "fam_marco", {"kind": "carta d'identità", "holder": "Sofia", "shared": True,
                                         "expires": (TODAY + timedelta(days=6)).isoformat()})
    await docs.save("fam", "fam_marco", {"kind": "patente", "holder": "Vecchia", "expires": "2020-01-01"})
    delivered = []

    async def deliver(uid, title, body, doc_id):
        delivered.append((uid, title))

    async def recipients(fam):
        return ["fam_marco", "fam_giulia"]

    async def tz(uid):
        return "Europe/Rome"

    rem = DocumentReminders(docs, deliver, recipients, tz)
    night = datetime(2026, 12, 2, 22, 0, tzinfo=ZoneInfo("Europe/Rome")).astimezone(ZoneInfo("UTC"))
    assert await rem.tick(night) == []                                   # mai di notte
    morning = datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("Europe/Rome")).astimezone(ZoneInfo("UTC"))
    sent = await rem.tick(morning)
    assert sorted(t for _, t in sent) == [7, 30]                         # la patente scaduta nel 2020 no
    assert ("fam_marco", "La patente di Marco scade tra 20 giorni") in delivered
    assert {u for u, t in delivered if "Sofia" in t} == {"fam_marco", "fam_giulia"}   # condiviso → tutti
    assert await rem.tick(morning) == []                                 # una volta sola per soglia
    cur = await docs.db.execute("SELECT reminded FROM documents WHERE holder='Marco'")
    assert json.loads((await cur.fetchone())[0]) == [30]


async def test_nuova_scadenza_riparte_con_gli_avvisi(docs):
    did = await docs.save("fam", "fam_marco", {"kind": "patente", "holder": "Marco", "expires": (TODAY + timedelta(days=5)).isoformat()})
    await docs.mark_reminded(did, 7)
    assert await docs.due(TODAY) == []
    await docs.save("fam", "fam_marco", {"id": did, "kind": "patente", "holder": "Marco", "expires": "2036-12-01"})
    cur = await docs.db.execute("SELECT reminded FROM documents")
    assert json.loads((await cur.fetchone())[0]) == []


async def test_migrazione_dalla_tabella_dei_viaggi(docs):
    from alfred_agents.trips import Trips
    t = Trips(docs.db)
    await t.setup()
    await t.doc_set("fam", "Marco", "passaporto", "2027-05-01", "note")

    async def owner(fam):
        return "fam_marco"

    assert await docs.import_travel_docs(owner) == 1
    assert await t.docs("fam") == []                                     # fuori dal giro dei modelli
    row = (await docs.visible("fam", "fam_giulia", TODAY))[0]
    assert row["holder"] == "Marco" and row["shared"] and row["notes"] == "note"
