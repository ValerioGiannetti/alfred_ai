"""Eventi locali dal web (sagre, mostre, eventi gratuiti…): Tavily + estrazione strutturata con un LLM.

Ogni evento estratto viene VALIDATO prima di diventare una card:
  - il link deve essere uno degli URL restituiti da Tavily (niente link inventati);
  - la data deve essere nel futuro ed entro `events_days_ahead` giorni;
  - titolo e data sono obbligatori.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import httpx

from .config import ConciergeConfig

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"

# (prompt, schema) -> dict  — implementato da un provider LLM (vedi make_extractor)
Extractor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]

EVENTS_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["events"],
    "properties": {"events": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["title", "starts_at", "ends_at", "venue", "address", "url", "description", "price", "category"],
        "properties": {
            "title": {"type": "string"},
            "starts_at": {"type": "string", "description": "ISO 8601 con offset, es. 2026-12-05T21:00:00+01:00"},
            "ends_at": {"type": ["string", "null"]},
            "venue": {"type": ["string", "null"]},
            "address": {"type": ["string", "null"]},
            "url": {"type": "string", "description": "DEVE essere uno degli URL delle fonti fornite"},
            "description": {"type": "string", "description": "1-2 frasi in italiano"},
            "price": {"type": ["string", "null"], "description": "es. 'Gratis', 'da 10 €'"},
            "category": {"type": ["string", "null"], "description": "es. Mostra, Sagra, Concerto"},
        },
    }}},
}


class TavilyClient:
    def __init__(self, cfg: ConciergeConfig, http: httpx.AsyncClient):
        self.cfg = cfg
        self.http = http

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.tavily_key)

    async def search(self, query: str, max_results: int = 8) -> list[dict]:
        r = await self.http.post(
            TAVILY_URL,
            headers={"Authorization": f"Bearer {self.cfg.tavily_key}"},
            json={"query": query, "search_depth": "basic", "max_results": max_results, "topic": "general"},
        )
        r.raise_for_status()
        return r.json().get("results", [])


def build_prompt(city: str, today: str, results: list[dict]) -> str:
    sources = "\n\n".join(
        f"[{i + 1}] {r.get('title', '')}\nURL: {r.get('url', '')}\n{(r.get('content') or '')[:1200]}"
        for i, r in enumerate(results)
    )
    return (
        f"Oggi è {today}. Estrai dalle fonti qui sotto gli EVENTI a {city} che si svolgono da oggi in poi "
        "(concerti, mostre, sagre, spettacoli, mercatini…). Usa solo informazioni presenti nelle fonti: "
        "se una data o un orario non è scritto, non inventarlo e salta l'evento. "
        "Il campo url deve essere esattamente l'URL della fonte da cui prendi l'evento.\n\n" + sources
    )


async def web_events(
    tavily: TavilyClient, extract: Extractor, cfg: ConciergeConfig, city: str, query: str | None,
    now: datetime | None = None,
) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    q = f"eventi {query or ''} a {city} prossimi giorni".replace("  ", " ")
    results = await tavily.search(q)
    if not results:
        return []
    allowed = {r.get("url") for r in results if r.get("url")}
    data = await extract(build_prompt(city, now.date().isoformat(), results), EVENTS_SCHEMA)
    return validate_events(data.get("events") or [], allowed, cfg, now)


def validate_events(raw: list[dict], allowed_urls: set[str], cfg: ConciergeConfig, now: datetime) -> list[dict]:
    tz = ZoneInfo(cfg.default_tz)
    horizon = now + timedelta(days=cfg.events_days_ahead)
    cards = []
    for e in raw:
        url, title = e.get("url"), (e.get("title") or "").strip()
        if not title or url not in allowed_urls:
            log.info("Evento scartato (link non tra le fonti o senza titolo): %s", title)
            continue
        start = _parse_dt(e.get("starts_at"), tz)
        if not start or start < now - timedelta(hours=3) or start > horizon:
            continue
        end = _parse_dt(e.get("ends_at"), tz)
        cards.append({
            "id": "web:" + hashlib.sha1(f"{title}|{start.isoformat()}".encode()).hexdigest()[:16],
            "type": "event",
            "title": title,
            "description": e.get("description"),
            "category": e.get("category"),
            "startsAt": int(start.timestamp() * 1000),
            "endsAt": int(end.timestamp() * 1000) if end and end > start else None,
            "venue": e.get("venue"),
            "address": e.get("address"),
            "price": e.get("price"),
            "actionLabel": "Dettagli",
            "actionUrl": url,
            "attribution": "Fonte: " + (httpx.URL(url).host or "web"),
        })
    return cards


def _parse_dt(value: Any, tz: ZoneInfo) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def make_extractor(provider: str = "anthropic", model: str | None = None) -> Extractor:
    """Estrattore JSON strutturato con Groq, Claude (tool forzato) o OpenAI (json_schema strict)."""
    if provider == "groq":
        import os
        from openai import AsyncOpenAI
        from model_profiles import profile_for, resolve
        gclient = AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=os.getenv("GROQ_API_KEY"))
        gmodel = model or os.getenv("GROQ_FAST_MODEL") or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        effort = resolve("GROQ_FAST_REASONING_EFFORT", profile_for(gmodel).fast_reasoning_effort)

        async def _groq(prompt: str, schema: dict) -> dict:
            kwargs: dict = {
                "model": gmodel,
                "messages": [{"role": "user", "content": prompt + "\n\nRispondi SOLO con un oggetto JSON conforme a "
                                                              "questo schema:\n" + json.dumps(schema)}],
                "response_format": {"type": "json_object"},
            }
            if effort:
                kwargs["extra_body"] = {"reasoning_effort": effort}
            r = await gclient.chat.completions.create(**kwargs)
            return json.loads(r.choices[0].message.content or "{}")
        return _groq

    if provider == "openai":
        from openai import AsyncOpenAI
        client = AsyncOpenAI()

        async def _openai(prompt: str, schema: dict) -> dict:
            r = await client.chat.completions.create(
                model=model or "gpt-6-astra",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}},
            )
            return json.loads(r.choices[0].message.content or "{}")
        return _openai

    from anthropic import AsyncAnthropic
    client = AsyncAnthropic()

    async def _anthropic(prompt: str, schema: dict) -> dict:
        r = await client.messages.create(
            model=model or "claude-sonnet-5-5", max_tokens=2500,
            tools=[{"name": "report", "description": "Riporta i dati estratti", "input_schema": schema}],
            tool_choice={"type": "tool", "name": "report"},
            messages=[{"role": "user", "content": prompt}],
        )
        for b in r.content:
            if getattr(b, "type", None) == "tool_use":
                return dict(b.input)
        return {}
    return _anthropic
