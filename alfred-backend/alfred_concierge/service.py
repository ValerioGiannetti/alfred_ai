"""Ricerca del concierge: combina Places, Ticketmaster ed eventi dal web in card pronte per l'app."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Awaitable, Callable

import httpx

from .config import ConciergeConfig
from .places import PlacesClient
from .ticketmaster import TicketmasterClient
from .web_events import Extractor, TavilyClient, web_events

log = logging.getLogger(__name__)

CARD_TYPES = ("hotel", "restaurant", "event", "experience")
# (card, contesto della richiesta) -> card riordinate/filtrate dal tuo agent (preferenze, dieta, orari…)
CurateFn = Callable[[list[dict], dict[str, Any]], Awaitable[list[dict]]]


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def dedupe(cards: list[dict]) -> list[dict]:
    """Stesso titolo e stessa data/indirizzo → una sola card (vince la prima: fonti strutturate prima del web)."""
    seen, out = set(), []
    for c in cards:
        key = (_norm(c.get("title")), c.get("startsAt") // 3_600_000 if c.get("startsAt") else _norm(c.get("address"))[:20])
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


class ConciergeService:
    def __init__(self, cfg: ConciergeConfig | None = None, http: httpx.AsyncClient | None = None,
                 extractor: Extractor | None = None, curate_fn: CurateFn | None = None):
        self.cfg = cfg or ConciergeConfig()
        self.http = http or httpx.AsyncClient(timeout=self.cfg.http_timeout_s)
        self.places = PlacesClient(self.cfg, self.http)
        self.tm = TicketmasterClient(self.cfg, self.http)
        self.tavily = TavilyClient(self.cfg, self.http)
        self.extractor = extractor
        self.curate_fn = curate_fn
        self._search_cache: dict[tuple, tuple[float, list[dict]]] = {}
        self._city_cache: dict[str, tuple[float, float, str]] = {}
        self._cards: dict[str, tuple[float, dict]] = {}

    def card(self, card_id: str) -> dict | None:
        """Card mostrata di recente (per le prenotazioni: il server non si fida della card mandata dall'app)."""
        hit = self._cards.get(card_id)
        return hit[1] if hit and time.time() - hit[0] < self.cfg.card_memory_ttl_s else None

    async def search(self, card_type: str | None = None, city: str | None = None, query: str | None = None,
                     center: tuple[float, float] | None = None) -> dict:
        """`center`: coordinate precise (posizione del telefono); senza, il centro della città."""
        city = (city or self.cfg.default_city).strip()
        types = [card_type] if card_type in CARD_TYPES else list(CARD_TYPES)
        rounded = (round(center[0], 2), round(center[1], 2)) if center else None  # ~1 km: cache riusabile
        key = (tuple(types), city.lower(), (query or "").lower(), rounded)
        cached = self._search_cache.get(key)
        if cached and time.time() - cached[0] < self.cfg.search_cache_ttl_s:
            return {"cards": cached[1], "city": city}

        center = center or await self._center(city)
        tasks = []
        for t in types:
            if t == "event":
                tasks.append(self._events(city, query, center))
            elif self.places.enabled:
                tasks.append(self.places.search(t, city, query, center))
        results = await asyncio.gather(*tasks, return_exceptions=True)
        cards: list[dict] = []
        for r in results:
            if isinstance(r, BaseException):
                log.warning("Fonte concierge fallita: %s", r)
            else:
                cards.extend(r)
        cards = dedupe(cards)
        await self._attach_photos(cards)
        if self.curate_fn:
            try:
                cards = await self.curate_fn(cards, {"city": city, "type": card_type, "query": query})
            except Exception:
                log.exception("curate_fn fallita: uso l'ordine predefinito")

        now = time.time()
        for c in cards:
            self._cards[c["id"]] = (now, c)
        public = [public_card(c) for c in cards]
        self._search_cache[key] = (now, public)
        return {"cards": public, "city": city}

    async def _center(self, city: str) -> tuple[float, float] | None:
        if city.lower() in self._city_cache:
            lat, lng, _ = self._city_cache[city.lower()]
            return lat, lng
        if not self.places.enabled:
            return None
        try:
            hit = await self.places.locate_city(city)
        except httpx.HTTPError as e:
            log.warning("Città non localizzata %s: %s", city, e)
            return None
        if hit and hit[0] is not None:
            self._city_cache[city.lower()] = hit
            return hit[0], hit[1]
        return None

    async def _events(self, city: str, query: str | None, center) -> list[dict]:
        out: list[dict] = []
        if self.tm.enabled and center:
            try:
                out += await self.tm.search(center, query)
            except httpx.HTTPError as e:
                log.warning("Ticketmaster: %s", e)
        if self.tavily.enabled and self.extractor:
            try:
                out += await web_events(self.tavily, self.extractor, self.cfg, city, query)
            except Exception as e:
                log.warning("Eventi dal web: %s", e)
        out.sort(key=lambda c: c.get("startsAt") or 0)
        return out

    async def _attach_photos(self, cards: list[dict]) -> None:
        todo = [c for c in cards if c.get("_photo") and not c.get("imageUrl")][: self.cfg.photos_per_search]
        uris = await asyncio.gather(*(self.places.photo_uri(c["_photo"]) for c in todo))
        for c, u in zip(todo, uris):
            c["imageUrl"] = u

    async def aclose(self) -> None:
        await self.http.aclose()


def public_card(c: dict) -> dict:
    """Formato dell'app (ConciergeCard): via i campi interni (_*) e i null."""
    out = {k: v for k, v in c.items() if not k.startswith("_") and v not in (None, [], "")}
    out["bookable"] = bool(c.get("actionUrl") or c.get("_mapsUrl") or c.get("phone"))
    return out
