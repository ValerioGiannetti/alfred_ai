"""Valori MET dal 2024 Adult Compendium of Physical Activities (adulti 19-59 anni).

Fonte: Herrmann SD et al., J Sport Health Sci 2024;13(1):6-12 — https://pacompendium.com
Codici e valori copiati dalla sezione "Conditioning Exercise" del PDF ufficiale.
1 MET = 3,5 mL O2/kg/min ≈ 1 kcal/kg/h.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Activity:
    code: str
    met: float
    description: str


_ROWS = [
    ("02020", 7.5, "Calisthenics (e.g., pushups, sit ups, pull-ups, jumping jacks, burpees, battling ropes), vigorous effort"),
    ("02022", 3.8, "Calisthenics (e.g., pushups, sit ups, pull-ups, lunges), moderate effort"),
    ("02024", 2.8, "Calisthenics (e.g., curl ups, abdominal crunches, plank), light effort"),
    ("02032", 6.0, "Circuit training, body weight exercises"),
    ("02035", 5.0, "Circuit training, moderate effort"),
    ("02050", 6.0, "Resistance (weight lifting - free weight, nautilus or universal-type), power lifting or body building, vigorous effort"),
    ("02052", 5.0, "Resistance (weight) training, squats, deadlift, slow or explosive effort"),
    ("02054", 3.5, "Resistance (weight) training, multiple exercises, 8-15 reps at varied resistance"),
    ("02056", 3.0, "Body weight resistance exercises (e.g., squat, lunge, push-up, crunch), general"),
    ("02057", 6.5, "Body weight resistance exercises (e.g., squat, lunge, push-up, crunch), high intensity"),
    ("02058", 9.8, "Kettle bell swings"),
    ("02061", 5.0, "Health club exercise classes general, gym/weight training combined in one visit"),
    ("02101", 2.3, "Stretching, mild"),
    ("02105", 2.8, "Pilates, general"),
    ("02175", 2.3, "Yoga, General"),
    ("02210", 7.0, "High intensity interval exercise, moderate effort"),
    ("02214", 11.0, "High intensity interval exercise, burpees, mountain climbers, squat jumps, Tabata, vigorous effort"),
]
COMPENDIUM_2024: dict[str, Activity] = {c: Activity(c, m, d) for c, m, d in _ROWS}

_WEIGHTED = re.compile(r"bilancier|manubri|kettlebell|ghisa|pesi|\bkg\b|\d+\s*kg|barbell|dumbbell|macchina|cavi|multipower", re.I)

# esercizio (come lo manda l'app) → (codice senza sovraccarico, codice con pesi, codice ad alta intensità)
_MAP: dict[str, tuple[str, str, str]] = {
    "squat":          ("02056", "02052", "02057"),
    "deadlift":       ("02056", "02052", "02050"),
    "lunge":          ("02056", "02054", "02057"),
    "push_up":        ("02022", "02022", "02020"),
    "bicep_curl":     ("02054", "02054", "02050"),
    "shoulder_press": ("02054", "02054", "02050"),
    "lateral_raise":  ("02054", "02054", "02050"),
    "plank":          ("02024", "02024", "02024"),
}
_DEFAULT = ("02056", "02054", "02050")


def choose_activity(exercise: str, title: str = "", detail: str | None = None, high_intensity: bool = False) -> Activity:
    """Sceglie la voce del Compendium per l'esercizio, distinguendo corpo libero / pesi / alta intensità."""
    bodyweight, weighted, intense = _MAP.get((exercise or "").lower(), _DEFAULT)
    if high_intensity:
        return COMPENDIUM_2024[intense]
    text = f"{title} {detail or ''}"
    return COMPENDIUM_2024[weighted if _WEIGHTED.search(text) else bodyweight]
