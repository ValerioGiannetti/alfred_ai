"""«Esci adesso»: Alfred guarda il prossimo impegno con un luogo e ti dice quando partire.

Come funziona (tutto CODICE, nessun modello):
- ogni 5 minuti, dalle 6 alle 23 (ora dell'utente), legge gli impegni delle prossime 3 ore da Google Calendar
  (al massimo ogni 15 minuti per utente) e tiene quelli con un luogo vero (non i link di Meet/Zoom/Teams);
- il luogo dell'impegno diventa coordinate con Nominatim (places.geocode), una volta, poi resta in cache;
- da dove parti: il luogo segnato in cui sei (place_state). Se non sei in nessun luogo, nelle 2 ore prima chiede
  la posizione al telefono (comando `location.now`), al massimo 3 volte per impegno;
- tempo di viaggio: Google Routes API con il traffico se c'è `GOOGLE_MAPS_API_KEY` (o, in mancanza, la
  `GOOGLE_PLACES_API_KEY` del concierge), altrimenti OSRM gratuito
  (senza traffico) con il 25% di margine. A piedi senza Google: 5 km/h in linea d'aria × 1,3;
- avvisi: «tra 10 minuti esci» e «esci adesso», con il pulsante Naviga (Google Maps). Se 5 minuti dopo sei ancora
  nello stesso luogo: «sei in ritardo», con la proposta di avvisare chi ti aspetta (il messaggio passa dalla card).
- all'«esci adesso» parte anche l'evento delle regole `leave.time`.

Impostazioni dell'utente (tool `avvisi_partenza`): `leave_alerts` (acceso di default), `leave_mode`
(auto | piedi | mezzi | bici), `leave_margin` (minuti di margine, default 10).
Nessuna cronologia: si tiene solo, per oggi, quali avvisi sono già partiti (`leave_sent`).
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{a},{b};{c},{d}"
MODES = {"auto": "DRIVE", "piedi": "WALK", "mezzi": "TRANSIT", "bici": "BICYCLE"}
MAPS_MODE = {"auto": "driving", "piedi": "walking", "mezzi": "transit", "bici": "bicycling"}
MODE_IT = {"auto": "in auto", "piedi": "a piedi", "mezzi": "con i mezzi", "bici": "in bici"}
ONLINE = re.compile(r"https?://|meet\.google|zoom\.us|teams\.microsoft|\bonline\b|\bvideochiamata\b", re.I)
HOURS = (6, 23)
LOOKAHEAD_H = 3
CALENDAR_EVERY_S = 900
PHONE_WINDOW_MIN = 120      # la posizione del telefono si chiede solo nelle 2 ore prima
PHONE_MAX = 3
PHONE_EVERY_S = 1500
TRAVEL_EVERY_S = 900        # tempo di viaggio ricalcolato al massimo ogni 15 minuti
SOON_MIN = 10               # primo avviso: 10 minuti prima dell'ora di partenza
LATE_MIN = 5
NEAR_M = 300                # già lì


def maps_key() -> str:
    """La chiave per Google Routes: `GOOGLE_MAPS_API_KEY`, altrimenti la stessa del concierge
    (`GOOGLE_PLACES_API_KEY`, stesso progetto Google Cloud con la Routes API abilitata)."""
    return os.getenv("GOOGLE_MAPS_API_KEY") or os.getenv("GOOGLE_PLACES_API_KEY") or ""


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def is_physical(location: str | None) -> bool:
    return bool(location and location.strip()) and not ONLINE.search(location)


def maps_url(dest: tuple[float, float], mode: str) -> str:
    return "https://www.google.com/maps/dir/?" + urlencode(
        {"api": 1, "destination": f"{dest[0]:.5f},{dest[1]:.5f}", "travelmode": MAPS_MODE.get(mode, "driving")})


def traffic_level(minutes: int, static: int | None) -> str | None:
    """Traffico dalla differenza tra tempo di adesso e tempo a strada libera (Google): scorrevole, un po' di
    traffico, intenso. None = non si sa (senza Google o non in auto)."""
    if not static:
        return None
    delay = minutes - static
    if delay <= max(3, 0.10 * static):
        return "scorrevole"
    if delay >= max(10, 0.35 * static):
        return "intenso"
    return "un po' di traffico"


def departure(start: datetime, travel_min: int, margin_min: int) -> datetime:
    return start - timedelta(minutes=travel_min + margin_min)


def stage(now: datetime, start: datetime, depart: datetime, sent: set[str]) -> str | None:
    """Quale avviso tocca adesso (al massimo uno per giro): soon → now → late."""
    if now >= start:
        return None
    if now >= depart + timedelta(minutes=LATE_MIN):
        return "late" if "late" not in sent and "now" in sent else (None if "now" in sent else "now")
    if now >= depart:
        return None if "now" in sent else "now"
    if now >= depart - timedelta(minutes=SOON_MIN):
        return None if "soon" in sent else "soon"
    return None


class Travel:
    """Minuti di viaggio tra due punti. Google Routes (traffico) se c'è la chiave, altrimenti OSRM."""

    def __init__(self, key: str | None = None, http: httpx.AsyncClient | None = None):
        self.key = key if key is not None else maps_key()
        self.http = http
        self._cache: dict[tuple, tuple[float, dict]] = {}

    async def _client(self):
        return self.http or httpx.AsyncClient(timeout=12)

    async def minutes(self, origin: tuple[float, float], dest: tuple[float, float], mode: str = "auto",
                      depart_at: datetime | None = None) -> tuple[int, str] | None:
        """(minuti, fonte) oppure None se nessun servizio risponde."""
        r = await self.route(origin, dest, mode, depart_at)
        return (r["minutes"], r["source"]) if r else None

    async def route(self, origin: tuple[float, float], dest: tuple[float, float], mode: str = "auto",
                    depart_at: datetime | None = None) -> dict | None:
        """{minutes, static (minuti a strada libera, solo Google in auto), km, source} oppure None."""
        k = (round(origin[0], 3), round(origin[1], 3), round(dest[0], 3), round(dest[1], 3), mode)
        hit = self._cache.get(k)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        res = None
        if self.key:
            res = await self._google(origin, dest, mode, depart_at)
        if res is None:
            res = await self._fallback(origin, dest, mode)
        if res is not None:
            self._cache[k] = (time.time(), res)
            if len(self._cache) > 500:
                self._cache.pop(next(iter(self._cache)))
        return res

    async def _google(self, origin, dest, mode, depart_at) -> dict | None:
        body: dict[str, Any] = {
            "origin": {"location": {"latLng": {"latitude": origin[0], "longitude": origin[1]}}},
            "destination": {"location": {"latLng": {"latitude": dest[0], "longitude": dest[1]}}},
            "travelMode": MODES.get(mode, "DRIVE"), "languageCode": "it"}
        if mode == "auto":
            body["routingPreference"] = "TRAFFIC_AWARE"
        if depart_at is not None and mode in ("auto", "mezzi"):
            body["departureTime"] = depart_at.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
        http = await self._client()
        try:
            r = await http.post(ROUTES_URL, json=body, headers={
                "X-Goog-Api-Key": self.key,
                "X-Goog-FieldMask": "routes.duration,routes.staticDuration,routes.distanceMeters"})
            r.raise_for_status()
            routes = r.json().get("routes") or []
            if not routes:
                return None
            secs = int(str(routes[0]["duration"]).rstrip("s"))
            static = routes[0].get("staticDuration")
            return {"minutes": max(1, math.ceil(secs / 60)), "source": "google",
                    "static": max(1, math.ceil(int(str(static).rstrip("s")) / 60)) if static and mode == "auto"
                    else None,
                    "km": round(int(routes[0].get("distanceMeters") or 0) / 1000, 1) or None}
        except (httpx.HTTPError, ValueError, KeyError) as e:
            # il motivo senza la chiave (la chiave sta negli header, non nell'URL)
            log.warning("Google Routes non disponibile (%s): uso il calcolo gratuito", type(e).__name__)
            return None
        finally:
            if self.http is None:
                await http.aclose()

    async def _fallback(self, origin, dest, mode) -> dict | None:
        straight = distance_m(origin, dest)
        est = {"static": None, "km": round(straight * 1.3 / 1000, 1), "source": "stima"}
        if mode == "piedi":
            return {**est, "minutes": max(1, math.ceil(straight * 1.3 / (5000 / 60)))}
        if mode == "bici":
            return {**est, "minutes": max(1, math.ceil(straight * 1.3 / (15000 / 60)))}
        http = await self._client()
        try:
            r = await http.get(OSRM_URL.format(a=origin[1], b=origin[0], c=dest[1], d=dest[0]),
                               params={"overview": "false"}, headers={"User-Agent": "Alfred-famiglia/1.0"})
            r.raise_for_status()
            route = r.json()["routes"][0]
            mins = math.ceil(float(route["duration"]) * 1.25 / 60)
            return {"minutes": max(1, math.ceil(mins * 1.5) if mode == "mezzi" else mins), "static": None,
                    "km": round(float(route.get("distance") or 0) / 1000, 1) or None, "source": "osrm"}
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
            log.warning("OSRM non disponibile (%s)", type(e).__name__)
            return None
        finally:
            if self.http is None:
                await http.aclose()


class LeaveBy:
    def __init__(self, svc, travel: Travel | None = None, interval_s: float = 300):
        self.svc = svc
        self.travel = travel or Travel()
        self.interval_s = interval_s
        self._task: asyncio.Task | None = None
        self._events: dict[str, tuple[float, list[dict]]] = {}     # uid → (quando, impegni)
        self._geo: dict[str, tuple[float, float] | None] = {}       # indirizzo → coordinate
        self._st: dict[str, dict] = {}                              # stato per impegno di oggi

    # ---------------------------------------------------------------- pezzi
    async def _tz(self, uid: str) -> ZoneInfo:
        return ZoneInfo(await self.svc.store.timezone(uid, getattr(self.svc.s, "timezone", "Europe/Rome")))

    async def upcoming(self, uid: str, now: datetime, force: bool = False) -> list[dict]:
        google = getattr(self.svc, "google", None)
        if google is None or not getattr(google, "enabled", False):
            return []
        hit = self._events.get(uid)
        if hit and not force and time.time() - hit[0] < CALENDAR_EVERY_S:
            evs = hit[1]
        else:
            try:
                evs = await google.calendar.list_events(uid, now, now + timedelta(hours=LOOKAHEAD_H), str(now.tzinfo),
                                                        max_results=10)
            except Exception:  # noqa: BLE001 — Google non collegato o non raggiungibile
                evs = []
            self._events[uid] = (time.time(), evs)
        out = []
        for e in evs:
            if e.get("all_day") or e.get("free") or not is_physical(e.get("location")) or not e.get("start"):
                continue
            try:
                st = datetime.strptime(e["start"], "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
            except ValueError:
                continue
            if st > now:
                out.append({**e, "start_dt": st})
        return out

    async def place_of(self, uid: str, address: str) -> tuple[float, float] | None:
        key = f"{uid}|{address.strip().lower()}"
        if key in self._geo:
            return self._geo[key]
        places = getattr(self.svc, "places", None)
        hit = None
        if places is not None:
            # prima i luoghi salvati («Ufficio», «Palestra»): niente richieste fuori
            saved = await places.find(uid, address)
            if saved:
                hit = (saved[0]["lat"], saved[0]["lng"])
            else:
                g = await places.geocode(address)
                hit = (g[0], g[1]) if g else None
        self._geo[key] = hit
        if len(self._geo) > 300:
            self._geo.pop(next(iter(self._geo)))
        return hit

    async def origin(self, uid: str, st: dict, mins_to_start: float,
                     asked: bool = False) -> tuple[tuple[float, float], int | None] | None:
        """(coordinate, id del luogo o None)."""
        places = getattr(self.svc, "places", None)
        if places is None:
            return None
        cur = await places.current(uid)
        if cur is not None:
            p = cur["place"]
            return (p["lat"], p["lng"]), p["id"]
        if st.get("phone") and time.time() - st["phone"][1] < PHONE_EVERY_S:
            return st["phone"][0], None
        if not asked and (mins_to_start > PHONE_WINDOW_MIN or st.get("phone_asks", 0) >= PHONE_MAX):
            return (st["phone"][0], None) if st.get("phone") else None
        st["phone_asks"] = st.get("phone_asks", 0) + 1
        pos = await places.phone_position(uid)
        if isinstance(pos, str):
            return (st["phone"][0], None) if st.get("phone") else None
        st["phone"] = ((pos[0], pos[1]), time.time())
        return (pos[0], pos[1]), None

    async def plan(self, uid: str, ev: dict, now: datetime, prefs: dict, asked: bool = False) -> dict | None:
        """Calcola (o aggiorna) partenza e tempo di viaggio di un impegno. None = non serve avvisare."""
        key = f"{ev.get('id')}:{ev['start']}"
        st = self._st.setdefault(f"{uid}:{key}", {"key": key})
        if st.get("dest") is None:
            st["dest"] = await self.place_of(uid, ev["location"])
            if st["dest"] is None:
                st["dest"] = False
        if not st["dest"]:
            return None
        mins_to_start = (ev["start_dt"] - now).total_seconds() / 60
        org = await self.origin(uid, st, mins_to_start, asked)
        if org is None:
            return None
        (o, place_id) = org
        st["place_id"] = place_id
        if distance_m(o, st["dest"]) < NEAR_M:
            st["there"] = True
            return None
        if st.get("travel") is None or time.time() - st.get("travel_ts", 0) > TRAVEL_EVERY_S:
            res = await self.travel.minutes(o, st["dest"], prefs["mode"], now)
            if res is None:
                return st if st.get("travel") else None
            st["travel"], st["source"], st["travel_ts"] = res[0], res[1], time.time()
        st["depart"] = departure(ev["start_dt"], st["travel"], prefs["margin"])
        return st

    @staticmethod
    def prefs(settings: dict) -> dict:
        mode = settings.get("leave_mode") if settings.get("leave_mode") in MODES else "auto"
        try:
            margin = max(0, min(int(settings.get("leave_margin", 10)), 60))
        except (TypeError, ValueError):
            margin = 10
        return {"mode": mode, "margin": margin, "on": settings.get("leave_alerts", True) is not False}

    # ---------------------------------------------------------------- giro
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Esci adesso: giro non riuscito")
            await asyncio.sleep(self.interval_s)

    async def tick(self) -> int:
        n = 0
        for uid, settings in (await self.svc.store.all_settings()).items():
            prefs = self.prefs(settings)
            if not prefs["on"]:
                continue
            z = await self._tz(uid)
            now = datetime.now(z)
            if not (HOURS[0] <= now.hour < HOURS[1]):
                continue
            today = now.date().isoformat()
            sent_all = settings.get("leave_sent") or {}
            if sent_all.get("day") != today:
                sent_all = {"day": today}
            for ev in await self.upcoming(uid, now):
                try:
                    st = await self.plan(uid, ev, now, prefs)
                except Exception:  # noqa: BLE001 — un impegno storto non ferma gli altri
                    log.exception("Esci adesso: impegno non calcolato")
                    continue
                if st is None:
                    continue
                sent = set(sent_all.get(st["key"], []))
                which = stage(now, ev["start_dt"], st["depart"], sent)
                if which == "late":
                    places = getattr(self.svc, "places", None)
                    cur = await places.current(uid) if places else None
                    if st.get("place_id") is None or cur is None or cur["place"]["id"] != st["place_id"]:
                        sent.add("late")       # sei partito (o non lo sappiamo): niente avviso
                        sent_all[st["key"]] = sorted(sent)
                        await self.svc.store.update_settings(uid, {"leave_sent": sent_all})
                        continue
                if which is None:
                    continue
                if which == "now":
                    sent.add("soon")
                sent.add(which)
                sent_all[st["key"]] = sorted(sent)
                await self.svc.store.update_settings(uid, {"leave_sent": sent_all})
                await self.deliver(uid, ev, st, which, prefs, now)
                n += 1
            # stato in memoria: solo gli impegni di oggi
            for k in [k for k in self._st if k.startswith(uid + ":") and k.split(":", 2)[2][:10] != today]:
                self._st.pop(k, None)
        return n

    @staticmethod
    def message(ev: dict, st: dict, which: str, prefs: dict, now: datetime) -> tuple[str, str]:
        how = f"{st['travel']} min {MODE_IT[prefs['mode']]}"
        when = ev["start"][11:16]
        traffic = " con il traffico di adesso" if st.get("source") == "google" and prefs["mode"] == "auto" else ""
        if which == "soon":
            return "Tra poco si parte", (f"Tra {SOON_MIN} minuti esci per «{ev['title']}» alle {when}: "
                                         f"ci vogliono {how}{traffic}.")
        if which == "now":
            return "Esci adesso", (f"Esci adesso per «{ev['title']}» alle {when}: ci vogliono {how}{traffic}, "
                                   f"con {prefs['margin']} minuti di margine.")
        late = max(1, int((now + timedelta(minutes=st["travel"]) - ev["start_dt"]).total_seconds() // 60))
        return "Sei in ritardo", (f"Se parti adesso arrivi a «{ev['title']}» con circa {late} minuti di ritardo. "
                                  "Vuoi che avvisi chi ti aspetta?")

    async def deliver(self, uid: str, ev: dict, st: dict, which: str, prefs: dict, now: datetime) -> None:
        from . import protocol as P
        title, text = self.message(ev, st, which, prefs, now)
        pushed = await self.svc.push(uid, title, text, tag="leave")
        payload: dict[str, Any] = {"text": text, "agent": "Alfred", "pushed": pushed, "notify": True,
                                   "link": {"label": "Naviga", "url": maps_url(st["dest"], prefs["mode"])}}
        if which == "late":
            late = text.split("circa ", 1)[1].split(" minuti", 1)[0]
            payload["suggestion"] = {"id": f"late-{st['key']}", "rule": "leave_late",
                                     "accept": f"Scrivi a chi mi aspetta per «{ev['title']}» che arrivo con circa "
                                               f"{late} minuti di ritardo", "acceptLabel": "Avvisa"}
        await self.svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, payload))
        if which == "now":
            trig = getattr(self.svc, "triggers", None)
            if trig is not None:
                await trig.emit(uid, "leave.time", {"subject": ev["title"], "place": ev.get("location", ""),
                                                    "minutes": st["travel"], "event_id": ev.get("id"),
                                                    "day": now.date().isoformat()})

    async def traffic(self, uid: str, destination: str, mode: str | None = None) -> str:
        """Per il tool `traffico`: quanto ci vuole adesso da dove sei a un luogo salvato o a un indirizzo."""
        prefs = self.prefs(await self.svc.store.settings(uid))
        mode = mode if mode in MODES else prefs["mode"]
        places = getattr(self.svc, "places", None)
        if places is None:
            return "I luoghi non sono attivi su questo server."
        dest_name = destination.strip() or "casa"
        saved = await places.find(uid, dest_name)
        if saved:
            dest, dest_name = (saved[0]["lat"], saved[0]["lng"]), saved[0]["name"]
        else:
            g = await places.geocode(dest_name)
            if g is None:
                hint = " Se è casa tua, segnala prima con «questa è casa mia»." if dest_name.lower() in (
                    "casa", "a casa", "lavoro", "ufficio") else ""
                return f"Non trovo «{dest_name}» tra i tuoi luoghi né come indirizzo.{hint}"
            dest = (g[0], g[1])
        cur = await places.current(uid)
        if cur is not None:
            origin = (cur["place"]["lat"], cur["place"]["lng"])
        else:
            pos = await places.phone_position(uid)
            if isinstance(pos, str):
                return f"Non so dove sei adesso: {pos}."
            origin = (pos[0], pos[1])
        if distance_m(origin, dest) < NEAR_M:
            return f"Sei già a {dest_name}."
        z = await self._tz(uid)
        r = await self.travel.route(origin, dest, mode, datetime.now(z))
        if r is None:
            return "Non riesco a calcolare il percorso adesso: i servizi di navigazione non rispondono."
        link = maps_url(dest, mode)
        km = f", {r['km']} km" if r.get("km") else ""
        level = traffic_level(r["minutes"], r.get("static"))
        if level is not None:
            extra = r["minutes"] - r["static"]
            usual = f" (a strada libera {r['static']} min, +{extra} min)" if extra > 0 else ""
            return (f"Verso {dest_name}: {r['minutes']} min {MODE_IT[mode]} con il traffico di adesso{usual}{km}. "
                    f"Traffico: {level}. Dato di Google Maps. Navigazione: {link}")
        if mode == "auto":
            why = ("la chiave di Google non c'è o non ha la Routes API" if r["source"] != "google"
                   else "Google non ha dato il confronto")
            return (f"Verso {dest_name}: circa {r['minutes']} min in auto{km}, ma senza traffico in tempo reale "
                    f"({why}): è una stima a strada libera con un po' di margine. Navigazione: {link}")
        return f"Verso {dest_name}: circa {r['minutes']} min {MODE_IT[mode]}{km}. Navigazione: {link}"

    async def explain(self, uid: str, title_hint: str | None = None) -> str:
        """Per il tool: quando devo uscire per il prossimo impegno (o per quello indicato)."""
        settings = await self.svc.store.settings(uid)
        prefs = self.prefs(settings)
        z = await self._tz(uid)
        now = datetime.now(z)
        google = getattr(self.svc, "google", None)
        if google is None or not getattr(google, "enabled", False):
            return "Serve Google Calendar collegato per sapere i tuoi impegni."
        try:
            evs = await google.calendar.list_events(uid, now, now + timedelta(hours=14), str(z), max_results=15)
        except Exception:  # noqa: BLE001
            return "Non riesco a leggere l'agenda adesso."
        cands = []
        for e in evs:
            if e.get("all_day") or not is_physical(e.get("location")) or not e.get("start"):
                continue
            try:
                stt = datetime.strptime(e["start"], "%Y-%m-%d %H:%M").replace(tzinfo=z)
            except ValueError:
                continue
            if stt > now:
                cands.append({**e, "start_dt": stt})
        if title_hint:
            h = title_hint.lower()
            cands = [e for e in cands if h in e["title"].lower() or h in e["location"].lower()] or cands
        if not cands:
            return "Oggi non vedo impegni con un luogo da raggiungere."
        ev = cands[0]
        st = self._st.setdefault(f"{uid}:{ev.get('id')}:{ev['start']}", {"key": f"{ev.get('id')}:{ev['start']}"})
        st.pop("travel", None)
        st.pop("phone", None)
        res = await self.plan(uid, ev, now, prefs, asked=True)   # chiesto da te: posizione del telefono adesso
        if st.get("there"):
            return f"Sei già vicino al luogo di «{ev['title']}» ({ev['location']})."
        if res is None:
            return (f"Prossimo impegno: «{ev['title']}» alle {ev['start'][11:16]} in {ev['location']}, ma non riesco "
                    "a calcolare il viaggio (indirizzo non trovato o posizione del telefono non disponibile).")
        dep = res["depart"].strftime("%H:%M")
        src = {"google": "Google Maps, con il traffico", "osrm": "OpenStreetMap, senza traffico",
               "stima": "una stima in linea d'aria"}.get(res.get("source"), "")
        return (f"Per «{ev['title']}» alle {ev['start'][11:16]} ({ev['location']}) ci vogliono {res['travel']} min "
                f"{MODE_IT[prefs['mode']]} (calcolo di {src}). Con {prefs['margin']} minuti di margine esci alle "
                f"{dep}. Navigazione: {maps_url(res['dest'], prefs['mode'])}")


# =========================================================================== tool
_lb: LeaveBy | None = None


def configure(lb: LeaveBy | None) -> None:
    global _lb
    _lb = lb


class WhenInput(BaseModel):
    impegno: str | None = Field(default=None, description="parola del titolo o del luogo dell'impegno; vuoto = il "
                                                          "prossimo impegno con un luogo")


@tool(args_schema=WhenInput)
async def quando_uscire(impegno: str | None = None) -> str:
    """Quando devo uscire per arrivare in tempo al prossimo impegno (o a quello indicato): tempo di viaggio, ora di
    partenza e link per la navigazione. Usala per «quando devo uscire?», «a che ora parto per il dentista?»."""
    from .tools import _turn
    if _lb is None:
        return "Gli avvisi di partenza non sono attivi su questo server."
    return await _lb.explain(_turn().user_id, impegno)


class PrefsInput(BaseModel):
    attivi: bool | None = Field(default=None, description="true/false per accendere/spegnere gli avvisi di partenza")
    mezzo: str | None = Field(default=None, description="auto | piedi | mezzi | bici")
    margine: int | None = Field(default=None, description="minuti di margine prima dell'impegno (0-60)")


@tool(args_schema=PrefsInput)
async def avvisi_partenza(attivi: bool | None = None, mezzo: str | None = None, margine: int | None = None) -> str:
    """Impostazioni degli avvisi «esci adesso»: accesi/spenti, mezzo con cui ti sposti, minuti di margine. Senza
    argomenti dice come sono impostati."""
    from .tools import _turn
    if _lb is None:
        return "Gli avvisi di partenza non sono attivi su questo server."
    uid = _turn().user_id
    patch: dict[str, Any] = {}
    if attivi is not None:
        patch["leave_alerts"] = bool(attivi)
    if mezzo is not None:
        m = mezzo.strip().lower()
        m = {"macchina": "auto", "a piedi": "piedi", "treno": "mezzi", "bus": "mezzi", "metro": "mezzi",
             "bicicletta": "bici"}.get(m, m)
        if m not in MODES:
            return "Mezzo non valido: auto, piedi, mezzi o bici."
        patch["leave_mode"] = m
    if margine is not None:
        patch["leave_margin"] = max(0, min(int(margine), 60))
    st = await _lb.svc.store.update_settings(uid, patch) if patch else await _lb.svc.store.settings(uid)
    p = LeaveBy.prefs(st)
    traffic = "con il traffico (Google Maps)" if _lb.travel.key else "senza traffico (OpenStreetMap)"
    return (f"Avvisi di partenza {'accesi' if p['on'] else 'spenti'}: {MODE_IT[p['mode']]}, {p['margin']} minuti di "
            f"margine, tempi calcolati {traffic}.")


class TrafficInput(BaseModel):
    destinazione: str = Field(default="casa", description="luogo salvato (casa, lavoro, palestra…) oppure un "
                                                          "indirizzo; vuoto = casa")
    mezzo: str | None = Field(default=None, description="auto | piedi | mezzi | bici; vuoto = quello delle "
                                                        "impostazioni")


@tool(args_schema=TrafficInput)
async def traffico(destinazione: str = "casa", mezzo: str | None = None) -> str:
    """Traffico e tempo di viaggio ADESSO da dove sei a un luogo (casa, lavoro, un indirizzo): minuti con il
    traffico, quanto in più rispetto a strada libera, livello del traffico e link per navigare. Usala per «c'è
    traffico?», «sto tornando a casa, come sono le strade?», «quanto ci metto ad arrivare in ufficio?». Riporta
    i numeri così come sono, senza stimarli."""
    from .tools import _turn
    if _lb is None:
        return "Il calcolo dei percorsi non è attivo su questo server."
    m = (mezzo or "").strip().lower()
    m = {"macchina": "auto", "a piedi": "piedi", "treno": "mezzi", "bus": "mezzi", "metro": "mezzi",
         "bicicletta": "bici"}.get(m, m) or None
    return await _lb.traffic(_turn().user_id, destinazione, m)


LEAVE_TOOLS = [quando_uscire, avvisi_partenza, traffico]
