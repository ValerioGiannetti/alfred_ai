"""Configurazione da variabili d'ambiente."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from model_profiles import profile_for, resolve


@dataclass(frozen=True)
class FoodConfig:
    # --- modello vision ---
    provider: str = field(default_factory=lambda: os.getenv("VISION_PROVIDER", "groq").lower())
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-6-astra"))
    # Groq: modello multimodale (qwen/qwen3.8-27b accetta immagini). Ragionamento dal profilo del modello
    # (per Qwen "none": JSON pulito e risposta rapida). Override: GROQ_VISION_REASONING_EFFORT.
    groq_model: str = field(default_factory=lambda: os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b"))
    groq_reasoning_effort: str | None = field(default_factory=lambda: resolve(
        "GROQ_VISION_REASONING_EFFORT", profile_for(os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b")).fast_reasoning_effort))
    # Gemini (endpoint compatibile OpenAI di Google AI Studio). 3.1 Flash-Lite: stabile ed economico.
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_VISION_MODEL", "gemini-3.1-flash-lite"))
    gemini_reasoning_effort: str | None = field(default_factory=lambda: os.getenv("GEMINI_REASONING_EFFORT", "low") or None)
    # Ripiego: secondo provider usato se il primo fallisce o è poco sicuro. Vuoto = nessun ripiego.
    fallback: str = field(default_factory=lambda: os.getenv("VISION_FALLBACK", "").strip().lower())
    # Sotto questa confidenza media degli alimenti si chiede un secondo parere al ripiego (0 = mai).
    fallback_min_confidence: float = field(default_factory=lambda: float(os.getenv("VISION_FALLBACK_MIN_CONFIDENCE", "0.35")))
    vision_timeout_s: float = field(default_factory=lambda: float(os.getenv("VISION_TIMEOUT_S", "45")))

    # --- database nutrizionali ---
    usda_api_key: str | None = field(default_factory=lambda: os.getenv("USDA_API_KEY"))
    usda_timeout_s: float = field(default_factory=lambda: float(os.getenv("USDA_TIMEOUT_S", "8")))
    cache_db: str = field(default_factory=lambda: os.getenv("FOOD_CACHE_DB", "food_cache.sqlite3"))
    cache_ttl_days: int = field(default_factory=lambda: int(os.getenv("FOOD_CACHE_TTL_DAYS", "90")))
    # CSV locale (es. tabelle CREA) con kcal e macro per 100 g; opzionale
    local_table_csv: str | None = field(default_factory=lambda: os.getenv("LOCAL_FOOD_CSV"))

    # --- limiti ---
    max_image_bytes: int = 1_500_000  # dopo il decode base64
    max_items: int = 12
    # se kcal del database e stima del modello differiscono oltre questi rapporti,
    # il match del database è probabilmente sbagliato (es. riso crudo vs cotto)
    mismatch_low: float = 0.4
    mismatch_high: float = 2.5
