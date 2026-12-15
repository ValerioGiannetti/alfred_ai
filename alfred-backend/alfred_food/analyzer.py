"""Orchestrazione: foto → modello vision (cosa e quanto) → database (kcal/macro) → food.result."""
from __future__ import annotations

import asyncio
import base64
import binascii
import logging

from .config import FoodConfig
from .nutrition_db import NutritionDB
from .schemas import FoodItemOut, FoodResultOut, Per100g, VisionItem
from .vision import VisionError, VisionModel, make_vision

log = logging.getLogger(__name__)


class FoodInputError(ValueError):
    """Richiesta non valida (immagine mancante/troppo grande)."""


class FoodAnalyzer:
    def __init__(self, cfg: FoodConfig | None = None, vision: VisionModel | None = None, db: NutritionDB | None = None):
        self.cfg = cfg or FoodConfig()
        self.vision = vision or make_vision(self.cfg)
        self.db = db or NutritionDB(self.cfg)

    async def analyze(self, request_id: str, payload: dict) -> FoodResultOut:
        text = (payload.get("text") or "").strip() if isinstance(payload.get("text"), str) else ""
        if text and not payload.get("image"):
            # pasto descritto a parole (inserimento manuale o dalla chat)
            if len(text) > 500:
                raise FoodInputError("Descrizione troppo lunga")
            image_b64, mime, extra = None, None, {"description": text}
        else:
            image_b64, mime = self._validate(payload)
            extra = {}
            if text:   # foto + «non è giusto, è…»: la correzione dell'utente guida la nuova analisi
                if len(text) > 500:
                    raise FoodInputError("Descrizione troppo lunga")
                extra["hints"] = ("L'UTENTE CORREGGE: nella foto c'è «" + text + "». Questa indicazione ha la precedenza "
                                  "su ciò che sembra: usa la foto solo per stimare le quantità.")
        learned = payload.get("learned")
        if isinstance(learned, list) and learned:
            lines = [f"«{c.get('wrong')}» era in realtà «{c.get('right')}»" for c in learned[:15]
                     if isinstance(c, dict) and c.get("wrong") and c.get("right")]
            if lines:
                note = ("Correzioni fatte da questo utente in passato (tienine conto se il piatto è simile): "
                        + "; ".join(lines) + ".")
                extra["hints"] = (extra.get("hints", "") + "\n" + note).strip()
        vr = await self.vision.analyze(
            image_b64, mime,
            detected=payload.get("detected") or None,
            meal_hint=payload.get("mealHint"),
            planned_kcal=payload.get("plannedKcal"),
            **extra,
        )
        if not vr.is_food or not vr.items:
            return FoodResultOut(requestId=request_id, items=[], notes=vr.notes or (
                "Non riconosco cibo nella descrizione" if text and image_b64 is None else "Non vedo cibo nella foto"))

        # ricerche nel database in parallelo
        per100 = await asyncio.gather(
            *(self.db.lookup(it.name_it, it.db_query) for it in vr.items), return_exceptions=True,
        )
        items: list[FoodItemOut] = []
        fallbacks: list[str] = []
        for it, p in zip(vr.items, per100):
            if isinstance(p, BaseException):
                log.warning("Lookup fallito per %s: %s", it.name_it, p)
                p = None
            out, used_db = self._combine(it, p)
            items.append(out)
            if not used_db:
                fallbacks.append(it.name_it)

        notes = [vr.notes] if vr.notes else []
        if image_b64 is None:
            notes.insert(0, "Stima dalla descrizione, senza foto: porzioni tipiche se non le hai indicate.")
        if fallbacks:
            notes.append("Valori stimati dal modello per: " + ", ".join(fallbacks) + ".")
        return FoodResultOut(
            requestId=request_id,
            items=items,
            totalKcal=sum(i.kcal for i in items),
            notes=" ".join(notes) or None,
        )

    def _combine(self, it: VisionItem, p: Per100g | None) -> tuple[FoodItemOut, bool]:
        """Grammi dal modello × valori per 100 g dal database. Ritorna (item, ha_usato_il_database)."""
        f = it.grams / 100.0
        if p is not None:
            kcal_db = p.kcal * f
            est = it.kcal_estimate
            # controllo di coerenza: un match sbagliato (crudo/cotto, alimento diverso) si vede subito
            plausible = est <= 0 or self.cfg.mismatch_low <= (kcal_db / est if est else 1) <= self.cfg.mismatch_high
            if plausible:
                return FoodItemOut(
                    name=it.name_it, grams=round(it.grams), kcal=round(kcal_db),
                    protein=_r(p.protein, f), carbs=_r(p.carbs, f), fat=_r(p.fat, f),
                    confidence=round(it.confidence, 2), source=p.source,
                ), True
            log.info("Scarto match DB per %s: db=%.0f kcal, stima=%.0f kcal (%s)", it.name_it, kcal_db, est, p.source)

        return FoodItemOut(
            name=it.name_it, grams=round(it.grams), kcal=round(it.kcal_estimate),
            protein=round(it.protein_g, 1), carbs=round(it.carbs_g, 1), fat=round(it.fat_g, 1),
            # senza conferma del database l'incertezza è maggiore
            confidence=round(it.confidence * 0.8, 2), source="model",
        ), False

    def _validate(self, payload: dict) -> tuple[str, str]:
        image = payload.get("image")
        if not image or not isinstance(image, str):
            raise FoodInputError("Immagine mancante")
        mime = payload.get("mime") or "image/jpeg"
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            raise FoodInputError(f"Formato non supportato: {mime}")
        try:
            raw = base64.b64decode(image, validate=True)
        except (binascii.Error, ValueError) as e:
            raise FoodInputError("Immagine base64 non valida") from e
        if len(raw) > self.cfg.max_image_bytes:
            raise FoodInputError("Immagine troppo grande")
        return image, mime

    async def aclose(self) -> None:
        await self.db.aclose()


def _r(per100: float | None, factor: float) -> float | None:
    return None if per100 is None else round(per100 * factor, 1)


__all__ = ["FoodAnalyzer", "FoodInputError", "VisionError"]
