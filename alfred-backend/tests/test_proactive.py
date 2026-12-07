"""Abitudini dettagliate (habits.py) e motore proattivo (proactive.py)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from alfred_agents.habits import analyze, patterns_text
from alfred_agents.household import Household
from alfred_agents.plans import DAYS
from alfred_agents.proactive import ProactiveEngine
from alfred_agents.store import Store

TZ = "Europe/Rome"
Z = ZoneInfo(TZ)
UID = "fam_marco"
TODAY = date(2026, 12, 1)   # martedì


def ts(d: date, hh: int, mm: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=Z).timestamp() * 1000)


def plan_app(domain: str, items_by_day: dict[str, list[dict]], start: str | None = None) -> dict:
    return {"domain": domain, "id": "p1", "startDate": start,
            "days": [{"day": d, "items": items_by_day.get(d, [])} for d in DAYS]}


TRAINING = plan_app("training", {d: [{"time": "07:00", "title": "Squat"}, {"time": "07:15", "title": "Plank"}]
                                 for d in ("MON", "WED", "FRI")})
NUTRITION = plan_app("nutrition", {d: [{"time": "08:00", "title": "Colazione"}, {"time": "12:30", "title": "Pranzo"}]
                                   for d in DAYS})


def check(domain, d: date, title, hh, mm=0, done=True):
    return {"domain": domain, "date": d.isoformat(), "title": title, "done": done, "ts": ts(d, hh, mm)}


def past(n):
    return [TODAY - timedelta(days=i) for i in range(1, n + 1)]


# --------------------------------------------------------------------------- habits.analyze
def test_giorni_senza_spunte_contano_come_saltati():
    days = [d for d in past(14) if DAYS[d.weekday()] in ("MON", "WED", "FRI")]
    first, rest = days[-1], days[:-1]
    ev = [check("training", first, "Squat", 19), check("training", first, "Plank", 19, 10)]
    ev += [check("training", d, "Squat", 19, 5) for d in rest[:2]]
    p = analyze({"training": TRAINING}, ev, [], TODAY, TZ).get("training")
    # dal primo giorno con spunte: tutti i giorni di programma, compresi quelli senza nessuna spunta
    assert p.days == len(days)
    assert p.skipped_days == len(days) - 3
    assert p.done == 4 and p.total == 2 * len(days)


def test_chi_non_spunta_mai_non_risulta_che_salta():
    assert analyze({"training": TRAINING}, [], [], TODAY, TZ).domains == {}


def test_voce_saltata_spesso_e_ora_di_allenamento():
    days = [d for d in past(21) if DAYS[d.weekday()] in ("MON", "WED", "FRI")]
    ev = [check("training", d, "Squat", 19, 10) for d in days]
    ev.append(check("training", days[0], "Plank", 19, 30))
    p = analyze({"training": TRAINING}, ev, [], TODAY, TZ).get("training")
    assert [t for t, *_ in p.skipped_items] == ["Plank"]
    assert p.usual_start == "19:10" and p.planned_start == "07:00"
    text = "\n".join(patterns_text(analyze({"training": TRAINING}, ev, [], TODAY, TZ)))
    assert "«Plank» fatta 1 volte" in text and "verso le 19:10 (il programma prevede le 07:00)" in text


def test_giorno_difficile():
    ev = []
    for d in past(28):
        if d.weekday() == 3:   # il giovedì non si fa niente
            continue
        ev += [check("nutrition", d, "Colazione", 8), check("nutrition", d, "Pranzo", 12, 40)]
    p = analyze({"nutrition": NUTRITION}, ev, [], TODAY, TZ).get("nutrition")
    assert [wd for wd, _ in p.weak_days] == [3]
    assert p.timing == []   # pranzo alle 12:40: entro i 45 minuti, niente da segnalare


def test_orario_reale_dei_pasti_dalla_foto_prima_che_dalla_spunta():
    ev, meals = [], []
    for d in past(6):
        ev.append(check("nutrition", d, "Pranzo", 15))               # spuntato tardi…
        meals.append({"date": d.isoformat(), "title": "Pasta al pomodoro", "plannedItemIndex": 1,
                      "ts": ts(d, 13, 45)})                          # …ma la foto era alle 13:45
    p = analyze({"nutrition": NUTRITION}, ev, meals, TODAY, TZ).get("nutrition")
    assert len(p.timing) == 1
    t = p.timing[0]
    assert (t.title, t.planned, t.usual, t.delta_min) == ("Pranzo", "12:30", "13:45", 75)


def test_spunte_del_giorno_dopo_non_danno_l_orario():
    ev = [{**check("nutrition", d, "Pranzo", 13, 50), "ts": ts(d + timedelta(days=1), 9)} for d in past(5)]
    p = analyze({"nutrition": NUTRITION}, ev, [], TODAY, TZ).get("nutrition")
    assert p.timing == [] and p.done == 5


# --------------------------------------------------------------------------- motore proattivo
class FakeHub:
    def __init__(self):
        self.sent = []

    async def broadcast(self, uid, env):
        self.sent.append((uid, env))


class FakeGraph:
    async def aupdate_state(self, *a, **k):
        pass


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    household = Household(store.db)
    await household.setup()
    pushes = []

    async def push(uid, title, body, tag="briefing"):
        pushes.append((uid, title, tag))
        return True

    svc = SimpleNamespace(store=store, household=household, trips=None, study=None, hub=FakeHub(), graph=FakeGraph(),
                          registry=SimpleNamespace(label=lambda n: n), s=SimpleNamespace(timezone=TZ), push=push)
    await store.update_settings(UID, {"x": 1})
    yield svc, ProactiveEngine(svc), pushes
    await store.close()


def at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=Z).astimezone(ZoneInfo("UTC"))


async def _training_plan(store, start=None):
    app = plan_app("training", {DAYS[TODAY.weekday()]: [{"time": "07:00", "title": "Squat"}]}, start)
    await store.save_plan(UID, "training", "p1", "active", {}, app)


async def test_allenamento_non_fatto_la_sera(env):
    svc, eng, pushes = env
    await _training_plan(svc.store)
    assert await eng.tick(at(TODAY, 17)) == []                     # troppo presto
    sent = await eng.tick(at(TODAY, 18, 40))
    assert sent == [(UID, f"training_today:{TODAY}")]
    payload = svc.hub.sent[0][1]["payload"]
    assert payload["suggestion"]["acceptLabel"] == "Sì, versione corta" and payload["agent"] == "personal_trainer"
    assert pushes[0][2] == "proactive"
    assert await eng.tick(at(TODAY, 21, 45)) == []                 # stessa occasione + ore di silenzio


async def test_niente_proposta_se_l_allenamento_e_fatto_o_non_e_iniziato(env):
    svc, eng, _ = env
    await _training_plan(svc.store)
    await svc.store.log_event(UID, "plan.progress", check("training", TODAY, "Squat", 7), "training")
    assert await eng.tick(at(TODAY, 19)) == []
    await _training_plan(svc.store, start=(TODAY + timedelta(days=6)).isoformat())
    await svc.store.db.execute("DELETE FROM events")
    assert await eng.tick(at(TODAY, 19)) == []


async def test_dispensa_tetto_giornaliero_e_pausa(env):
    svc, eng, _ = env
    await svc.household.pantry_set("fam", [{"name": "yogurt", "qty": 2, "unit": "pz",
                                           "expires": (TODAY + timedelta(days=1)).isoformat()}])
    await svc.household.db.execute("UPDATE pantry SET expires=?", ((TODAY + timedelta(days=1)).isoformat(),))
    await svc.household.db.commit()
    await _training_plan(svc.store)
    assert await eng.tick(at(TODAY, 17)) == [(UID, f"pantry:{TODAY}")]
    assert await eng.tick(at(TODAY, 19)) == []                     # meno di 3 ore dalla precedente
    st = (await svc.store.settings(UID))["proactive_state"]
    st["last_ts"] -= 4 * 3600
    await svc.store.update_settings(UID, {"proactive_state": st})
    assert await eng.tick(at(TODAY, 19)) == [(UID, f"training_today:{TODAY}")]
    st = (await svc.store.settings(UID))["proactive_state"]
    st["last_ts"] -= 4 * 3600
    await svc.store.update_settings(UID, {"proactive_state": st})
    assert await eng.tick(at(TODAY, 21)) == []                     # massimo 2 al giorno

    # due "no grazie" di fila alla stessa regola: in pausa
    ids = list(st["pending"])
    pantry_id = next(i for i in ids if st["pending"][i]["rule"] == "pantry")
    await eng.feedback(UID, pantry_id, accepted=False)
    tomorrow = TODAY + timedelta(days=1)
    await svc.household.db.execute("UPDATE pantry SET expires=?", (tomorrow.isoformat(),))
    await svc.household.db.commit()
    await svc.store.db.execute("DELETE FROM plans")
    await svc.store.db.commit()
    assert await eng.tick(at(tomorrow, 17)) == [(UID, f"pantry:{tomorrow}")]
    sid = svc.hub.sent[-1][1]["payload"]["suggestion"]["id"]
    await eng.feedback(UID, sid, accepted=False)
    st = (await svc.store.settings(UID))["proactive_state"]
    assert "pantry" in st["muted"]
    later = TODAY + timedelta(days=2)
    await svc.household.db.execute("UPDATE pantry SET expires=?", (later.isoformat(),))
    await svc.household.db.commit()
    assert await eng.tick(at(later, 17)) == []


async def test_spento_dall_utente(env):
    svc, eng, _ = env
    await _training_plan(svc.store)
    await svc.store.update_settings(UID, {"proactive": {"enabled": False}})
    assert await eng.tick(at(TODAY, 19)) == []


async def test_proposta_di_spostare_il_pranzo(env):
    svc, eng, _ = env
    await svc.store.save_plan(UID, "nutrition", "n1", "active", {}, NUTRITION)
    for d in past(6):
        await svc.store.log_event(UID, "meal.log", {"date": d.isoformat(), "title": "Pranzo", "plannedItemIndex": 1,
                                                    "ts": ts(d, 13, 50)}, "nutrition", ts(d, 13, 50))
        await svc.store.log_event(UID, "plan.progress", check("nutrition", d, "Pranzo", 13, 52), "nutrition",
                                  ts(d, 13, 52))
    sent = await eng.tick(at(TODAY, 11))
    assert sent == [(UID, "meal_time:12:30")]
    s = svc.hub.sent[0][1]["payload"]
    assert "alle 13:45" in s["text"] and "dalle 12:30 alle 13:45" in s["suggestion"]["accept"]


# --------------------------------------------------------------------------- Consigliere
class FakeOverview:
    def __init__(self, data):
        self.data = data

    async def get(self, uid, tz, now=None):
        return {**self.data, "now": now.strftime("%Y-%m-%d %H:%M")}


class FakeBrain:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def compose(self, skill, instruction, data):
        self.calls.append(data)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


RAINY = {"tz": TZ, "weather": {"city": "Roma", "desc": "pioggia", "tmin": 8, "tmax": 12, "rain_prob": 85},
         "plans": {"training": [{"time": "18:30", "title": "Corsa 5 km"}]}, "events": [], "home": None,
         "trips": [], "study": None, "money": None, "progress": {}}


async def test_consigliere_pioggia_e_corsa(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(RAINY)
    svc.brain = FakeBrain("Piove all'85% a Roma, la corsa delle 18:30 è a rischio: ti preparo un circuito in casa?")
    assert await eng.tick(at(TODAY, 7, 30)) == []                        # ore di silenzio
    sent = await eng.tick(at(TODAY, 9))
    assert sent == [(UID, f"advisor:{TODAY}:rain-training")]
    p = svc.hub.sent[0][1]["payload"]
    assert p["text"].startswith("Piove all'85%") and p["agent"] == "personal_trainer"
    assert p["suggestion"]["rule"] == "advisor:rain-training"
    assert "Corsa 5 km" in p["suggestion"]["accept"] and "Non cambiare il programma" in p["suggestion"]["accept"]
    assert "pioggia al 85%" in svc.brain.calls[0] and "Quadro della giornata" in svc.brain.calls[0]
    assert await eng.tick(at(TODAY, 13)) == []                          # stesso consiglio: non si ripete


async def test_consigliere_fuori_finestra_e_testo_di_riserva(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(RAINY)
    svc.brain = FakeBrain(RuntimeError("groq giù"))
    assert await eng.tick(at(TODAY, 16, 30)) == []                      # la finestra è passata
    sent = await eng.tick(at(TODAY + timedelta(days=1), 10))
    assert sent and "Vuoi un'alternativa al chiuso per oggi?" in svc.hub.sent[0][1]["payload"]["text"]
    svc.brain = FakeBrain("x" * 400)                                     # troppo lungo: riserva
    from alfred_agents.advisor import ADVICE, polish
    from alfred_agents.overview import signals
    s = signals({**RAINY, "now": f"{TODAY} 09:00"})[0]
    assert await polish(svc.brain, s, "riserva?") == "riserva?"


async def test_consigliere_due_no_mettono_in_pausa_il_tipo(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(RAINY)
    svc.brain = FakeBrain("Piove: alternativa al chiuso?")
    for i in range(2):
        day = TODAY + timedelta(days=i)
        assert await eng.tick(at(day, 9))
        sid = svc.hub.sent[-1][1]["payload"]["suggestion"]["id"]
        await eng.feedback(UID, sid, accepted=False)
    assert await eng.tick(at(TODAY + timedelta(days=2), 9)) == []        # in pausa per 30 giorni
