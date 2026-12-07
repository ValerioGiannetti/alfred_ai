"""Strutture dati: output del modello vision e risposta `food.result` per l'app."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class VisionItem:
    """Un alimento visto nella foto (stimato dal modello vision)."""
    name_it: str
    db_query: str            # nome generico in inglese per USDA, con stato di cottura ("pasta, cooked")
    grams: float
    confidence: float
    kcal_estimate: float     # usate solo se il database non ha l'alimento
    protein_g: float
    carbs_g: float
    fat_g: float


@dataclass
class VisionResult:
    is_food: bool
    dish_it: str
    items: list[VisionItem]
    notes: str = ""


@dataclass
class Per100g:
    """Valori nutrizionali per 100 g da un database."""
    kcal: float
    protein: float | None
    carbs: float | None
    fat: float | None
    source: str              # "usda:<fdcId> <descrizione>" | "local:<nome>"


@dataclass
class FoodItemOut:
    """Formato atteso dall'app Android (net/Protocol.kt → FoodItem)."""
    name: str
    grams: int | None
    kcal: int
    protein: float | None = None
    carbs: float | None = None
    fat: float | None = None
    confidence: float | None = None
    source: str | None = None  # campo extra: l'app lo ignora, utile per debug/log


@dataclass
class FoodResultOut:
    """Payload di `food.result` (net/Protocol.kt → FoodResult)."""
    requestId: str
    items: list[FoodItemOut] = field(default_factory=list)
    totalKcal: int | None = None
    notes: str | None = None

    def to_payload(self) -> dict[str, Any]:
        d = asdict(self)
        # niente null superflui: l'app ha explicitNulls = false
        d["items"] = [{k: v for k, v in it.items() if v is not None} for it in d["items"]]
        return {k: v for k, v in d.items() if v is not None}


# JSON Schema dell'output del modello vision.
# Compatibile con OpenAI structured outputs (strict: tutto required, additionalProperties false)
# e con il tool use forzato di Anthropic.
VISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_food", "dish_it", "items", "notes"],
    "properties": {
        "is_food": {"type": "boolean", "description": "true se nella foto c'è cibo o bevande da registrare"},
        "dish_it": {"type": "string", "description": "Nome del piatto complessivo in italiano"},
        "notes": {"type": "string", "description": "Incertezze principali, in italiano, max 1 frase"},
        "items": {
            "type": "array",
            "description": "Componenti separati del pasto (max 12)",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name_it", "db_query", "grams", "confidence",
                             "kcal_estimate", "protein_g", "carbs_g", "fat_g"],
                "properties": {
                    "name_it": {"type": "string", "description": "Nome in italiano, es. 'Spaghetti alla carbonara'"},
                    "db_query": {"type": "string", "description":
                                 "Nome generico INGLESE per il database USDA, con stato di cottura, "
                                 "es. 'spaghetti, cooked', 'rice, white, cooked', 'olive oil'"},
                    "grams": {"type": "number", "description": "Peso stimato della porzione in grammi"},
                    "confidence": {"type": "number", "description": "0..1, sicurezza su identità e porzione"},
                    "kcal_estimate": {"type": "number", "description": "kcal stimate per questa porzione"},
                    "protein_g": {"type": "number"},
                    "carbs_g": {"type": "number"},
                    "fat_g": {"type": "number"},
                },
            },
        },
    },
}
