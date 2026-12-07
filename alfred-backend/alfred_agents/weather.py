"""Meteo per il briefing con Open-Meteo: gratuito, senza chiave, nessun dato personale inviato (solo la città)."""
from __future__ import annotations

import logging
import time

import httpx

log = logging.getLogger(__name__)

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Codici meteo WMO → italiano
WMO_IT = {
    0: "sereno", 1: "prevalentemente sereno", 2: "parzialmente nuvoloso", 3: "coperto",
    45: "nebbia", 48: "nebbia con brina", 51: "pioviggine leggera", 53: "pioviggine", 55: "pioviggine intensa",
    56: "pioviggine gelata", 57: "pioviggine gelata intensa", 61: "pioggia debole", 63: "pioggia",
    65: "pioggia forte", 66: "pioggia gelata", 67: "pioggia gelata forte", 71: "neve debole", 73: "neve",
    75: "neve forte", 77: "granelli di neve", 80: "rovesci deboli", 81: "rovesci", 82: "rovesci violenti",
    85: "rovesci di neve", 86: "forti rovesci di neve", 95: "temporale", 96: "temporale con grandine",
    99: "temporale con grandine forte",
}


class Weather:
    def __init__(self, http: httpx.AsyncClient | None = None):
        self.http = http or httpx.AsyncClient(timeout=8)
        self._geo: dict[str, tuple[float, float, str]] = {}
        self._cache: dict[tuple, tuple[float, list[dict]]] = {}

    async def _locate(self, city: str) -> tuple[float, float, str] | None:
        key = city.strip().lower()
        if key not in self._geo:
            r = await self.http.get(GEO_URL, params={"name": city, "count": 1, "language": "it", "format": "json"})
            r.raise_for_status()
            res = (r.json().get("results") or [None])[0]
            if not res:
                return None
            self._geo[key] = (res["latitude"], res["longitude"], res.get("name", city))
        return self._geo[key]

    async def daily(self, city: str, tz: str, days: int = 2,
                    coords: tuple[float, float] | None = None) -> list[dict]:
        """[{date, desc, tmin, tmax, rain_prob}] per oggi e domani; lista vuota se non disponibile.
        Con `coords` (posizione del telefono) usa quelle e `city` è solo il nome da mostrare."""
        try:
            loc = (coords[0], coords[1], city) if coords else await self._locate(city)
            if loc is None:
                return []
            key = (loc[0], loc[1], tz, days)
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < 1800:
                return hit[1]
            r = await self.http.get(FORECAST_URL, params={
                "latitude": loc[0], "longitude": loc[1], "timezone": tz, "forecast_days": days,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
            r.raise_for_status()
            d = r.json().get("daily") or {}
            out = []
            for i, day in enumerate(d.get("time") or []):
                out.append({"date": day, "city": loc[2],
                            "desc": WMO_IT.get(int(d["weather_code"][i] or 0), "variabile"),
                            "tmin": round(d["temperature_2m_min"][i]), "tmax": round(d["temperature_2m_max"][i]),
                            "rain_prob": d.get("precipitation_probability_max", [None] * (i + 1))[i]})
            self._cache[key] = (time.time(), out)
            return out
        except Exception as e:
            log.warning("Meteo non disponibile: %s", e)
            return []

    async def between(self, place: str, tz: str, start: str, end: str) -> tuple[str | None, list[dict]]:
        """Previsioni giorno per giorno tra due date (yyyy-MM-dd). Open-Meteo prevede fino a 16 giorni:
        oltre restituisce lista vuota. Ritorna (nome del luogo trovato, giorni)."""
        try:
            loc = await self._locate(place)
            if loc is None:
                return None, []
            from datetime import date, timedelta
            last = date.today() + timedelta(days=15)
            s, e = date.fromisoformat(start), min(date.fromisoformat(end), last)
            if s > last or e < s:
                return loc[2], []
            r = await self.http.get(FORECAST_URL, params={
                "latitude": loc[0], "longitude": loc[1], "timezone": tz, "start_date": s.isoformat(),
                "end_date": e.isoformat(),
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
            r.raise_for_status()
            d = r.json().get("daily") or {}
            return loc[2], [{"date": day, "desc": WMO_IT.get(int(d["weather_code"][i] or 0), "variabile"),
                             "tmin": round(d["temperature_2m_min"][i]), "tmax": round(d["temperature_2m_max"][i]),
                             "rain_prob": (d.get("precipitation_probability_max") or [None] * (i + 1))[i]}
                            for i, day in enumerate(d.get("time") or [])]
        except Exception as e:
            log.warning("Meteo del viaggio non disponibile: %s", e)
            return None, []

    async def aclose(self) -> None:
        await self.http.aclose()
