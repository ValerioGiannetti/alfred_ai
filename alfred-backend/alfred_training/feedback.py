"""Commento del personal trainer sulla sessione, a regole (in italiano).

Puoi sostituirlo con il tuo agent LLM passando `coach_fn` a handle_workout_session:
riceve la sessione e il riepilogo calcolato e restituisce il testo del commento.
"""
from __future__ import annotations

from typing import Any

# codice errore (dall'app) → consiglio
ADVICE: dict[str, dict[str, str]] = {
    "squat": {"torso": "il busto si inclina troppo in avanti: petto alto e peso sui talloni"},
    "lunge": {"torso": "il busto si piega in avanti: tienilo verticale"},
    "push_up": {"hips": "il bacino esce dalla linea: contrai addome e glutei"},
    "bicep_curl": {"elbow": "il gomito si sposta in avanti: tienilo fermo vicino al busto"},
    "lateral_raise": {"too_high": "sali oltre le spalle: fermati all'altezza delle spalle"},
    "plank": {"hips": "il bacino si alza o cede: tieni spalle, anche e caviglie in linea"},
}


def rule_feedback(exercise: str, sets: list[dict[str, Any]]) -> str:
    if not sets:
        return "Nessuna serie registrata."
    hold = any(s.get("holdSec") is not None for s in sets)
    parts: list[str] = []

    if hold:
        total = sum(int(s.get("holdSec") or 0) for s in sets)
        parts.append(f"{len(sets)} serie, {total} s di tenuta in totale.")
    else:
        reps = sum(int(s.get("reps") or 0) for s in sets)
        target = sum(int(s.get("targetReps") or 0) for s in sets)
        parts.append(f"{len(sets)} serie, {reps} ripetizioni" + (f" su {target}." if target else "."))
        if target and reps < 0.8 * target:
            parts.append("Sei sotto l'obiettivo: se è stata la fatica, la prossima volta riduci il carico.")
        elif target and all(int(s.get("reps") or 0) >= int(s.get("targetReps") or 0) for s in sets):
            parts.append("Obiettivo raggiunto in tutte le serie: se ti è sembrato facile, possiamo aumentare.")

        partials = sum(int(s.get("partialReps") or 0) for s in sets)
        if partials:
            parts.append(f"{partials} ripetizioni incomplete: lavora sull'ampiezza del movimento.")

        tempos = [float(s["avgRepSec"]) for s in sets if s.get("avgRepSec")]
        if tempos and sum(tempos) / len(tempos) < 1.2:
            parts.append("Ritmo molto veloce: rallenta la fase di discesa (2-3 secondi).")

    faults: dict[str, int] = {}
    for s in sets:
        for code, n in (s.get("faults") or {}).items():
            faults[code] = faults.get(code, 0) + int(n)
    advice = ADVICE.get(exercise, {})
    for code, n in sorted(faults.items(), key=lambda kv: -kv[1]):
        tip = advice.get(code, f"attenzione alla postura ({code})")
        parts.append(f"In {n} {'occasioni' if hold else 'ripetizioni'} {tip}.")
    if not faults:
        parts.append("Postura corretta per tutta la sessione.")
    return " ".join(parts)
