"""«Esci adesso» (leave_by.py, docs/ESCI_ADESSO.md)."""
import asyncio
import types
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from alfred_agents import leave_by as lb
from alfred_agents import triggers as tr

Z = ZoneInfo("Europe/Rome")


def test_physical_location_skips_online_meetings():
    assert lb.is_physical("Via Roma 1, Milano")
    assert not lb.is_physical("https://meet.google.com/abc")
    assert not lb.is_physical("Microsoft Teams Meeting teams.microsoft.com")
    assert not lb.is_physical("")


def test_stage_sequence():
    start = datetime(2026, 12, 16, 10, 0, tzinfo=Z)
    dep = lb.departure(start, 25, 10)            # 9:25
    assert dep.strftime("%H:%M") == "09:25"
    at = lambda h, m: datetime(2026, 12, 16, h, m, tzinfo=Z)  # noqa: E731
    assert lb.stage(at(9, 0), start, dep, set()) is None
    assert lb.stage(at(9, 16), start, dep, set()) == "soon"
    assert lb.stage(at(9, 16), start, dep, {"soon"}) is None
    assert lb.stage(at(9, 26), start, dep, {"soon"}) == "now"
    assert lb.stage(at(9, 26), start, dep, set()) == "now"            # il «tra poco» saltato non blocca
    assert lb.stage(at(9, 31), start, dep, {"soon", "now"}) == "late"
    assert lb.stage(at(9, 31), start, dep, set()) == "now"            # prima l'«esci adesso», poi il ritardo
    assert lb.stage(at(10, 1), start, dep, set()) is None             # impegno già iniziato


def test_prefs_defaults_and_limits():
    assert lb.LeaveBy.prefs({}) == {"mode": "auto", "margin": 10, "on": True}
    assert lb.LeaveBy.prefs({"leave_mode": "razzo", "leave_margin": 500, "leave_alerts": False}) == \
        {"mode": "auto", "margin": 60, "on": False}


def test_maps_url():
    u = lb.maps_url((45.46421, 9.19), "mezzi")
    assert "destination=45.46421%2C9.19000" in u and "travelmode=transit" in u


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_travel_google_with_traffic():
    seen = {}

    def handler(req):
        seen["key"] = req.headers.get("X-Goog-Api-Key")
        seen["body"] = req.content
        return httpx.Response(200, json={"routes": [{"duration": "1501s", "distanceMeters": 12000}]})

    t = lb.Travel(key="k", http=_client(handler))
    assert asyncio.run(t.minutes((45.0, 9.0), (45.1, 9.1), "auto")) == (26, "google")
    assert seen["key"] == "k" and b"TRAFFIC_AWARE" in seen["body"]


def test_travel_falls_back_to_osrm_when_google_fails():
    def handler(req):
        if "routes.googleapis" in str(req.url):
            return httpx.Response(403, json={"error": "API not enabled"})
        return httpx.Response(200, json={"routes": [{"duration": 1200.0}]})

    t = lb.Travel(key="k", http=_client(handler))
    assert asyncio.run(t.minutes((45.0, 9.0), (45.1, 9.1), "auto")) == (25, "osrm")   # 20 min × 1,25


def test_travel_walking_without_key_is_an_estimate():
    t = lb.Travel(key="", http=_client(lambda req: httpx.Response(500)))
    mins, src = asyncio.run(t.minutes((45.0, 9.0), (45.009, 9.0), "piedi"))   # ~1 km
    assert src == "stima" and 14 <= mins <= 17


def test_leave_time_trigger_event():
    assert "leave.time" in tr.EVENTS
    data = {"subject": "Dentista", "place": "Via Roma 1", "event_id": "e1", "day": "2026-12-16"}
    assert tr.matches("leave.time", {}, data)
    assert tr.matches("leave.time", {"contains": ["dentista"]}, data)
    assert not tr.matches("leave.time", {"contains": ["palestra"]}, data)
    assert tr.event_key("leave.time", data) == "leave:e1:2026-12-16"


# ----------------------------------------------------------------------- giro completo con finti servizi
class _Store:
    def __init__(self):
        self.st = {"fam_u1": {}}

    async def all_settings(self):
        return self.st

    async def settings(self, uid):
        return self.st[uid]

    async def update_settings(self, uid, patch):
        self.st[uid].update(patch)
        return self.st[uid]

    async def timezone(self, uid, default):
        return "Europe/Rome"


class _Places:
    def __init__(self):
        self.here = {"place": {"id": 1, "name": "Casa", "lat": 45.0, "lng": 9.0}, "since": 0}

    async def current(self, uid):
        return self.here

    async def find(self, uid, name):
        return []

    async def geocode(self, address):
        return 45.1, 9.1, address

    async def phone_position(self, uid):
        return "non serve"


class _Travel:
    key = "k"

    async def minutes(self, o, d, mode, depart_at=None):
        return 25, "google"


def _svc(start):
    sent = []

    async def push(uid, title, body, tag="", dest="chat"):
        sent.append(("push", title, body))
        return True

    async def broadcast(uid, env):
        sent.append(("chat", env["payload"]))

    async def list_events(uid, a, b, tz, max_results=10):
        return [{"id": "e1", "title": "Dentista", "start": start.strftime("%Y-%m-%d %H:%M"),
                 "location": "Via Roma 1, Milano", "all_day": False},
                {"id": "e2", "title": "Call", "start": start.strftime("%Y-%m-%d %H:%M"),
                 "location": "https://meet.google.com/x", "all_day": False}]

    svc = types.SimpleNamespace(
        store=_Store(), places=_Places(), push=push, hub=types.SimpleNamespace(broadcast=broadcast),
        google=types.SimpleNamespace(enabled=True, calendar=types.SimpleNamespace(list_events=list_events)),
        s=types.SimpleNamespace(timezone="Europe/Rome"), triggers=None)
    return svc, sent


def test_tick_sends_leave_now_once_with_navigation(monkeypatch):
    real_now = datetime.now(Z).replace(second=0, microsecond=0)
    if not (7 <= real_now.hour < 21):     # il giro lavora solo di giorno: sposto «adesso» alle 12
        fake = real_now.replace(hour=12)
        class _DT(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake
        monkeypatch.setattr(lb, "datetime", _DT)
        real_now = fake
    start = real_now + timedelta(minutes=34)           # 25 di viaggio + 10 di margine → partenza tra -1 min
    svc, sent = _svc(start)
    leave = lb.LeaveBy(svc, travel=_Travel())
    assert asyncio.run(leave.tick()) == 1
    chat = [s[1] for s in sent if s[0] == "chat"][0]
    assert chat["text"].startswith("Esci adesso per «Dentista»")
    assert chat["link"]["label"] == "Naviga"
    assert asyncio.run(leave.tick()) == 0              # non si ripete
    assert svc.store.st["fam_u1"]["leave_sent"]["e1:" + start.strftime("%Y-%m-%d %H:%M")] == ["now", "soon"]


def test_maps_key_falls_back_to_places_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "places")
    assert lb.Travel().key == "places"
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "maps")
    assert lb.Travel().key == "maps"
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY")
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY")
    assert lb.Travel().key == ""


def test_traffic_level():
    assert lb.traffic_level(21, 20) == "scorrevole"
    assert lb.traffic_level(25, 20) == "un po' di traffico"
    assert lb.traffic_level(31, 20) == "intenso"
    assert lb.traffic_level(52, 40) == "un po' di traffico"   # +12 su 40: sotto il 35% e sotto i 14 min
    assert lb.traffic_level(25, None) is None


class _Route:
    def __init__(self, r):
        self.r, self.key = r, "k"

    async def route(self, o, d, mode, depart_at=None):
        self.args = (o, d, mode)
        return self.r


class _PlacesT(_Places):
    def __init__(self, saved=None, here=None, geo=None, phone=(45.0, 9.0, 10)):
        self.saved, self.here, self.geo, self.phone = saved or [], here, geo, phone

    async def find(self, uid, name):
        return [p for p in self.saved if p["name"].lower() == name.lower() or p.get("kind") == name.lower()]

    async def geocode(self, address):
        return self.geo

    async def phone_position(self, uid):
        return self.phone


def _lb_with(places, route):
    svc, _ = _svc(datetime.now(Z))
    svc.places = places
    return lb.LeaveBy(svc, travel=_Route(route))


def test_traffic_to_saved_home_with_google():
    casa = {"name": "Casa", "kind": "casa", "lat": 45.2, "lng": 9.2}
    leave = _lb_with(_PlacesT(saved=[casa]), {"minutes": 28, "static": 20, "km": 14.2, "source": "google"})
    out = asyncio.run(leave.traffic("fam_u1", "casa"))
    assert out.startswith("Verso Casa: 28 min in auto con il traffico di adesso (a strada libera 20 min, +8 min)")
    assert "Traffico: un po' di traffico" in out and "maps/dir" in out


def test_traffic_without_google_says_so():
    leave = _lb_with(_PlacesT(geo=(45.3, 9.3, "Via Roma")), {"minutes": 25, "static": None, "km": 18, "source": "osrm"})
    out = asyncio.run(leave.traffic("fam_u1", "via Roma 1, Milano"))
    assert "senza traffico in tempo reale" in out and "Routes API" in out


def test_traffic_unknown_home_and_already_there():
    leave = _lb_with(_PlacesT(), None)
    assert "questa è casa mia" in asyncio.run(leave.traffic("fam_u1", "casa"))
    casa = {"name": "Casa", "kind": "casa", "lat": 45.0, "lng": 9.0}
    leave = _lb_with(_PlacesT(saved=[casa]), None)
    assert asyncio.run(leave.traffic("fam_u1", "")) == "Sei già a Casa."
