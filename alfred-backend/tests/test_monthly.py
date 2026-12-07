"""Resoconto mensile: dati calcolati in codice, una sezione per agent con dati, quando parte e quando no."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiosqlite
import pytest

from alfred_agents.monthly import MonthlyReports, MonthlyScheduler, month_bounds, month_label, previous_month
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.study import Study

TZ = "Europe/Rome"
UID = "fam_marco"
REG = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")


def ms(d: date, h=12) -> int:
    return int(datetime(d.year, d.month, d.day, h, tzinfo=ZoneInfo(TZ)).timestamp() * 1000)


class FakeBrain:
    def __init__(self):
        self.calls = []

    async def compose(self, skill, instruction, data):
        self.calls.append((skill, instruction, json.loads(data)))
        return f"Testo di {skill}"


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "m.db")).open()
    study = Study(store.db)
    await study.setup()
    brain = FakeBrain()
    rep = MonthlyReports(store.db, store, brain, REG, study)
    await rep.setup()
    yield store, study, brain, rep
    await store.close()


def test_mesi():
    assert previous_month(date(2026, 12, 1)) == "2026-11" and previous_month(date(2027, 1, 2)) == "2026-12"
    first, nxt, start, end = month_bounds("2026-11", TZ)
    assert (first, nxt) == (date(2026, 11, 1), date(2026, 12, 1)) and start < end
    assert month_bounds("2026-12", TZ)[1] == date(2027, 1, 1)
    assert month_label("2026-11") == "novembre 2026"


async def test_sezioni_solo_per_chi_ha_dati(env):
    store, study, brain, rep = env
    nov = date(2026, 11, 10)
    for i, kcal in enumerate((1800, 2600)):
        d = date(2026, 11, 10 + i)
        await store.log_event(UID, "meal.log", {"date": d.isoformat(), "kcal": kcal, "ts": ms(d)}, "nutrition", ms(d))
    await store.log_event(UID, "body.weight", {"weightKg": 81.0}, "nutrition", ms(date(2026, 11, 2)))
    await store.log_event(UID, "body.weight", {"weightKg": 79.6}, "nutrition", ms(date(2026, 11, 28)))
    await store.log_event(UID, "meal.log", {"date": "2026-12-02", "kcal": 999}, "nutrition", ms(date(2026, 12, 2)))
    await store.update_profile(UID, {"weight_kg": 79.6, "height_cm": 180, "age": 40, "sex": "M",
                                     "activity_level": "moderato"})
    report = await rep.generate(UID, "2026-11", TZ)
    assert [s["agent"] for s in report["sections"]] == ["nutritionist"]       # niente allenamento né studio
    s = report["sections"][0]
    assert s["text"] == "Testo di nutritionist" and s["emoji"] == "🍽️" and report["title"] == "Resoconto di novembre 2026"
    data = brain.calls[0][2]["dati"]
    assert data["meals_logged"] == 2 and data["avg_kcal_logged_days"] == 2200      # dicembre escluso
    assert (data["weight_start"], data["weight_end"]) == (81.0, 79.6)
    assert data["daily_target_kcal"] and data["days_over_target"] == 0
    assert {"label": "peso", "value": "-1.4 kg"} in s["stats"]
    assert "novembre" in brain.calls[0][1] and "dicembre" in brain.calls[0][1]      # mese e mese dopo


async def test_studio_con_ripassi_e_tappe(env, monkeypatch):
    store, study, brain, rep = env
    import alfred_agents.study as st_mod
    monkeypatch.setattr(st_mod.time, "time", lambda: ms(date(2026, 11, 20)) / 1000)
    pid = await study.create(UID, "Flutter", None, None, None, None, ["Widget", "Stato"])
    await study.add_cards(UID, pid, [("a", "b"), ("c", "d")], date(2026, 11, 20))
    cards = (await study.app_data(UID, date(2026, 11, 20)))["paths"][0]["card_list"]
    await study.review(UID, cards[0]["id"], True, date(2026, 11, 20))
    await study.review(UID, cards[1]["id"], False, date(2026, 11, 20))
    await study.set_topic(UID, pid, 1, "done", None)
    report = await rep.generate(UID, "2026-11", TZ)
    assert [s["agent"] for s in report["sections"]] == ["istruzione"]
    data = brain.calls[-1][2]["dati"]["subjects"]["Flutter"]
    assert data == {"reviews": 2, "correct_pct": 50, "topics_completed": ["Widget"]}
    assert {"label": "tappe completate", "value": "1"} in report["sections"][0]["stats"]


async def test_mese_vuoto(env):
    store, study, brain, rep = env
    assert await rep.generate(UID, "2026-11", TZ) is None and brain.calls == []


async def test_quando_parte(env):
    store, study, brain, rep = env
    await store.update_settings(UID, {"x": 1})
    await store.log_event(UID, "workout.session", {"kcal": 300, "date": "2026-11-15"}, "training", ms(date(2026, 11, 15)))
    delivered = []

    async def deliver(uid, report):
        delivered.append((uid, report["month"]))

    async def tz(uid):
        return TZ

    sch = MonthlyScheduler(rep, deliver, store.user_ids, tz)
    at = lambda d, h: datetime(d.year, d.month, d.day, h, tzinfo=ZoneInfo(TZ)).astimezone(ZoneInfo("UTC"))  # noqa
    assert await sch.tick(at(date(2026, 12, 1), 8)) == []              # prima delle 9
    assert await sch.tick(at(date(2026, 12, 1), 9)) == [(UID, "2026-11")]
    assert await sch.tick(at(date(2026, 12, 1), 15)) == []             # una volta sola
    assert delivered == [(UID, "2026-11")]
    assert [s["agent"] for s in (await rep.get(UID, "2026-11"))["sections"]] == ["personal_trainer"]
    assert await sch.tick(at(date(2026, 12, 10), 10)) == []            # oltre i giorni di recupero
    # mese senza dati: segnato vuoto, non ricontrollato, non mostrato nell'elenco
    assert await sch.tick(at(date(2027, 1, 2), 10)) == []
    assert await rep.get(UID, "2026-12") is not None
    assert [r["month"] for r in await rep.list(UID)] == ["2026-11"]


async def test_consegna_e_richiesta_dall_app(env):
    from types import SimpleNamespace
    from alfred_agents.service import AlfredService
    store, study, brain, rep = env
    await store.log_event(UID, "workout.session", {"kcal": 300, "date": "2026-11-15"}, "training", ms(date(2026, 11, 15)))
    sent, saved, pushes = [], [], []

    class Hub:
        async def broadcast(self, uid, env_):
            sent.append(env_)

    class Graph:
        async def aupdate_state(self, cfg, values, as_node):
            saved.extend(values["messages"])

    class Conn:
        user = SimpleNamespace(id=UID)

        async def send(self, env_):
            sent.append(env_)

    async def push(uid, title, body, tag="briefing", dest="chat"):
        pushes.append((title, dest))
        return True

    svc = SimpleNamespace(reports=rep, store=store, hub=Hub(), graph=Graph(), push=push,
                          s=SimpleNamespace(timezone=TZ))
    svc.deliver_report = lambda uid, r, push=True: AlfredService.deliver_report(svc, uid, r, push)
    await AlfredService.on_reports(svc, Conn(), {"type": "report.generate", "payload": {"month": "2026-11"}})
    card = next(e for e in sent if e["type"] == "report.card")
    assert card["payload"]["month"] == "2026-11" and pushes == []          # chiesto dall'app: niente notifica
    assert saved[0].id == card["id"] and "Personal Trainer: Testo di personal_trainer" in saved[0].content
    assert sent[-1]["type"] == "reports.data" and sent[-1]["payload"]["reports"][0]["month"] == "2026-11"
    await AlfredService.on_reports(svc, Conn(), {"type": "report.generate", "payload": {"month": "novembre"}})
    assert any(e["type"] == "error" and e["payload"]["code"] == "bad_request" for e in sent)
    await AlfredService.on_reports(svc, Conn(), {"type": "report.generate", "payload": {"month": "2026-10"}})
    assert any(e["type"] == "error" and e["payload"]["code"] == "empty" for e in sent)
    await AlfredService.deliver_report(svc, UID, await rep.get(UID, "2026-11"))
    assert pushes == [("📊 Resoconto di novembre 2026", "reports")]
