"""Trasporti per l'agent Viaggi.

- Voli: Google Flights tramite SerpApi (SERPAPI_API_KEY; piano gratuito 250 ricerche/mese). Sola ricerca:
  la prenotazione la fa l'utente sul sito della compagnia o da Google Flights. I risultati restano in cache 6 ore
  per non consumare ricerche.
- Treni: nessuna API ufficiale per orari e prezzi di Trenitalia/Italo. Alfred prepara i link per cercare e, per lo
  stato in tempo reale (ritardo, ultima stazione, binario), usa ViaggiaTreno di RFI: endpoint pubblico ma NON
  ufficiale, senza garanzie (se cambia, la funzione risponde "non disponibile" e basta).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from datetime import date, datetime
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

SERPAPI_URL = "https://serpapi.com/search.json"
VT_BASE = "http://www.viaggiatreno.it/infomobilita/resteasy/viaggiatreno"
IATA = re.compile(r"^[A-Z]{3}(,[A-Z]{3})*$")
CLASS = {"economy": 1, "premium": 2, "business": 3, "first": 4}


class TransportError(Exception):
    pass


def _hm(t: str | None) -> str:
    """'2026-12-05 08:30' → '08:30'."""
    return (t or "")[-5:]


def _dur(minutes: int | None) -> str:
    if not minutes:
        return ""
    h, m = divmod(int(minutes), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


# ============================================================================ voli
class Flights:
    def __init__(self, api_key: str | None = None, store=None, http: httpx.AsyncClient | None = None,
                 cache_ttl_s: int = 6 * 3600):
        self.api_key = api_key if api_key is not None else os.getenv("SERPAPI_API_KEY", "")
        self.store = store
        self.http = http or httpx.AsyncClient(timeout=40)
        self.ttl_ms = cache_ttl_s * 1000
        self.calls = 0                       # ricerche fatte davvero (non dalla cache) da questo processo

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def _get(self, params: dict) -> dict:
        if not self.enabled:
            raise TransportError("ricerca voli non configurata (SERPAPI_API_KEY)")
        params = {k: v for k, v in params.items() if v not in (None, "")}
        key = "flights:" + hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:32]
        if self.store is not None:
            hit = await self.store.cache_get(key, self.ttl_ms)
            if hit:
                return hit
        try:
            r = await self.http.get(SERPAPI_URL, params={**params, "engine": "google_flights", "api_key": self.api_key})
        except httpx.HTTPError as e:
            raise TransportError(f"servizio voli non raggiungibile ({type(e).__name__})") from e
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code == 401:
            raise TransportError("chiave SerpApi non valida")
        if r.status_code == 429:
            raise TransportError("ricerche voli del mese esaurite (piano SerpApi)")
        if r.status_code >= 400 or data.get("error"):
            msg = data.get("error") or f"errore {r.status_code}"
            if "hasn't returned any results" in msg:
                return {"best_flights": [], "other_flights": []}
            raise TransportError(msg)
        self.calls += 1
        if self.store is not None:
            await self.store.cache_set(key, data)
        return data

    async def search(self, origin: str, destination: str, outbound_date: str, return_date: str | None = None, *,
                     adults: int = 1, children: int = 0, travel_class: str = "economy", nonstop: bool = False,
                     max_results: int = 5, departure_token: str | None = None) -> dict:
        origin, destination = origin.upper().replace(" ", ""), destination.upper().replace(" ", "")
        if not (IATA.match(origin) and IATA.match(destination)):
            raise TransportError("servono i codici IATA degli aeroporti (es. FCO, CIA, MXP,LIN)")
        date.fromisoformat(outbound_date)
        if return_date:
            date.fromisoformat(return_date)
        data = await self._get({
            "departure_id": origin, "arrival_id": destination, "outbound_date": outbound_date,
            "return_date": return_date, "type": 1 if return_date else 2, "adults": adults, "children": children or None,
            "travel_class": CLASS.get(travel_class, 1), "stops": 1 if nonstop else None,
            "currency": "EUR", "hl": "it", "gl": "it", "departure_token": departure_token})
        options = [self._option(o, best=True) for o in data.get("best_flights") or []]
        options += [self._option(o) for o in data.get("other_flights") or []]
        options.sort(key=lambda o: (not o["best"], o["price"] if o["price"] is not None else 10 ** 9))
        return {"options": options[:max_results], "round_trip": bool(return_date),
                "url": (data.get("search_metadata") or {}).get("google_flights_url")}

    @staticmethod
    def _option(o: dict, best: bool = False) -> dict:
        legs = []
        for f in o.get("flights") or []:
            dep, arr = f.get("departure_airport") or {}, f.get("arrival_airport") or {}
            legs.append({"from": dep.get("id"), "from_name": dep.get("name"), "dep": dep.get("time"),
                         "to": arr.get("id"), "to_name": arr.get("name"), "arr": arr.get("time"),
                         "airline": f.get("airline"), "flight": f.get("flight_number"),
                         "duration": f.get("duration"), "late": bool(f.get("often_delayed_by_over_30_min"))})
        return {"price": o.get("price"), "best": best, "duration": o.get("total_duration"), "legs": legs,
                "stops": max(0, len(legs) - 1), "layovers": [l.get("id") for l in o.get("layovers") or []],
                "departure_token": o.get("departure_token")}

    async def aclose(self) -> None:
        await self.http.aclose()


def describe_option(i: int, o: dict) -> str:
    first, last = o["legs"][0], o["legs"][-1]
    stops = "diretto" if o["stops"] == 0 else f"{o['stops']} scalo ({', '.join(o['layovers'])})" if o["stops"] == 1 \
        else f"{o['stops']} scali ({', '.join(o['layovers'])})"
    airlines = ", ".join(dict.fromkeys(l["airline"] for l in o["legs"] if l["airline"]))
    nums = " + ".join(l["flight"] for l in o["legs"] if l["flight"])
    price = f"{o['price']} €" if o["price"] is not None else "prezzo n.d."
    warn = " · spesso in ritardo" if any(l["late"] for l in o["legs"]) else ""
    day = (first["dep"] or "")[:10]
    return (f"[{i}] {day} {_hm(first['dep'])} {first['from']} → {_hm(last['arr'])} {last['to']} · {_dur(o['duration'])} · "
            f"{stops} · {airlines} {nums} · {price}{' ★' if o['best'] else ''}{warn}")


# ============================================================================ treni
def train_links(origin: str, destination: str, day: str, time_hm: str | None = None) -> dict[str, str]:
    """Link sicuri (nessun parametro non documentato): percorso coi mezzi su Google Maps (orari dei treni) e i siti
    ufficiali per acquistare."""
    maps = "https://www.google.com/maps/dir/?" + urlencode(
        {"api": 1, "origin": f"Stazione {origin}", "destination": f"Stazione {destination}", "travelmode": "transit"})
    return {
        "Orari (Google Maps, mezzi pubblici)": maps,
        "Trenitalia": "https://www.trenitalia.com/",
        "Italo": "https://www.italotreno.com/",
        "Confronto prezzi (Google)": "https://www.google.com/search?q=" + quote(f"treno {origin} {destination} {day}"
                                                                             + (f" {time_hm}" if time_hm else "")),
    }


TRAIN_NO = re.compile(r"\b(?:FR|FA|FB|IC|ICN|EC|EN|RV|REG|R|Frecciarossa|Frecciargento|Frecciabianca|Intercity|"
                      r"Regionale(?: Veloce)?|Italo|ITA)\s*(\d{3,5})\b", re.I)


def train_number_in(text: str | None) -> str | None:
    m = TRAIN_NO.search(text or "")
    return m.group(1) if m else None


class TrainStatus:
    """Stato in tempo reale da ViaggiaTreno (RFI). Endpoint non ufficiale: tutto può fallire, mai bloccante."""

    def __init__(self, http: httpx.AsyncClient | None = None, enabled: bool | None = None):
        self.http = http or httpx.AsyncClient(timeout=10, headers={"User-Agent": "Alfred/1.0"})
        self.enabled = enabled if enabled is not None else os.getenv("VIAGGIATRENO_ENABLED", "true").lower() != "false"
        self._cache: dict[str, tuple[float, dict | None]] = {}

    async def status(self, number: str, tz: str = "Europe/Rome") -> dict | None:
        """{number, category, origin, destination, delay, last_station, last_time, cancelled, stops[]} oppure None."""
        if not self.enabled or not str(number).isdigit():
            return None
        hit = self._cache.get(number)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        out = None
        try:
            r = await self.http.get(f"{VT_BASE}/cercaNumeroTrenoTrenoAutocomplete/{number}")
            r.raise_for_status()
            lines = [l for l in r.text.strip().splitlines() if "|" in l]
            if lines:
                # "9541 - MILANO CENTRALE - 30/11/26|9541-S01700-1764457200000": se più treni, quello di oggi
                today = datetime.now(ZoneInfo(tz)).strftime("%d/%m/%y")
                line = next((l for l in lines if today in l), lines[0])
                _, ref = line.split("|", 1)
                num, station, ms = ref.split("-")[:3]
                r = await self.http.get(f"{VT_BASE}/andamentoTreno/{station}/{num}/{ms}")
                r.raise_for_status()
                out = self._parse(r.json(), num, tz)
        except Exception as e:  # noqa: BLE001 - servizio non ufficiale: qualsiasi errore = non disponibile
            log.info("ViaggiaTreno non disponibile per %s: %s", number, e)
        self._cache[number] = (time.time(), out)
        return out

    @staticmethod
    def _parse(d: dict, num: str, tz: str) -> dict:
        def hm(ms):
            return datetime.fromtimestamp(ms / 1000, ZoneInfo(tz)).strftime("%H:%M") if ms else None
        stops = []
        for f in d.get("fermate") or []:
            stops.append({"station": f.get("stazione"), "planned": hm(f.get("programmata")),
                          "actual": hm(f.get("effettiva")), "delay": f.get("ritardo"),
                          "platform": f.get("binarioEffettivoPartenzaDescrizione") or f.get("binarioProgrammatoPartenzaDescrizione")
                          or f.get("binarioEffettivoArrivoDescrizione") or f.get("binarioProgrammatoArrivoDescrizione")})
        cancelled = bool(d.get("provvedimento") == 1 or d.get("trenoSoppresso"))
        return {"number": num, "category": (d.get("categoria") or d.get("compNumeroTreno") or "").strip(),
                "origin": d.get("origine"), "destination": d.get("destinazione"), "delay": d.get("ritardo"),
                "last_station": d.get("stazioneUltimoRilevamento") if d.get("stazioneUltimoRilevamento") != "--" else None,
                "last_time": hm(d.get("oraUltimoRilevamento")), "cancelled": cancelled,
                "departed": d.get("oraUltimoRilevamento") is not None, "stops": stops}

    async def aclose(self) -> None:
        await self.http.aclose()


def describe_status(s: dict) -> str:
    if s["cancelled"]:
        return f"Treno {s['number']} {s['origin']}→{s['destination']}: SOPPRESSO (cancellato o con variazioni)."
    delay = s["delay"]
    state = "in orario" if not delay else f"ritardo {delay} min" if delay > 0 else f"anticipo {-delay} min"
    where = (f", ultimo rilevamento {s['last_station']} alle {s['last_time']}" if s["last_station"] and s["departed"]
             else ", non ancora partito")
    first = s["stops"][0] if s["stops"] else {}
    plat = f", binario {first['platform']} a {first['station']}" if first.get("platform") else ""
    return f"{s['category']} {s['number']} {s['origin']}→{s['destination']}: {state}{where}{plat}."
