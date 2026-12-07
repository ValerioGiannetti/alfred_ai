import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from alfred_agents.overview import DayOverview, overview_text, signals

Z = ZoneInfo("Europe/Rome")


def _data(**kw):
    base = {"now": "2026-12-04 09:00", "tz": "Europe/Rome", "events": [], "events_tomorrow": None,
            "weather": None, "weather_tomorrow": None, "plans": {}, "plans_tomorrow": {}, "progress": {},
            "home": None, "trips": [], "study": None, "devops": None, "money": None}
    base.update(kw)
    return base


def test_testo_compatto_senza_sezioni_vuote():
    txt = overview_text(_data(
        events=[{"start": "2026-12-04T10:00", "end": "2026-12-04T11:00", "title": "Riunione"}],
        weather={"city": "Roma", "desc": "pioggia", "tmin": 8, "tmax": 13, "rain_prob": 80},
        plans={"training": [{"time": "18:30", "title": "Corsa 5 km"}]},
        home={"due": [], "expiring": [{"name": "yogurt", "expires": "2026-12-05", "estimated": False}]}))
    assert "Agenda di oggi: 10:00–11:00 Riunione" in txt
    assert "Meteo oggi: pioggia, 8–13 °C, pioggia 80% (Roma)" in txt
    assert "Allenamento di oggi: 18:30 Corsa 5 km" in txt and "yogurt" in txt
    assert "Ripasso" not in txt and "Server" not in txt and "Pagamento" not in txt
    assert "Agenda di oggi: libera" in overview_text(_data())
    assert "Google non collegato" in overview_text(_data(events={"status": "Google non collegato"}))


def test_segnali_tra_domini():
    d = _data(
        weather={"city": "Roma", "desc": "pioggia", "tmin": 8, "tmax": 13, "rain_prob": 80},
        plans={"training": [{"time": "18:30", "title": "Corsa 5 km"}], "nutrition": [{"time": "13:00", "title": "Pranzo"}]},
        events=[{"start": "2026-12-04T18:00", "end": "2026-12-04T19:30", "title": "Dentista"}],
        home={"expiring": [{"name": "yogurt", "expires": "2026-12-05", "estimated": False}]},
        trips=[{"title": "Firenze", "destination": "Firenze", "days_left": 2, "todo": 4}],
        study={"due": {"Inglese": 12}},
        money=[{"title": "Bolletta luce", "due_date": "2026-12-06"}])
    keys = {s.key.split(":", 1)[1] for s in signals(d)}
    assert {"rain-training", "clash-training", "pantry", "trip-Firenze", "pay-Bolletta luce"} <= keys
    assert "study" not in keys                     # sera occupata (dentista fino alle 19:30)
    clash = next(s for s in signals(d) if s.key.endswith("clash-training"))
    assert "Dentista" in clash.fact and "18:30" in clash.fact
    pantry = next(s for s in signals(d) if s.key.endswith("pantry"))
    assert "piano alimentare" in pantry.fact


def test_nessun_segnale_in_una_giornata_tranquilla():
    d = _data(weather={"city": "Roma", "desc": "sereno", "tmin": 8, "tmax": 15, "rain_prob": 5},
              plans={"training": [{"time": "18:30", "title": "Corsa"}]})
    assert signals(d) == []


def test_allenamento_gia_passato_non_conta_per_la_sovrapposizione():
    d = _data(now="2026-12-04 20:00", plans={"training": [{"time": "18:30", "title": "Pesi"}]},
              events=[{"start": "2026-12-04T18:00", "end": "2026-12-04T19:00", "title": "Riunione"}])
    assert not any(s.key.endswith("clash-training") for s in signals(d))


class _Store:
    async def profile(self, uid): return {}


class _Builder:
    def __init__(self):
        self.store, self.study, self.devops, self.calls = _Store(), None, None, 0

    async def _none(self): return None
    async def _weather(self, *a): return None
    async def _events(self, *a):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("google giù")
        return []
    async def _plans(self, *a): return {}
    async def _progress(self, *a): return {}
    async def _home(self, *a): return None
    async def _trips(self, *a): return []
    async def _money(self, *a): return None


def test_cache_e_errori_tollerati():
    b = _Builder()
    ov = DayOverview(b)
    now = datetime(2026, 12, 4, 9, 0, tzinfo=Z)
    d1 = asyncio.run(ov.get("u", "Europe/Rome", now))
    assert d1["events"] is None                       # errore di una fonte: sezione vuota, il resto c'è
    asyncio.run(ov.get("u", "Europe/Rome", now))
    assert b.calls == 2                                # in cache: nessuna nuova chiamata
    ov.invalidate("u")
    asyncio.run(ov.get("u", "Europe/Rome", now))
    assert b.calls == 4
    asyncio.run(ov.get("u", "Europe/Rome", datetime(2026, 12, 5, 9, 0, tzinfo=Z)))
    assert b.calls == 6                                # giorno nuovo: si ricalcola
