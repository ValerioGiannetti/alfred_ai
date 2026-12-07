"""Configurazione del concierge da variabili d'ambiente."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ConciergeConfig:
    google_places_key: str | None = field(default_factory=lambda: os.getenv("GOOGLE_PLACES_API_KEY"))
    ticketmaster_key: str | None = field(default_factory=lambda: os.getenv("TICKETMASTER_API_KEY"))
    tavily_key: str | None = field(default_factory=lambda: os.getenv("TAVILY_API_KEY"))

    default_city: str = field(default_factory=lambda: os.getenv("CONCIERGE_DEFAULT_CITY", "Roma"))
    language: str = field(default_factory=lambda: os.getenv("CONCIERGE_LANGUAGE", "it"))
    # fuso usato se un evento trovato sul web non indica l'offset
    default_tz: str = field(default_factory=lambda: os.getenv("CONCIERGE_DEFAULT_TZ", "Europe/Rome"))

    # "enterprise" include fascia di prezzo, telefono e descrizione (SKU più costoso); "pro" li esclude
    places_detail_level: str = field(default_factory=lambda: os.getenv("PLACES_DETAIL_LEVEL", "enterprise"))
    places_per_type: int = 8
    photos_per_search: int = field(default_factory=lambda: int(os.getenv("PLACES_PHOTOS_PER_SEARCH", "8")))
    events_radius_km: int = 30
    events_days_ahead: int = 45
    http_timeout_s: float = 10.0

    # cache delle ricerche (breve: i termini di Google limitano la conservazione dei dati Places)
    search_cache_ttl_s: int = 600
    card_memory_ttl_s: int = 3600

    # prenotazioni
    proposal_ttl_s: int = 600
