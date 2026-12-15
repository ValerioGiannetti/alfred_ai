"""Luoghi (places.py): salvataggio, eventi dal telefono, regole e avvisi già pronti, niente storico."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import aiosqlite
import pytest

from alfred_agents import places as pl
from alfred_agents import triggers as tg
from alfred_agents.overview import overview_text
from alfred_agents.tools import Turn, current_turn


class FakeDevice:
    def __init__(self, pos=(45.4642, 9.19, 12.0)):
        self.sent, self.pos = [], pos

    async def send(self, uid, cmd, args, timeout_s=None):
        self.sent.append((cmd, args))
        if cmd == "location.now":
            if self.pos is None:
                return {"status": "offline"}
            return {"status": "done", "data": {"lat": self.pos[0], "lng": self.pos[1], "accuracy": self.pos[2]}}
        return {"status": "done"}


class FakeHousehold:
    def __init__(self, items):
        self.items = items

    async def shopping(self, hh):
        return self.items


class FakeHub:
    def __init__(self):
        self.msgs = []

    async def broadcast(self, uid, env):
        self.msgs.append(env["payload"]["text"])


class FakeTriggers:
    def __init__(self):
        self.events = []

    async def emit(self, uid, event, data):
        self.events.append((event, data["place"]))
        return 0


def _svc(items=()):
    pushes = []

    async def push(uid, title, body, tag="", dest="chat"):
        pushes.append(body)
        return True
    return SimpleNamespace(device_control=FakeDevice(), household=FakeHousehold(list(items)), hub=FakeHub(),
                           triggers=FakeTriggers(), push=push, pushes=pushes, google=None, overview=None)


async def _places(tmp_path, svc):
    db = await aiosqlite.connect(tmp_path / "p.db")
    p = pl.Places(db, svc)
    await p.setup()
    pl.configure(p)
    return db, p


async def test_segna_dalla_posizione_del_telefono_e_sincronizza(tmp_path):
    svc = _svc()
    db, p = await _places(tmp_path, svc)
    tok = current_turn.set(Turn(user_id="fam_v", profile={}, user_text="questa è casa mia"))
    try:
        out = await pl.segna_luogo.ainvoke({"nome": "Casa", "tipo": "casa"})
        assert out.startswith("FATTO") and "precisione 12 m" in out
        cmd, args = svc.device_control.sent[-1]
        assert cmd == "places.set" and args["places"][0]["name"] == "Casa" and args["places"][0]["radius"] == 150
        # stesso nome: aggiorna, non duplica
        await pl.segna_luogo.ainvoke({"nome": "casa", "tipo": "casa", "raggio": 200})
        assert [x["radius"] for x in await p.list("fam_v")] == [200]
        svc.device_control.pos = (45.0, 9.0, 900.0)
        assert "troppo imprecisa" in await pl.segna_luogo.ainvoke({"nome": "Bar"})
        assert "Casa" in await pl.luoghi.ainvoke({})
        assert "FATTO" in await pl.togli_luogo.ainvoke({"nome": "tutti"})
        assert await p.list("fam_v") == [] and svc.device_control.sent[-1] == ("places.set", {"places": []})
    finally:
        current_turn.reset(tok)
        pl.configure(None)
        await db.close()


async def test_indirizzo_non_trovato(tmp_path, monkeypatch):
    db, p = await _places(tmp_path, _svc())

    async def nothing(address):
        return None
    monkeypatch.setattr(p, "geocode", nothing)
    tok = current_turn.set(Turn(user_id="fam_v", profile={}, user_text="la palestra è in via Boh"))
    try:
        assert "Non trovo l'indirizzo" in await pl.segna_luogo.ainvoke({"nome": "Palestra", "indirizzo": "via Boh"})
    finally:
        current_turn.reset(tok)
        pl.configure(None)
        await db.close()


async def test_arrivo_al_supermercato_lista_e_regole(tmp_path):
    svc = _svc([{"name": "Latte", "label": "1 l", "checked": False}, {"name": "Pane", "label": "", "checked": True}])
    db, p = await _places(tmp_path, svc)
    try:
        s = await p.add("fam_v", "Esselunga", "supermercato", 45.0, 9.0, 150)
        await p.event("fam_v", {"placeId": s["id"], "transition": "enter"})
        assert svc.pushes == ["Sei vicino a Esselunga: in lista ci sono Latte (1 l)."]
        assert svc.triggers.events == [("place.enter", "Esselunga")]
        assert (await p.current("fam_v"))["place"]["name"] == "Esselunga"
        await p.event("fam_v", {"placeId": s["id"], "transition": "enter"})     # entro 3 ore: niente doppione
        assert len(svc.pushes) == 1
        await p.event("fam_v", {"placeId": s["id"], "transition": "exit"})
        assert await p.current("fam_v") is None
        await p.set_alerts("fam_v", s["id"], False)
        assert await p.event("fam_v", {"placeId": 999, "transition": "enter"}) is None   # luogo di nessuno
    finally:
        await db.close()


async def test_niente_storico(tmp_path):
    db, p = await _places(tmp_path, _svc())
    try:
        s = await p.add("fam_v", "Casa", "casa", 45.0, 9.0, 150)
        for t in ("enter", "exit", "enter"):
            await p.event("fam_v", {"placeId": s["id"], "transition": t})
        cur = await db.execute("SELECT count(*) FROM place_state")
        assert (await cur.fetchone())[0] == 1                   # solo l'ultimo stato, nessun percorso
        data = {"place": await p.overview("fam_v"), "tz": "Europe/Rome", "now": "2026-12-15 18:00"}
        assert "Dove sei: Casa (dalle" in overview_text(data)
    finally:
        await db.close()


def test_regole_dei_luoghi():
    data = {"place": "Palestra Fit", "kind": "palestra", "place_id": 3, "ts": 1_800_000 * 10 + 5}
    assert tg.matches("place.enter", {"place": ["palestra"]}, data)
    assert not tg.matches("place.enter", {"place": ["casa"]}, data)
    assert tg.event_key("place.enter", data) == "place.enter:3:10"
    assert tg.fill("Benvenuto a {place}", data) == "Benvenuto a Palestra Fit"
    assert "«casa»" in tg.describe("place.exit", {"place": ["casa"]}, "notify", "x")
