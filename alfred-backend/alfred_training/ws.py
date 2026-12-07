"""Integrazione WebSocket: `workout.session` (app → server) → `workout.result` (server → app).

    reply = await handle_workout_session(envelope)
    await websocket.send(json.dumps(reply))
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Awaitable, Callable

from .compendium import choose_activity
from .energy import estimate
from .feedback import rule_feedback

log = logging.getLogger(__name__)

CoachFn = Callable[[dict[str, Any], dict[str, Any]], Awaitable[str]]


def _envelope(type_: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_, "id": str(uuid.uuid4()), "ts": int(time.time() * 1000), "payload": payload}


def _is_high_intensity(session: dict[str, Any]) -> bool:
    """Alta intensità se il campo lo dice, oppure molte ripetizioni con recuperi brevi."""
    if str(session.get("intensity", "")).lower() in ("high", "vigorous", "alta"):
        return True
    sets = session.get("sets") or []
    active = sum(float(s.get("durationSec") or 0) for s in sets)
    total = float(session.get("durationSec") or 0)
    return len(sets) >= 3 and total > 0 and active / total > 0.75


async def handle_workout_session(
    envelope: dict[str, Any],
    coach_fn: CoachFn | None = None,
    default_weight_kg: float | None = None,
) -> dict[str, Any]:
    p = envelope.get("payload") or {}
    session_id = p.get("sessionId")
    if not session_id:
        return _envelope("error", {"message": "sessionId mancante", "code": "bad_request", "domain": "training"})

    exercise = str(p.get("exercise") or "")
    activity = choose_activity(exercise, p.get("title", ""), p.get("detail"), _is_high_intensity(p))
    duration = float(p.get("durationSec") or 0)
    if duration <= 0 and p.get("startedAt") and p.get("endedAt"):
        duration = (int(p["endedAt"]) - int(p["startedAt"])) / 1000
    weight = p.get("weightKg") if p.get("weightKg") is not None else default_weight_kg
    energy = estimate(activity, duration, weight)

    summary = {
        "kcal": energy.kcal, "net_kcal": energy.net_kcal, "met": activity.met,
        "compendium_code": activity.code, "activity": activity.description,
        "minutes": round(energy.hours * 60, 1), "weight_kg": energy.weight_kg,
    }
    feedback = rule_feedback(exercise, p.get("sets") or [])
    if coach_fn is not None:
        try:
            feedback = await coach_fn(p, summary) or feedback
        except Exception:
            log.exception("coach_fn fallita: uso il commento a regole")

    notes = [f"Compendium 2024 {activity.code}: {activity.met} MET × {energy.weight_kg:g} kg × {summary['minutes']} min"]
    if energy.weight_assumed:
        notes.append("Peso non impostato nell'app: calcolo con 70 kg (Impostazioni → Profilo).")

    log.info("workout.session %s %s: %d kcal (%s)", session_id[:8], exercise, energy.kcal, activity.code)
    return _envelope("workout.result", {
        "sessionId": session_id,
        "kcal": energy.kcal,
        "netKcal": energy.net_kcal,
        "met": activity.met,
        "activity": activity.description,
        "feedback": feedback,
        "notes": " ".join(notes),
    })
