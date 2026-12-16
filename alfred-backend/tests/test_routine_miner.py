"""Regole suggerite dalle abitudini (routine_miner.py, docs/ABITUDINI.md)."""
import asyncio
import types
from datetime import date, timedelta

import aiosqlite

from alfred_agents import routine_miner as rm


def _row(key, d: date, hhmm, kind="device", instr="metti la sveglia alle 06:45", place=None, tr=None):
    r = {"key": key, "kind": kind, "instruction": instr, "label": "mi chiedi la sveglia alle 06:45",
         "day": d.isoformat(), "weekday": d.weekday(), "hhmm": hhmm}
    if place:
        r["place"], r["transition"] = place, tr
    return r


MON = date(2026, 11, 30)   # lunedì


def test_norm_chat():
    assert rm.norm_chat("  Che tempo fa domani?  ") == "che tempo fa domani"
    assert rm.norm_chat("grazie!") is None
    assert rm.norm_chat("sì, fallo") is None
    assert rm.norm_chat("fissami il dentista il 12/01") is None
    assert rm.norm_chat("x" * 80) is None
    assert rm.norm_chat("[Foto allegata dall'utente. Descrizione: …]") is None


def test_weekday_alarm_becomes_time_rule():
    rows = [_row("device:06:45", MON + timedelta(days=i), hm)
            for i, hm in [(0, "22:30"), (1, "22:40"), (2, "22:20"), (7, "22:35"), (8, "23:00")]]
    [p] = rm.find_patterns(rows)
    assert p["event"] == "time.daily" and p["weekdays"] == rm.WEEKDAYS[:5]
    assert p["at"] in ("22:35", "22:30") and p["instruction"] == "metti la sveglia alle 06:45"
    assert "dal lunedì al venerdì" in rm.describe(p)


def test_chat_rule_starts_five_minutes_earlier():
    rows = [_row("chat:che tempo fa", MON + timedelta(days=i), "07:30", kind="chat", instr="che tempo fa")
            for i in (0, 1, 2, 3)]
    [p] = rm.find_patterns(rows)
    assert p["at"] == "07:25"


def test_place_pattern_wins_over_time():
    rows = [_row("chat:lista della spesa", MON + timedelta(days=i), hm, kind="chat", instr="lista della spesa",
                 place="Lavoro", tr="exit") for i, hm in [(4, "18:05"), (11, "17:10"), (18, "19:40")]]
    [p] = rm.find_patterns(rows)
    assert p["event"] == "place.exit" and p["place"] == "Lavoro"
    assert "quando esci da «Lavoro»" in rm.describe(p)


def test_scattered_or_too_few_is_not_a_habit():
    few = [_row("k", MON + timedelta(days=i), "08:00") for i in (0, 1)]
    assert rm.find_patterns(few) == []
    far = [_row("k", MON + timedelta(days=i), hm) for i, hm in [(0, "08:00"), (1, "13:00"), (2, "20:00")]]
    assert rm.find_patterns(far) == []
    same_day = [_row("k", MON, "08:00") for _ in range(5)]
    assert rm.find_patterns(same_day) == []


# ----------------------------------------------------------------------- con database e finti servizi
class _Store:
    def __init__(self, db):
        self.db = db
        self.st = {"fam_u1": {}}

    async def settings(self, uid):
        return self.st.setdefault(uid, {})

    async def all_settings(self):
        return self.st

    async def update_settings(self, uid, patch):
        self.st.setdefault(uid, {}).update(patch)
        return self.st[uid]

    async def timezone(self, uid, d):
        return "Europe/Rome"

    async def log_event(self, uid, t, data, domain=None, ts=None):
        import json
        import time
        await self.db.execute("INSERT INTO events(user_id,ts,type,domain,data) VALUES(?,?,?,?,?)",
                              (uid, ts or int(time.time() * 1000), t, domain, json.dumps(data)))
        await self.db.commit()

    async def events(self, uid, t, since):
        import json
        cur = await self.db.execute("SELECT data FROM events WHERE user_id=? AND type=? AND ts>=?", (uid, t, since))
        return [json.loads(r[0]) for r in await cur.fetchall()]


async def _setup():
    db = await aiosqlite.connect(":memory:")
    await db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, user_id TEXT, ts INTEGER, type TEXT, domain TEXT, "
                     "data TEXT)")
    store = _Store(db)
    svc = types.SimpleNamespace(store=store, places=None, triggers=None,
                                s=types.SimpleNamespace(timezone="Europe/Rome", default_city="Roma"))
    m = rm.RoutineMiner(db, svc)
    await m.setup()
    return db, svc, m


def test_record_respects_switch_and_forget():
    async def run():
        db, svc, m = await _setup()
        try:
            await m.record_chat("fam_u1", "Che tempo fa domani?")
            await m.record_chat("fam_u1", "grazie")
            assert len(await svc.store.events("fam_u1", rm.EVENT, 0)) == 1
            svc.store.st["fam_u1"]["routine_suggest"] = False
            await m.record_chat("fam_u1", "Che tempo fa domani?")
            assert len(await svc.store.events("fam_u1", rm.EVENT, 0)) == 1
            await m.forget("fam_u1")
            assert await svc.store.events("fam_u1", rm.EVENT, 0) == []
        finally:
            await db.close()
    asyncio.run(run())


def test_rejected_suggestion_is_not_proposed_again():
    async def run():
        db, svc, m = await _setup()
        import time
        now = int(time.time() * 1000)
        for i in range(5):          # 5 giorni di fila: un'abitudine anche se cade nel fine settimana
            d = date.today() - timedelta(days=i + 1)
            await svc.store.log_event("fam_u1", rm.EVENT, _row("chat:meteo", d, "07:30", kind="chat", instr="meteo"),
                                      ts=now - (i + 1) * 86_400_000)
        try:
            [p] = await m.candidates("fam_u1")
            await m._mark("fam_u1", p, "rejected")
            assert await m.candidates("fam_u1") == []
            d = await m.data("fam_u1")
            assert d["on"] and d["recent"][0]["status"] == "rejected"
        finally:
            await db.close()
    asyncio.run(run())


def test_propose_creates_rule_on_confirm_and_remembers_cancel(monkeypatch):
    from alfred_agents import assistant_tools as at_
    cards = []

    async def fake_propose(kind, title, summary, execute, details=None, on_cancel=None, agent="", facts=None,
                           ttl_s=None, **kw):
        cards.append((kind, execute, on_cancel))
        return "card"

    monkeypatch.setattr(at_, "_propose", fake_propose)
    added = []

    async def add(uid, fam, member, name, event, cond, action, text, max_per_day):
        added.append((event, cond, action, text))
        return 7

    async def run():
        db, svc, m = await _setup()
        try:
            svc.triggers = types.SimpleNamespace(add=add)
            sent = []

            async def push(*a, **k):
                sent.append(a)
                return True

            async def broadcast(uid, env):
                pass
            svc.push, svc.hub = push, types.SimpleNamespace(broadcast=broadcast)
            p = {"sig": "chat:meteo|time|07:25|", "event": "time.daily", "at": "07:25", "weekdays": [],
                 "instruction": "che tempo fa", "label": "mi chiedi «che tempo fa»", "kind": "chat", "count": 4}
            await m.propose("fam_u1", p)
            kind, execute, on_cancel = cards[0]
            assert kind == "trigger.create" and sent
            res = await execute()
            assert res["status"] == "done" and added == [("time.daily", {"at": "07:25"}, "ask", "che tempo fa")]
            assert (await m.data("fam_u1"))["recent"][0]["status"] == "accepted"
            await on_cancel()
            assert (await m.data("fam_u1"))["recent"][0]["status"] == "rejected"
        finally:
            await db.close()
    asyncio.run(run())
