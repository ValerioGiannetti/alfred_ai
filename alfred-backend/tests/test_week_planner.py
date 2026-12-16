"""Piano della settimana (week_planner.py): spazi liberi dell'agenda, spostamenti, testo e approvazione."""
from __future__ import annotations

from datetime import date, datetime, time as dtime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from alfred_agents import week_planner as wp
from alfred_agents.plans import DayOut, PlanItemOut, PlanOut

Z = ZoneInfo("Europe/Rome")
WEEK = [date(2026, 12, 21 + i) for i in range(7)]          # lunedì 21 → domenica 27


def _plan():
    sess = lambda d: DayOut(day=d, title="Forza", items=[PlanItemOut(time="18:00", title="Squat", sets=4, reps=10,
                                                                     rest_sec=90, duration_min=None)])
    return PlanOut(title="Scheda", days=[sess("MON"), sess("WED"), sess("FRI"), DayOut(day="TUE", items=[])])


def _ev(d: date, h0: int, m0: int, h1: int, m1: int):
    return (datetime.combine(d, dtime(h0, m0), Z), datetime.combine(d, dtime(h1, m1), Z))


def test_settimana_che_arriva():
    sunday = datetime(2026, 12, 20, 18, 30, tzinfo=Z)
    assert wp.week_dates(sunday) == WEEK
    wednesday = datetime(2026, 12, 23, 9, 0, tzinfo=Z)
    assert wp.week_dates(wednesday) == WEEK[2:]


def test_allenamenti_negli_spazi_liberi():
    events = {WEEK[0]: [],                                     # lunedì libero → resta
              WEEK[2]: [_ev(WEEK[2], 17, 30, 19, 30)],         # mercoledì: riunione alle 18 → altro orario
              WEEK[4]: [_ev(WEEK[4], 7, 0, 21, 30)]}           # venerdì pieno → un giorno di riposo libero
    out = wp.plan_training(_plan(), WEEK, events, Z)
    assert out["ok"] == ["MON"]
    wed = next(m for m in out["moves"] if m["from"] == "WED")
    assert wed["to"] == "WED" and wed["time"] != "18:00"
    assert wp.free_at(events[WEEK[2]], datetime.combine(WEEK[2], dtime.fromisoformat(wed["time"]), Z), 30)
    fri = next(m for m in out["moves"] if m["from"] == "FRI")
    assert fri["to"] in ("TUE", "THU", "SAT", "SUN") and fri["to"] != "FRI"
    assert out["stuck"] == []


def test_testo_e_giornate_piene():
    events = {WEEK[1]: [_ev(WEEK[1], 9, 0, 13, 0), _ev(WEEK[1], 14, 0, 17, 0)]}
    p = {"week": [d.isoformat() for d in WEEK], "training": {"moves": [{"from": "WED", "to": "WED", "time": "07:00",
                                                                        "why": "mercoledì alle 18:00 hai un impegno"}],
                                                             "ok": ["MON"], "stuck": []},
         "meals": ["lunedì: Colazione, Pranzo"], "has_nutrition": True, "expiring": ["Latte (scade il 22/12)"],
         "busy": wp.busy_days(WEEK, events), "birthdays": ["Luca (24/12)"], "has_calendar": True}
    t = wp.WeekPlanner.text(p)
    assert "dal 21/12 al 27/12" in t and "Mercoledì → alle 07:00" in t and "Latte" in t
    assert "martedì (2 impegni)" in t and "Luca (24/12)" in t and "Spesa" in t


async def test_approvazione_sposta_e_fa_la_spesa():
    calls = {"plan": None, "shopping": None, "settings": {}}

    class Store:
        async def settings(self, uid):
            return calls["settings"]

        async def update_settings(self, uid, d):
            calls["settings"].update(d)

        async def current_plan(self, uid, domain, status):
            return {"app": {"days": []}} if domain == "nutrition" else None

    class Household:
        async def shopping_from_plan(self, hh, plan_app, start, days, by=None, replace_plan=False):
            calls["shopping"] = (hh, start, days, replace_plan)
            return {"items": [{"name": "latte"}]}

    async def apply_plan(uid, domain, out):
        calls["plan"] = (domain, [(m.from_day, m.to_day, m.time, m.only_this_week) for m in out.move_days])
        return {"type": "plan.data"}

    sent = []

    async def broadcast(uid, env):
        sent.append(env)

    async def bfam(fam, env):
        sent.append(env)

    async def shopping_env(fam):
        return {"type": "shopping.data"}

    svc = SimpleNamespace(store=Store(), household=Household(), _apply_plan=apply_plan, _shopping_env=shopping_env,
                          hub=SimpleNamespace(broadcast=broadcast, broadcast_family=bfam))
    planner = wp.WeekPlanner(svc)
    assert "Non c'è un piano" in await planner.apply("fam_v")
    await planner.save_pending("fam_v", {"week": [d.isoformat() for d in WEEK], "has_nutrition": True,
                                         "training": {"moves": [{"from": "FRI", "to": "SAT", "time": "18:00"}]}})
    msg = await planner.apply("fam_v")
    assert calls["plan"] == ("training", [("FRI", "SAT", "18:00", True)])
    assert calls["shopping"] == ("fam", WEEK[0], 7, True)
    assert "1 allenamento spostato" in msg and "1 articoli" in msg
    assert calls["settings"]["week_plan_pending"] is None            # applicato una volta sola
