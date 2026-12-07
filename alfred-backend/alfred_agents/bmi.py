"""BMI (indice di massa corporea): calcolo, fasce OMS per adulti e limiti, in codice (zero token).

Il BMI è un'indicazione grossolana: non distingue muscoli e grasso, e per i minori di 18 anni non si usano le
fasce degli adulti ma i percentili per età e sesso (curve di crescita: le valuta il pediatra).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

# fasce OMS per adulti (limite superiore escluso)
BANDS = [
    (18.5, "sottopeso", "under"),
    (25.0, "normopeso", "normal"),
    (30.0, "sovrappeso", "over"),
    (35.0, "obesità di classe I", "obese"),
    (40.0, "obesità di classe II", "obese"),
    (float("inf"), "obesità di classe III", "obese"),
]
HEALTHY = (18.5, 24.9)


@dataclass
class BmiResult:
    bmi: float | None
    category: str | None          # "normopeso", … (None per i minori)
    band: str | None              # under | normal | over | obese (colori dell'app)
    healthyMinKg: float | None    # pesi corrispondenti al normopeso per quell'altezza
    healthyMaxKg: float | None
    note: str

    def to_dict(self) -> dict:
        return asdict(self)


def compute(weight_kg: float | None, height_cm: float | None, age: int | None = None) -> BmiResult | None:
    """None se mancano peso o altezza o sono fuori scala (dati probabilmente sbagliati)."""
    try:
        w, h = float(weight_kg), float(height_cm)
    except (TypeError, ValueError):
        return None
    if not (20 <= w <= 400 and 100 <= h <= 250):
        return None
    m = h / 100
    value = round(w / (m * m), 1)
    lo, hi = round(HEALTHY[0] * m * m, 1), round(HEALTHY[1] * m * m, 1)
    if age is not None and age < 18:
        return BmiResult(value, None, None, None, None,
                         "Sotto i 18 anni le fasce degli adulti non valgono: il BMI va letto sui percentili "
                         "per età e sesso, meglio con il pediatra.")
    category, band = next((c, b) for limit, c, b in BANDS if value < limit)
    notes = ["È un'indicazione generale: non distingue muscoli e grasso, quindi chi fa molta forza può risultare "
             "\"sovrappeso\" pur essendo in forma."]
    if age is not None and age >= 65:
        notes.append("Dopo i 65 anni un BMI un po' più alto è spesso considerato accettabile: meglio valutarlo "
                     "con il medico.")
    if value < 17 or value >= 35:
        notes.append("Con questo valore è utile parlarne con il medico.")
    return BmiResult(value, category, band, lo, hi, " ".join(notes))


def text(r: BmiResult | None) -> str | None:
    """Riga per il contesto dei modelli e per il tool."""
    if r is None:
        return None
    if r.category is None:
        return f"BMI {r.bmi} (minorenne: fasce adulti non applicabili, servono i percentili)"
    return (f"BMI {r.bmi} ({r.category}); peso nella fascia normopeso per la sua altezza: "
            f"{r.healthyMinKg}-{r.healthyMaxKg} kg")
