"""Comandi al telefono (device_control.py): sveglie, timer, «Non disturbare» e silenzioso negli impegni."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from alfred_agents import device_control as dc
from alfred_agents import protocol as P
from alfred_agents.actions import ActionManager
from alfred_agents.service import Connection, Hub
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn


class Phone:
    """Telefono finto: esegue i comandi e risponde (o resta muto)."""

    def __init__(self, mode="ok"):
        self.mode, self.got, self.dc = mode, [], None

    async def send_text(self, text):
        env = json.loads(text)
        if env["type"] != P.DEVICE_COMMAND:
            return
        p = env["payload"]
        self.got.append((p["cmd"], p["args"]))
        if self.mode == "silent":
            return
        res = {"reqId": p["reqId"], "ok": self.mode == "ok", "message": "" if self.mode == "ok" else "permesso negato"}
        if p["cmd"] == "alarm.list":
            res["data"] = {"items": [{"id": "a1", "text": "07:00 lun–ven «palestra»"}]}
        asyncio.get_running_loop().call_soon(self.dc.resolve, "fam_v", res)


class FakeFcm:
    def __init__(self):
        self.sent = []

    async def send(self, token, data, notify=False):
        self.sent.append(data)
        return "ok"


NOW = datetime(2026, 12, 15, 9, 0, tzinfo=ZoneInfo("Europe/Rome"))


async def _setup(tmp_path, mode="ok", connected=True, fcm=None, google=None):
    store = await Store(str(tmp_path / "a.db")).open()
    hub = Hub()
    d = dc.DeviceControl(hub, store, fcm=fcm, google=google, timeout_s=0.3, now=lambda z: NOW.astimezone(z))
    phone = Phone(mode)
    phone.dc = d
    if connected:
        await hub.add(Connection(phone.send_text, SimpleNamespace(id="fam_v", family_id="fam"), ""))
    dc.configure(d)
    return store, d, phone


def _turn(**kw):
    t = Turn(user_id="fam_v", profile={}, user_text=kw.pop("text", "svegliami alle 7"), **kw)
    return t, current_turn.set(t)


async def test_sveglia_chiesta_dall_utente_senza_card(tmp_path):
    store, d, phone = await _setup(tmp_path)
    t, tok = _turn()
    try:
        out = await dc.imposta_sveglia.ainvoke({"ora": "7:00", "giorni": ["lunedì", "mar", "mer", "gio", "ven"],
                                                "etichetta": "palestra"})
        assert out.startswith("FATTO") and not t.proposals
        cmd, args = phone.got[0]
        assert cmd == "alarm.set" and args["time"] == "07:00" and args["days"] == [1, 2, 3, 4, 5]
        assert args["label"] == "palestra" and args["date"] is None
        out = await dc.imposta_timer.ainvoke({"minuti": 10.5, "etichetta": "pasta"})
        assert "10 min 30 s" in out and phone.got[1] == ("timer.set", {**phone.got[1][1], "seconds": 630})
        assert "palestra" in await dc.sveglie_attive.ainvoke({})
        assert "Ora non valida" in await dc.imposta_sveglia.ainvoke({"ora": "25:00"})
    finally:
        current_turn.reset(tok)
        dc.configure(None)
        await store.close()


async def test_da_una_regola_serve_la_conferma(tmp_path):
    from alfred_agents import assistant_tools as at
    store, d, phone = await _setup(tmp_path)
    actions = ActionManager()
    at.configure(google=None, actions=actions, briefing=None)
    t, tok = _turn(from_trigger=True)
    try:
        out = await dc.non_disturbare.ainvoke({"attivo": True, "minuti": 60})
        assert "conferma" in out and not phone.got               # niente senza il tocco dell'utente
        prop = t.proposals[0]["payload"]
        assert prop["kind"] == "device.dnd"
        _, res = await actions.confirm(prop["proposalId"], "fam_v", True)
        assert res["status"] == "done" and phone.got == [("dnd.set", {"on": True, "minutes": 60})]
    finally:
        current_turn.reset(tok)
        dc.configure(None)
        await store.close()


async def test_telefono_chiuso_firebase_poi_esito(tmp_path):
    fcm = FakeFcm()
    store, d, phone = await _setup(tmp_path, connected=False, fcm=fcm)
    await store.register_device("fam_v", "tok1", "android", "Europe/Rome", "1.0.200")
    t, tok = _turn()
    try:
        out = await dc.imposta_timer.ainvoke({"minuti": 5})
        assert "notifica" in out and "FATTO" not in out
        assert fcm.sent[0]["type"] == "device.command" and json.loads(fcm.sent[0]["args"])["seconds"] == 300
    finally:
        current_turn.reset(tok)
        dc.configure(None)
        await store.close()


async def test_telefono_muto_o_errore(tmp_path):
    store, d, phone = await _setup(tmp_path, mode="fail")
    t, tok = _turn()
    try:
        assert "non è riuscito: permesso negato" in await dc.non_disturbare.ainvoke({"attivo": True})
    finally:
        current_turn.reset(tok)
        dc.configure(None)
        await store.close()
    (tmp_path / "x").mkdir()
    store, d, phone = await _setup(tmp_path / "x", mode="silent")
    t, tok = _turn()
    try:
        assert "non è raggiungibile" in await dc.imposta_timer.ainvoke({"minuti": 1})   # niente Firebase
    finally:
        current_turn.reset(tok)
        dc.configure(None)
        await store.close()


async def test_risposta_di_un_altro_utente_ignorata(tmp_path):
    store, d, phone = await _setup(tmp_path, mode="silent")
    try:
        task = asyncio.create_task(d.send("fam_v", "alarm.list", {}))
        await asyncio.sleep(0.05)
        req = next(iter(d._waiting))
        assert d.resolve("fam_x", {"reqId": req, "ok": True}) is False
        assert d.resolve("fam_v", {"reqId": req, "ok": True, "data": {"items": []}}) is True
        assert (await task)["status"] == "done"
    finally:
        await store.close()


class FakeCalendar:
    def __init__(self, events):
        self.events = events

    async def list_events(self, uid, start, end, tz, max_results=50, query=None):
        return self.events


async def test_silenzioso_negli_impegni(tmp_path):
    events = [{"title": "Riunione", "start": "2026-12-15 10:00", "end": "2026-12-15 11:00"},
              {"title": "Ferie", "start": "2026-12-15", "end": "2026-12-15", "all_day": True},
              {"title": "Promemoria", "start": "2026-12-15 12:00", "end": "2026-12-15 12:30", "free": True},
              {"title": "Già finito", "start": "2026-12-15 07:00", "end": "2026-12-15 08:00"}]
    google = SimpleNamespace(enabled=True, calendar=FakeCalendar(events))
    store, d, phone = await _setup(tmp_path, google=google)
    try:
        w = await d.dnd_windows("fam_v")
        assert [x["title"] for x in w] == ["Riunione"]
        assert w[0]["end"] - w[0]["start"] == 3600_000

        assert await d.push_dnd_plan("fam_v") == "done"            # spento: manda un piano vuoto
        assert phone.got[-1] == ("dnd.plan", {"windows": []})
        assert await d.push_dnd_plan("fam_v") is None              # niente di cambiato: niente invio

        await d.on_settings("fam_v", {"dndMeetings": True})
        assert (await store.settings("fam_v"))["dnd_meetings"] is True
        assert phone.got[-1][0] == "dnd.plan" and [x["title"] for x in phone.got[-1][1]["windows"]] == ["Riunione"]
    finally:
        await store.close()


@pytest.mark.parametrize("giorni,attesi", [(["lun", "LUN", "dom"], [1, 7]), (["boh"], []), (None, [])])
def test_giorni(giorni, attesi):
    assert dc._days(giorni) == attesi
