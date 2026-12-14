"""Rubrica del telefono (contacts.py): ricerca su richiesta, compleanni, chiamate e messaggi con conferma."""
from __future__ import annotations

import asyncio
import json
from datetime import date
from types import SimpleNamespace

import aiosqlite
import pytest

from alfred_agents import contacts as cm
from alfred_agents import protocol as P
from alfred_agents.actions import ActionManager
from alfred_agents.overview import overview_text, signals
from alfred_agents.service import Connection, Hub
from alfred_agents.tools import Turn, current_turn


class Phone:
    """Telefono finto: risponde alle ricerche con la sua «rubrica»."""

    def __init__(self, book, mode="ok"):
        self.book, self.mode, self.asked = book, mode, []
        self.contacts = None

    async def send_text(self, text: str) -> None:
        env = json.loads(text)
        if env["type"] != P.CONTACTS_LOOKUP:
            return
        q = env["payload"]["query"].lower()
        self.asked.append(q)
        if self.mode == "silent":
            return
        payload = {"reqId": env["payload"]["reqId"]}
        if self.mode == "off":
            payload["error"] = "off"
        else:
            payload["matches"] = [c for c in self.book if q in c["name"].lower()]
        asyncio.get_running_loop().call_soon(self.contacts.resolve, "fam_v", payload)


BOOK = [{"name": "Marco Rossi", "phones": ["+39 333 1234567"], "emails": ["marco@example.com"]},
        {"name": "Mamma", "phones": ["333 7654321"], "emails": []}]


async def _setup(tmp_path, mode="ok", device=""):
    db = await aiosqlite.connect(tmp_path / "c.db")
    hub = Hub()
    c = cm.Contacts(db, hub, timeout_s=0.3)
    await c.setup()
    phone = Phone(BOOK, mode)
    phone.contacts = c
    conn = Connection(phone.send_text, SimpleNamespace(id="fam_v", family_id="fam"), device)
    await hub.add(conn)
    return db, c, phone


async def test_ricerca_sul_telefono(tmp_path):
    db, c, phone = await _setup(tmp_path)
    try:
        found = await c.lookup("fam_v", "marco")
        assert found == [{"name": "Marco Rossi", "phones": ["+39 333 1234567"], "emails": ["marco@example.com"]}]
        assert phone.asked == ["marco"]
        assert not c._waiting                       # nulla resta in sospeso
    finally:
        await db.close()


async def test_rubrica_spenta_telefono_muto_o_solo_desktop(tmp_path):
    for mode, device, words in (("off", "", "Rubrica"), ("silent", "", "in tempo"),
                                ("ok", "desktop-ab12", "telefono non è collegato")):
        (tmp_path / mode).mkdir()
        db, c, _ = await _setup(tmp_path / mode, mode, device)
        try:
            with pytest.raises(cm.ContactsUnavailable, match=words):
                await c.lookup("fam_v", "marco")
        finally:
            await db.close()


async def test_risposta_di_un_altro_utente_ignorata(tmp_path):
    db, c, _ = await _setup(tmp_path, "silent")
    try:
        task = asyncio.create_task(c.lookup("fam_v", "marco"))
        await asyncio.sleep(0.05)
        req = next(iter(c._waiting))
        assert c.resolve("fam_x", {"reqId": req, "matches": BOOK}) is False   # altro utente: no
        assert c.resolve("fam_v", {"reqId": req, "matches": BOOK[:1]}) is True
        assert [m["name"] for m in await task] == ["Marco Rossi"]
    finally:
        await db.close()


async def test_compleanni_e_consigliere(tmp_path):
    db = await aiosqlite.connect(tmp_path / "c.db")
    c = cm.Contacts(db)
    await c.setup()
    try:
        n = await c.save_birthdays("fam_v", [
            {"name": "Luca", "month": 12, "day": 14, "year": 1990},
            {"name": "Anna", "month": 12, "day": 15},
            {"name": "Bisestile", "month": 2, "day": 29},
            {"name": "Sbagliato", "month": 13, "day": 1}])
        assert n == 3
        up = await c.upcoming("fam_v", date(2026, 12, 14), 1)
        assert [(b["name"], b["in_days"], b["age"]) for b in up] == [("Luca", 0, 36), ("Anna", 1, None)]
        assert [b["name"] for b in await c.upcoming("fam_v", date(2027, 2, 28), 0)] == ["Bisestile"]
        data = {"now": "2026-12-14 09:00", "tz": "Europe/Rome", "birthdays": up, "events": [], "events_tomorrow": []}
        assert "Compleanno oggi: Luca (36 anni) (dalla rubrica)" in overview_text(data)
        sig = [s for s in signals(data) if s.kind == "birthday"]
        assert sig and "Luca" in sig[0].fact and sig[0].meta["title"] == "Compleanno di Luca (36 anni)"
        await c.clear("fam_v")
        assert await c.upcoming("fam_v", date(2026, 12, 14), 1) == []
    finally:
        await db.close()


async def test_chiamata_e_whatsapp_con_conferma(tmp_path):
    from alfred_agents import assistant_tools as at
    actions = ActionManager()
    at.configure(google=None, actions=actions, briefing=None)
    turn = Turn(user_id="fam_v", profile={}, user_text="Chiama la mamma")
    tok = current_turn.set(turn)
    try:
        out = await cm.proponi_chiamata.ainvoke({"numero": "333 7654321", "nome": "Mamma"})
        assert "conferma" in out
        prop = turn.proposals[0]["payload"]
        assert prop["kind"] == "phone.call"
        _, res = await actions.confirm(prop["proposalId"], "fam_v", True)
        assert res["url"] == "tel:3337654321"

        await cm.proponi_messaggio.ainvoke({"numero": "333 7654321", "nome": "Mamma", "testo": "Arrivo alle 8 & mezza"})
        prop = turn.proposals[1]["payload"]
        assert prop["kind"] == "phone.message"
        _, res = await actions.confirm(prop["proposalId"], "fam_v", True)
        assert res["url"] == "https://wa.me/393337654321?text=Arrivo%20alle%208%20%26%20mezza"

        await cm.proponi_messaggio.ainvoke({"numero": "+39 333 1", "nome": "X", "testo": "ciao", "app": "sms"})
        _, res = await actions.confirm(turn.proposals[2]["payload"]["proposalId"], "fam_v", True)
        assert res["url"] == "smsto:+393331?body=ciao"

        assert "non valido" in await cm.proponi_chiamata.ainvoke({"numero": "chiamami", "nome": "X"})
    finally:
        current_turn.reset(tok)


async def test_non_autorizzabili():
    from alfred_agents.autonomy import KINDS
    assert "phone.call" not in KINDS and "phone.message" not in KINDS
