"""Integrazione con il protocollo WebSocket dell'app Alfred.

    reply = await handle_food_analyze(envelope, analyzer)
    await websocket.send(json.dumps(reply))

`envelope` è il frame ricevuto: {"type": "food.analyze", "id": "...", "ts": ..., "payload": {...}}.
Ritorna sempre un envelope da inviare: `food.result` oppure `error` con domain "food".
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from .analyzer import FoodAnalyzer, FoodInputError
from .vision import VisionError

log = logging.getLogger(__name__)


def _envelope(type_: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_, "id": str(uuid.uuid4()), "ts": int(time.time() * 1000), "payload": payload}


def error_envelope(message: str, code: str) -> dict[str, Any]:
    return _envelope("error", {"message": message, "code": code, "domain": "food"})


async def handle_food_analyze(envelope: dict[str, Any], analyzer: FoodAnalyzer) -> dict[str, Any]:
    request_id = envelope.get("id") or ""
    payload = envelope.get("payload") or {}
    t0 = time.perf_counter()
    try:
        result = await analyzer.analyze(request_id, payload)
    except FoodInputError as e:
        return error_envelope(str(e), "bad_request")
    except VisionError as e:
        log.error("Vision fallita: %s", e)
        return error_envelope("Analisi della foto non riuscita, riprova tra poco", "vision_unavailable")
    except Exception:
        log.exception("Errore inatteso nell'analisi del cibo")
        return error_envelope("Errore interno durante l'analisi", "internal")

    log.info("food.analyze %s: %d alimenti, %s kcal in %.1fs",
             request_id[:8], len(result.items), result.totalKcal, time.perf_counter() - t0)
    return _envelope("food.result", result.to_payload())
