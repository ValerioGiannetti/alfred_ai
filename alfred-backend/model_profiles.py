"""Impostazioni automatiche per modello Groq: basta cambiare il nome del modello nel .env.

Ogni famiglia accetta parametri diversi (documentazione Groq, "Reasoning"):
  - Qwen 3.x:   reasoning_format parsed|raw|hidden (con tool o JSON serve parsed o hidden);
                reasoning_effort none|default|low|medium|high ("none" solo Qwen).
  - GPT-OSS:    reasoning_format NON supportato (il ragionamento arriva in un campo separato);
                reasoning_effort low|medium|high.
  - Altri:      nessun parametro di ragionamento (scelta prudente: un parametro sbagliato = errore 400).

Le variabili d'ambiente restano come override: valore "auto" (o assente) = profilo, valore vuoto = non inviare.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelProfile:
    family: str
    vision: bool = False
    # esperti: ragionamento separato dal testo
    reasoning_format: str | None = None
    reasoning_effort: str | None = None
    # router, estrazione, foto: il ragionamento minimo possibile
    fast_reasoning_effort: str | None = None
    strict_json: bool = False
    production: bool = False   # "production" su Groq; gli altri sono preview e possono sparire
    known: bool = True


# Ordine: dal prefisso più specifico al più generico
_PROFILES: list[tuple[str, ModelProfile]] = [
    ("qwen/qwen3.8", ModelProfile("qwen3", vision=True, reasoning_format="parsed", fast_reasoning_effort="none",
                                  strict_json=True)),
    ("qwen/qwen3.6", ModelProfile("qwen3", vision=True, reasoning_format="parsed", fast_reasoning_effort="none")),
    ("qwen/qwen3", ModelProfile("qwen3", reasoning_format="parsed", fast_reasoning_effort="none")),
    ("openai/gpt-oss-safeguard", ModelProfile("gpt-oss", fast_reasoning_effort="low")),
    ("openai/gpt-oss", ModelProfile("gpt-oss", reasoning_effort="medium", fast_reasoning_effort="low",
                                    strict_json=True, production=True)),
    ("meta-llama/llama-4", ModelProfile("llama", vision=True)),
    ("llama-3", ModelProfile("llama", production=True)),
]
_UNKNOWN = ModelProfile("sconosciuto", known=False)


def profile_for(model: str) -> ModelProfile:
    m = (model or "").strip().lower()
    for prefix, prof in _PROFILES:
        if m.startswith(prefix):
            return prof
    return _UNKNOWN


def resolve(env_name: str, auto_value: str | None) -> str | None:
    """Valore dell'override: assente/"auto" → dal profilo; "" → nessuno; altro → quello."""
    raw = os.getenv(env_name)
    if raw is None or raw.strip().lower() == "auto":
        return auto_value
    return raw.strip() or None


def describe(role: str, model: str) -> str:
    p = profile_for(model)
    bits = [f"{role}: {model} ({p.family}"]
    if not p.known:
        bits.append(", profilo sconosciuto: nessun parametro di ragionamento")
    elif not p.production:
        bits.append(", PREVIEW su Groq: può essere ritirato con poco preavviso")
    return "".join(bits) + ")"
