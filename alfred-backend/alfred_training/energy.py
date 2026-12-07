"""Calorie bruciate: kcal = MET × peso (kg) × durata (ore)."""
from __future__ import annotations

from dataclasses import dataclass

from .compendium import Activity

DEFAULT_WEIGHT_KG = 70.0
MAX_HOURS = 3.0


@dataclass
class EnergyEstimate:
    kcal: int
    net_kcal: int      # oltre il metabolismo a riposo: (MET − 1) × kg × h
    hours: float
    weight_kg: float
    weight_assumed: bool


def estimate(activity: Activity, duration_sec: float, weight_kg: float | None) -> EnergyEstimate:
    """La durata include le pause tra le serie: i MET del Compendium per l'allenamento con i pesi
    si riferiscono all'attività nel suo complesso, recuperi compresi."""
    assumed = weight_kg is None or not (30 <= weight_kg <= 250)
    kg = DEFAULT_WEIGHT_KG if assumed else float(weight_kg)
    hours = min(max(duration_sec, 0) / 3600.0, MAX_HOURS)
    return EnergyEstimate(
        kcal=round(activity.met * kg * hours),
        net_kcal=round(max(activity.met - 1.0, 0.0) * kg * hours),
        hours=hours,
        weight_kg=kg,
        weight_assumed=assumed,
    )
