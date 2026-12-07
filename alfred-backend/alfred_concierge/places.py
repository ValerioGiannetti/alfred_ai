"""Google Places API (New): hotel, ristoranti, esperienze → card."""
from __future__ import annotations

import logging
import math
from typing import Any

import httpx

from .config import ConciergeConfig

log = logging.getLogger(__name__)

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
PHOTO_URL = "https://places.googleapis.com/v1/{name}/media"

_BASE_FIELDS = [
    "places.id", "places.displayName", "places.formattedAddress", "places.location",
    "places.rating", "places.userRatingCount", "places.primaryTypeDisplayName",
    "places.photos", "places.googleMapsUri", "places.websiteUri", "places.businessStatus",
]
_ENTERPRISE_FIELDS = ["places.priceLevel", "places.nationalPhoneNumber", "places.editorialSummary"]

PRICE = {
    "PRICE_LEVEL_FREE": "Gratis", "PRICE_LEVEL_INEXPENSIVE": "€", "PRICE_LEVEL_MODERATE": "€€",
    "PRICE_LEVEL_EXPENSIVE": "€€€", "PRICE_LEVEL_VERY_EXPENSIVE": "€€€€",
}

# tipo card → (parole per la query, includedType di Google)
QUERY_BY_TYPE = {
    "hotel": ("hotel", "lodging"),
    "restaurant": ("ristoranti", "restaurant"),
    "experience": ("cose da fare e attrazioni", "tourist_attraction"),
}


class PlacesClient:
    def __init__(self, cfg: ConciergeConfig, http: httpx.AsyncClient):
        self.cfg = cfg
        self.http = http

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.google_places_key)

    def _mask(self) -> str:
        fields = list(_BASE_FIELDS)
        if self.cfg.places_detail_level == "enterprise":
            fields += _ENTERPRISE_FIELDS
        return ",".join(fields)

    async def _search(self, body: dict[str, Any], mask: str) -> list[dict]:
        r = await self.http.post(
            SEARCH_URL, json=body,
            headers={"X-Goog-Api-Key": self.cfg.google_places_key or "", "X-Goog-FieldMask": mask},
        )
        r.raise_for_status()
        return r.json().get("places", [])

    async def locate_city(self, city: str) -> tuple[float, float, str] | None:
        """Coordinate e nome normalizzato di una città (per centrare ricerche ed eventi)."""
        places = await self._search(
            {"textQuery": city, "languageCode": self.cfg.language, "maxResultCount": 1},
            "places.location,places.formattedAddress,places.displayName",
        )
        if not places:
            return None
        p = places[0]
        loc = p.get("location") or {}
        return loc.get("latitude"), loc.get("longitude"), p.get("formattedAddress") or city

    async def search(self, card_type: str, city: str, query: str | None, center: tuple[float, float] | None) -> list[dict]:
        words, included = QUERY_BY_TYPE[card_type]
        body: dict[str, Any] = {
            "textQuery": f"{query or words} a {city}",
            "languageCode": self.cfg.language,
            "maxResultCount": self.cfg.places_per_type,
            "includedType": included,
        }
        if card_type == "experience" and query:
            # "tour in e-bike", "degustazione": tour operator e cantine non sono "tourist_attraction"
            body.pop("includedType")
        if center:
            body["locationBias"] = {"circle": {"center": {"latitude": center[0], "longitude": center[1]}, "radius": 20000.0}}
        places = await self._search(body, self._mask())
        cards = [to_card(p, card_type) for p in places if p.get("businessStatus", "OPERATIONAL") == "OPERATIONAL"]
        cards = [c for c in cards if c]
        cards.sort(key=lambda c: -c.pop("_score", 0))
        return cards

    async def photo_uri(self, photo_name: str, max_width: int = 800) -> str | None:
        """URL breve e senza chiave API (skipHttpRedirect): sicuro da mandare all'app."""
        try:
            r = await self.http.get(
                PHOTO_URL.format(name=photo_name),
                params={"maxWidthPx": max_width, "skipHttpRedirect": "true", "key": self.cfg.google_places_key},
            )
            r.raise_for_status()
            return r.json().get("photoUri")
        except (httpx.HTTPError, ValueError) as e:
            log.info("Foto non disponibile: %s", e)
            return None


def to_card(p: dict[str, Any], card_type: str) -> dict[str, Any] | None:
    name = (p.get("displayName") or {}).get("text")
    if not name:
        return None
    loc = p.get("location") or {}
    rating, count = p.get("rating"), p.get("userRatingCount") or 0
    photo = (p.get("photos") or [{}])[0]
    author = ((photo.get("authorAttributions") or [{}])[0]).get("displayName")
    subtitle = (p.get("primaryTypeDisplayName") or {}).get("text")
    card = {
        "id": f"gp:{p['id']}",
        "type": card_type,
        "title": name,
        "subtitle": subtitle,
        "description": (p.get("editorialSummary") or {}).get("text"),
        "category": subtitle,
        "rating": rating,
        "price": PRICE.get(p.get("priceLevel", "")),
        "cuisine": subtitle if card_type == "restaurant" else None,
        "address": p.get("formattedAddress"),
        "lat": loc.get("latitude"),
        "lng": loc.get("longitude"),
        "phone": p.get("nationalPhoneNumber"),
        "actionLabel": "Sito" if p.get("websiteUri") else "Apri in Maps",
        "actionUrl": p.get("websiteUri") or p.get("googleMapsUri"),
        "tags": [f"{count} recensioni"] if count else [],
        "attribution": "Dati: Google" + (f" · Foto: {author}" if author else ""),
        "_photo": photo.get("name"),
        "_mapsUrl": p.get("googleMapsUri"),
        # punteggio: voto pesato per numero di recensioni (un 5,0 con 3 recensioni conta poco)
        "_score": (rating or 0) * min(1.0, math.log10(count + 1) / 3),
    }
    return card
