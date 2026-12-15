"""Modello vision: dalla foto ai componenti del pasto con grammi stimati.

Due provider intercambiabili, entrambi con output strutturato (niente parsing di testo libero):
  - AnthropicVision: tool use forzato (`tool_choice`) con lo schema VISION_SCHEMA
  - OpenAIVision:    Chat Completions con `response_format` json_schema strict
  - Groq / Gemini:   stessa classe OpenAIVision sugli endpoint OpenAI-compatibili
                     (json_schema best-effort, ripiego su json_object; ragionamento al minimo)
  - FallbackVision:  primo provider + ripiego (VISION_FALLBACK), se il primo fallisce o è poco sicuro
"""
from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from .config import FoodConfig
from .prompt import SYSTEM_PROMPT, user_prompt
from .schemas import VISION_SCHEMA, VisionItem, VisionResult

log = logging.getLogger(__name__)


class VisionError(RuntimeError):
    pass


class VisionModel(Protocol):
    async def analyze(
        self, image_b64: str, mime: str, detected: list[dict] | None,
        meal_hint: str | None, planned_kcal: int | None, description: str | None = None,
        hints: str | None = None,
    ) -> VisionResult: ...


def parse_vision_output(data: dict[str, Any], max_items: int = 12) -> VisionResult:
    """Valida e normalizza l'output del modello (difensivo: i modelli a volte sbagliano i tipi)."""
    def num(v: Any, default: float = 0.0, lo: float = 0.0, hi: float = 1e6) -> float:
        try:
            x = float(v)
        except (TypeError, ValueError):
            return default
        return min(max(x, lo), hi)

    items: list[VisionItem] = []
    for raw in (data.get("items") or [])[:max_items]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name_it") or "").strip()
        grams = num(raw.get("grams"), hi=3000)
        if not name or grams <= 0:
            continue
        items.append(VisionItem(
            name_it=name,
            db_query=str(raw.get("db_query") or name).strip(),
            grams=grams,
            confidence=num(raw.get("confidence"), 0.5, 0.0, 1.0),
            kcal_estimate=num(raw.get("kcal_estimate"), hi=10000),
            protein_g=num(raw.get("protein_g"), hi=1000),
            carbs_g=num(raw.get("carbs_g"), hi=1000),
            fat_g=num(raw.get("fat_g"), hi=1000),
        ))
    return VisionResult(
        is_food=bool(data.get("is_food", bool(items))),
        dish_it=str(data.get("dish_it") or "").strip(),
        items=items,
        notes=str(data.get("notes") or "").strip(),
    )


class AnthropicVision:
    TOOL_NAME = "report_meal"

    def __init__(self, cfg: FoodConfig, client: Any | None = None):
        if client is None:
            from anthropic import AsyncAnthropic  # import pigro: serve solo se usi questo provider
            client = AsyncAnthropic(timeout=cfg.vision_timeout_s)
        self.client = client
        self.cfg = cfg

    async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal, description=None,
                      hints=None) -> VisionResult:
        content: list[dict] = []
        if image_b64:
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_b64}})
        content.append({"type": "text", "text": user_prompt(detected, meal_hint, planned_kcal, description, hints)})
        try:
            resp = await self.client.messages.create(
                model=self.cfg.anthropic_model,
                max_tokens=1500,
                system=SYSTEM_PROMPT,
                tools=[{
                    "name": self.TOOL_NAME,
                    "description": "Riporta i componenti del pasto con grammi e stime nutrizionali.",
                    "input_schema": VISION_SCHEMA,
                }],
                tool_choice={"type": "tool", "name": self.TOOL_NAME},
                messages=[{"role": "user", "content": content}],
            )
        except Exception as e:  # rete, rate limit, timeout…
            raise VisionError(f"Anthropic: {e}") from e

        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == self.TOOL_NAME:
                return parse_vision_output(dict(block.input), self.cfg.max_items)
        raise VisionError("Anthropic: nessun output strutturato nella risposta")


class OpenAIVision:
    def __init__(self, cfg: FoodConfig, client: Any | None = None, *, model: str | None = None,
                 strict: bool = True, detail: str | None = "high", extra_body: dict | None = None,
                 label: str = "OpenAI"):
        if client is None:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(timeout=cfg.vision_timeout_s)
        self.client = client
        self.cfg = cfg
        self.model = model or cfg.openai_model
        self.strict = strict
        self.detail = detail
        self.extra_body = extra_body
        self.label = label

    def _messages(self, image_b64, mime, detected, meal_hint, planned_kcal, json_hint: bool,
                  description: str | None = None, hints: str | None = None) -> list[dict]:
        text = user_prompt(detected, meal_hint, planned_kcal, description, hints)
        if json_hint:  # json_object richiede la parola JSON e lo schema nel prompt
            text += "\n\nRispondi SOLO con un oggetto JSON conforme a questo schema:\n" + json.dumps(VISION_SCHEMA)
        content: list[dict] = [{"type": "text", "text": text}]
        if image_b64:   # senza immagine: pasto descritto a parole
            image: dict[str, Any] = {"url": f"data:{mime};base64,{image_b64}"}
            if self.detail:
                image["detail"] = self.detail
            content.append({"type": "image_url", "image_url": image})
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]

    async def _call(self, messages: list[dict], response_format: dict) -> dict:
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "response_format": response_format}
        if self.extra_body:
            kwargs["extra_body"] = self.extra_body
        resp = await self.client.chat.completions.create(**kwargs)
        return json.loads(resp.choices[0].message.content or "{}")

    async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal, description=None,
                      hints=None) -> VisionResult:
        schema_fmt = {"type": "json_schema",
                      "json_schema": {"name": "meal", "schema": VISION_SCHEMA, "strict": self.strict}}
        try:
            try:
                data = await self._call(self._messages(image_b64, mime, detected, meal_hint, planned_kcal, False, description, hints), schema_fmt)
            except Exception as e:
                # alcuni modelli non supportano json_schema: riprova in JSON mode con lo schema nel prompt
                if self.strict or "response_format" not in str(e) and "json_schema" not in str(e):
                    raise
                log.info("%s: json_schema non supportato, ripiego su json_object", self.label)
                data = await self._call(self._messages(image_b64, mime, detected, meal_hint, planned_kcal, True, description, hints),
                                        {"type": "json_object"})
            return parse_vision_output(data, self.cfg.max_items)
        except json.JSONDecodeError as e:
            raise VisionError(f"{self.label}: JSON non valido ({e})") from e
        except VisionError:
            raise
        except Exception as e:
            raise VisionError(f"{self.label}: {e}") from e


GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def make_groq_vision(cfg: FoodConfig, client: Any | None = None) -> OpenAIVision:
    from model_profiles import profile_for
    prof = profile_for(cfg.groq_model)
    if prof.known and not prof.vision:
        raise ValueError(f"{cfg.groq_model} non legge immagini: imposta GROQ_VISION_MODEL (es. qwen/qwen3.8-27b) "
                         "oppure VISION_PROVIDER=gemini")
    if client is None:
        import os
        from openai import AsyncOpenAI
        client = AsyncOpenAI(base_url=GROQ_BASE_URL, api_key=os.getenv("GROQ_API_KEY"), timeout=cfg.vision_timeout_s)
    extra = {"reasoning_effort": cfg.groq_reasoning_effort} if cfg.groq_reasoning_effort else None
    return OpenAIVision(cfg, client, model=cfg.groq_model, strict=False, detail=None, extra_body=extra, label="Groq")


def make_gemini_vision(cfg: FoodConfig, client: Any | None = None) -> OpenAIVision:
    if client is None:
        import os
        from openai import AsyncOpenAI
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError("GEMINI_API_KEY mancante (Google AI Studio)")
        client = AsyncOpenAI(base_url=GEMINI_BASE_URL, api_key=key, timeout=cfg.vision_timeout_s)
    # Gemini 3 non permette di spegnere il ragionamento: "low" lo tiene al minimo utile
    extra = {"reasoning_effort": cfg.gemini_reasoning_effort} if cfg.gemini_reasoning_effort else None
    return OpenAIVision(cfg, client, model=cfg.gemini_model, strict=False, detail=None, extra_body=extra, label="Gemini")


class FallbackVision:
    """Primo provider + ripiego: si passa al secondo se il primo fallisce o è poco sicuro dei cibi."""

    def __init__(self, primary: VisionModel, fallback: VisionModel, min_confidence: float = 0.35):
        self.primary = primary
        self.fallback = fallback
        self.min_confidence = min_confidence

    async def analyze(self, image_b64, mime, detected, meal_hint, planned_kcal, description=None,
                      hints=None) -> VisionResult:
        args = (image_b64, mime, detected, meal_hint, planned_kcal)
        kw = {k: v for k, v in (("description", description), ("hints", hints)) if v}
        try:
            first = await self.primary.analyze(*args, **kw)
        except VisionError as e:
            log.warning("Vision principale fallita (%s): uso il ripiego", e)
            return await self.fallback.analyze(*args, **kw)
        if self.min_confidence > 0 and first.is_food and first.items:
            avg = sum(i.confidence for i in first.items) / len(first.items)
            if avg < self.min_confidence:
                log.info("Confidenza media %.2f < %.2f: secondo parere dal ripiego", avg, self.min_confidence)
                try:
                    second = await self.fallback.analyze(*args, **kw)
                except VisionError as e:
                    log.warning("Ripiego fallito (%s): tengo il primo risultato", e)
                    return first
                if second.is_food and second.items:
                    return second
        return first


def _make_one(cfg: FoodConfig, provider: str) -> VisionModel:
    if provider == "openai":
        return OpenAIVision(cfg)
    if provider == "anthropic":
        return AnthropicVision(cfg)
    if provider == "groq":
        return make_groq_vision(cfg)
    if provider == "gemini":
        return make_gemini_vision(cfg)
    raise ValueError(f"Provider vision sconosciuto: {provider!r} (usa 'groq', 'gemini', 'anthropic' o 'openai')")


def make_vision(cfg: FoodConfig) -> VisionModel:
    try:
        primary = _make_one(cfg, cfg.provider)
    except ValueError as e:
        if not cfg.fallback or cfg.fallback == cfg.provider:
            raise
        log.error("Vision '%s' non utilizzabile (%s): uso solo '%s'", cfg.provider, e, cfg.fallback)
        return _make_one(cfg, cfg.fallback)
    if not cfg.fallback or cfg.fallback == cfg.provider:
        return primary
    try:
        fallback = _make_one(cfg, cfg.fallback)
    except Exception as e:
        log.warning("Ripiego vision '%s' non attivo: %s", cfg.fallback, e)
        return primary
    log.info("Foto del cibo: %s, ripiego %s (sotto confidenza %.2f)", cfg.provider, cfg.fallback,
             cfg.fallback_min_confidence)
    return FallbackVision(primary, fallback, cfg.fallback_min_confidence)
