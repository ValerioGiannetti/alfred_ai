"""Ticketmaster Discovery API v2: eventi con biglietto → card."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .config import ConciergeConfig
from .geo import geohash

log = logging.getLogger(__name__)

EVENTS_URL = "https://app.ticketmaster.com/discovery/v2/events.json"


class TicketmasterClient:
    def __init__(self, cfg: ConciergeConfig, http: httpx.AsyncClient):
        self.cfg = cfg
        self.http = http

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.ticketmaster_key)

    async def search(self, center: tuple[float, float], query: str | None, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        params = {
            "apikey": self.cfg.ticketmaster_key,
            "geoPoint": geohash(center[0], center[1], 7),
            "radius": self.cfg.events_radius_km, "unit": "km",
            "startDateTime": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": (now + timedelta(days=self.cfg.events_days_ahead)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sort": "date,asc", "size": 20, "locale": "*",
        }
        if query:
            params["keyword"] = query
        r = await self.http.get(EVENTS_URL, params=params)
        r.raise_for_status()
        events = (r.json().get("_embedded") or {}).get("events", [])
        return [c for c in (to_card(e) for e in events) if c]


def _best_image(images: list[dict]) -> str | None:
    wide = [i for i in images if i.get("ratio") == "16_9"] or images
    return max(wide, key=lambda i: i.get("width", 0)).get("url") if wide else None


def _parse_start(dates: dict) -> int | None:
    start = dates.get("start") or {}
    if start.get("dateTime"):
        return int(datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00")).timestamp() * 1000)
    return None


def to_card(e: dict[str, Any]) -> dict[str, Any] | None:
    starts = _parse_start(e.get("dates") or {})
    if not e.get("name") or not starts:
        return None
    venue = ((e.get("_embedded") or {}).get("venues") or [{}])[0]
    loc = venue.get("location") or {}
    addr = ", ".join(x for x in [(venue.get("address") or {}).get("line1"), (venue.get("city") or {}).get("name")] if x)
    pr = (e.get("priceRanges") or [{}])[0]
    cls = (e.get("classifications") or [{}])[0]
    genre = (cls.get("genre") or {}).get("name") or (cls.get("segment") or {}).get("name")
    return {
        "id": f"tm:{e.get('id')}",
        "type": "event",
        "title": e["name"],
        "category": genre if genre and genre != "Undefined" else None,
        "imageUrl": _best_image(e.get("images") or []),
        "startsAt": starts,
        "venue": venue.get("name"),
        "address": addr or None,
        "lat": float(loc["latitude"]) if loc.get("latitude") else None,
        "lng": float(loc["longitude"]) if loc.get("longitude") else None,
        "price": f"da {pr['min']:.0f} {pr.get('currency', 'EUR').replace('EUR', '€')}" if pr.get("min") else None,
        "actionLabel": "Biglietti",
        "actionUrl": e.get("url"),
        "attribution": "Fonte: Ticketmaster",
    }
