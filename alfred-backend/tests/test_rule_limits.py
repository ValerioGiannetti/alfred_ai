"""Regole «una volta sola» e «fino al», e avvisi delle regole in cronologia (docs/REGOLE_CHE_SCADONO.md)."""
import asyncio
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import aiosqlite

from alfred_agents import triggers as tr

Z = ZoneInfo("Europe/Rome")


async def _rules(tmp_path, clock=time.time):
    db = await aiosqlite.connect(tmp_path / "t.db")

    async def tz(uid):
        return "Europe/Rome"

    t = tr.Triggers(db, tz_of=tz, clock=clock)
    await t.setup()
    return db, t


def _exit(place="Lavoro"):
    return {"place": place, "kind": "lavoro", "place_id": 1, "ts": int(time.time() * 1000)}


def test_once_rule_fires_one_time_then_closes(tmp_path):
    async def run():
        db, t = await _rules(tmp_path)
        try:
            seen = []

            async def notify_rule(rule, title, text):
                seen.append((rule["id"], rule["cond"].get("once"), text))
            t.notify_rule = notify_rule
            tid = await t.add("fam_u1", "fam", "u1", "Ikea", "place.exit", {"place": ["lavoro"], "once": True},
                              "notify", "Passa da Ikea")
            assert await t.emit("fam_u1", "place.exit", _exit()) == 1
            await asyncio.sleep(0.05)
            assert seen == [(tid, True, "Passa da Ikea")]
            # il giorno dopo esci di nuovo dal lavoro: non riparte
            data = {**_exit(), "ts": int(time.time() * 1000) + 2 * 3_600_000}
            assert await t.emit("fam_u1", "place.exit", data) == 0
            [r] = await t.list("fam_u1")
            assert not r["enabled"] and "una volta sola" in r["description"]
        finally:
            await db.close()
    asyncio.run(run())


def test_until_rule_stops_after_its_day(tmp_path):
    async def run():
        today = datetime.now(Z).date()
        db, t = await _rules(tmp_path)
        try:
            await t.add("fam_u1", "fam", "u1", "Ikea", "place.exit", {"place": ["lavoro"],
                        "until": (today - timedelta(days=1)).isoformat()}, "notify", "Passa da Ikea")
            assert await t.emit("fam_u1", "place.exit", _exit()) == 0          # era solo per ieri
            [r] = await t.list("fam_u1")
            assert r["expired"] and r["enabled"]
            await t.add("fam_u1", "fam", "u1", "Oggi", "place.exit", {"place": ["lavoro"],
                        "until": today.isoformat()}, "notify", "Oggi sì")
            assert await t.emit("fam_u1", "place.exit", _exit()) == 1
        finally:
            await db.close()
    asyncio.run(run())


def test_set_limits_only_restricts(tmp_path):
    async def run():
        db, t = await _rules(tmp_path)
        try:
            tid = await t.add("fam_u1", "fam", "u1", "X", "place.exit", {"place": ["lavoro"], "until": "2030-01-10"},
                              "notify", "x")
            assert await t.set_limits("fam_u1", tid, once=True, until="2030-02-01")
            [r] = await t.list("fam_u1")
            assert r["cond"]["once"] and r["cond"]["until"] == "2030-01-10"   # non si allunga
            assert not await t.set_limits("fam_u2", tid, once=True)           # regola di un altro
        finally:
            await db.close()
    asyncio.run(run())


def test_cleanup_removes_finished_rules_after_a_week(tmp_path):
    async def run():
        db, t = await _rules(tmp_path)
        try:
            old = (date.today() - timedelta(days=10)).isoformat()
            a = await t.add("fam_u1", "fam", "u1", "Vecchia", "place.exit", {"place": ["x"], "until": old}, "notify", "x")
            b = await t.add("fam_u1", "fam", "u1", "Sempre", "place.exit", {"place": ["x"]}, "notify", "x")
            c = await t.add("fam_u1", "fam", "u1", "Fatta", "place.exit", {"place": ["x"], "once": True}, "notify", "x")
            ten_days = int((time.time() - 10 * 86400) * 1000)
            await db.execute("UPDATE triggers SET enabled=0, last_fired=? WHERE id=?", (ten_days, c))
            await db.commit()
            assert await t.cleanup() == 2
            assert [r["id"] for r in await t.list("fam_u1")] == [b]
            _ = a
        finally:
            await db.close()
    asyncio.run(run())


def test_describe_shows_limits():
    d = tr.describe("place.exit", {"place": ["lavoro"], "once": True, "until": "2026-12-16"}, "notify", "Ikea")
    assert d.endswith("(una volta sola, fino al 16/12)")


def test_tool_create_and_change_with_limits(tmp_path, monkeypatch):
    from alfred_agents import assistant_tools as at_
    from alfred_agents.tools import Turn, current_turn
    cards = []

    async def fake_propose(kind, title, summary, execute, details=None, **kw):
        cards.append((summary, details, execute))
        return "card"
    monkeypatch.setattr(at_, "_propose", fake_propose)

    async def run():
        db, t = await _rules(tmp_path)
        tr.configure(t)
        token = current_turn.set(Turn(user_id="fam_u1", profile={}, default_city="Roma", tz="Europe/Rome",
                                      household="fam", user_text=""))
        try:
            today = datetime.now(Z).date().isoformat()
            await tr.trigger_create.ainvoke({"name": "Ikea", "event": "place.exit", "action": "notify",
                                             "text": "Passa da Ikea", "place": ["lavoro"], "una_volta": True,
                                             "fino_al": today})
            summary, details, execute = cards[0]
            assert "una volta sola" in summary and "Una volta sola" in details[1]
            res = await execute()
            assert res["status"] == "done"
            past = await tr.trigger_create.ainvoke({"name": "X", "event": "place.exit", "action": "notify",
                                                    "text": "x", "place": ["lavoro"], "fino_al": "2020-01-01"})
            assert "passato" in past
            tid = (await t.list("fam_u1"))[0]["id"]
            out = await tr.trigger_change.ainvoke({"trigger_id": tid})
            assert "eliminata" in out and await t.list("fam_u1") == []
        finally:
            current_turn.reset(token)
            tr.configure(None)
            await db.close()
    asyncio.run(run())


def test_notify_rule_goes_to_history_with_number_and_drop_button():
    import types
    from alfred_agents.service import AlfredService
    svc = AlfredService.__new__(AlfredService)
    sent, saved = [], []

    async def push(uid, title, body, tag=""):
        return True

    async def broadcast(uid, env):
        sent.append(env)

    async def aupdate_state(config, values, as_node=None):
        saved.append(values["messages"][0])

    svc.push = push
    svc.hub = types.SimpleNamespace(broadcast=broadcast)
    svc.graph = types.SimpleNamespace(aupdate_state=aupdate_state)
    svc.registry = types.SimpleNamespace(orchestrator_name="alfred")
    rule = {"id": 12, "name": "Ikea", "userId": "fam_u1", "cond": {"place": ["lavoro"]}}
    asyncio.run(svc.notify_rule(rule, "⚡ Ikea", "Passa da Ikea"))
    assert sent[0]["payload"]["suggestion"]["accept"].startswith("Elimina la regola n° 12")
    assert saved[0].content == "[Avviso della regola n° 12 «Ikea»] Passa da Ikea"
    assert saved[0].id == sent[0]["id"]
    sent.clear(), saved.clear()
    asyncio.run(svc.notify_rule({**rule, "cond": {"once": True}}, "⚡ Ikea", "Passa da Ikea"))
    assert "suggestion" not in sent[0]["payload"] and "ora è chiusa" in saved[0].content
