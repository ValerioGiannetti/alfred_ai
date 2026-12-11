"""Valutazione della composizione corporea e obiettivi sicuri, con numeri calcolati (niente stime a occhio).

- Grasso corporeo: metodo della Marina USA dalle circonferenze (principale), bilancia impedenziometrica se c'è,
  stima visiva dalla foto solo come controllo (se si discosta molto, lo si dice).
- Massa grassa e magra, BMI, FFMI (indice di massa magra, corretto per l'altezza).
- Metabolismo: Mifflin-St Jeor × livello di attività.
- Obiettivi: grasso di arrivo sano per sesso ed età, kg di grasso da perdere mantenendo la massa magra, muscolo
  realistico al mese per anni di allenamento, calorie e proteine al giorno, settimane stimate.
- Limiti di sicurezza: ritmo massimo di dimagrimento, soglie minime di grasso e di calorie, niente obiettivi di
  dimagrimento sotto i 18 anni o in sottopeso (si consiglia il medico).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

ACTIVITY = {"sedentario": 1.2, "leggero": 1.375, "moderato": 1.55, "attivo": 1.725, "molto_attivo": 1.9}
GOALS = ("dimagrire", "massa", "ricomposizione", "mantenimento")
# grasso di arrivo "atletico ma sostenibile" e soglia sotto cui non si propone di scendere
TARGET_BF = {"m": (12.0, 15.0), "f": (20.0, 24.0)}
FLOOR_BF = {"m": 8.0, "f": 16.0}
MIN_KCAL = {"m": 1500, "f": 1200}
KCAL_PER_KG_FAT = 7700


@dataclass
class Measures:
    sex: str                     # "m" | "f"
    age: int
    height_cm: float
    weight_kg: float
    waist_cm: float | None = None    # uomo: all'ombelico; donna: punto più stretto
    neck_cm: float | None = None
    hip_cm: float | None = None      # donna: punto più largo dei glutei
    activity: str = "moderato"
    goal: str = "ricomposizione"
    training_years: float = 0.0
    bia_bf: float | None = None      # % dalla bilancia impedenziometrica, se c'è
    visual_bf: tuple[float, float] | None = None   # intervallo stimato dalla foto
    notes: list[str] = field(default_factory=list)

    def check(self) -> list[str]:
        p = []
        if self.sex not in ("m", "f"):
            p.append("sesso: 'm' o 'f' (serve per le formule)")
        if not 10 <= self.age <= 100:
            p.append("età non plausibile")
        if not 120 <= self.height_cm <= 230:
            p.append("altezza non plausibile (cm)")
        if not 30 <= self.weight_kg <= 300:
            p.append("peso non plausibile (kg)")
        for name, v, lo, hi in (("vita", self.waist_cm, 45, 200), ("collo", self.neck_cm, 20, 70),
                                ("fianchi", self.hip_cm, 60, 200)):
            if v is not None and not lo <= v <= hi:
                p.append(f"circonferenza {name} non plausibile (cm)")
        if self.activity not in ACTIVITY:
            p.append(f"attività: {', '.join(ACTIVITY)}")
        if self.goal not in GOALS:
            p.append(f"obiettivo: {', '.join(GOALS)}")
        return p


def navy_bf(m: Measures) -> float | None:
    """Metodo della Marina USA (circonferenze in cm). Errore tipico di qualche punto percentuale."""
    try:
        if m.sex == "m" and m.waist_cm and m.neck_cm and m.waist_cm > m.neck_cm:
            return 495 / (1.0324 - 0.19077 * math.log10(m.waist_cm - m.neck_cm) + 0.15456 * math.log10(m.height_cm)) \
                - 450
        if m.sex == "f" and m.waist_cm and m.neck_cm and m.hip_cm and m.waist_cm + m.hip_cm > m.neck_cm:
            return 495 / (1.29579 - 0.35004 * math.log10(m.waist_cm + m.hip_cm - m.neck_cm)
                          + 0.22100 * math.log10(m.height_cm)) - 450
    except ValueError:
        return None
    return None


def muscle_per_month(sex: str, years: float) -> float:
    """Muscolo realistico al mese (kg) per anni di allenamento costante: stima prudente (modello di McDonald)."""
    base = 0.8 if years < 1 else 0.4 if years < 2 else 0.2 if years < 3 else 0.1
    return base * (0.5 if sex == "f" else 1.0)


def assess(m: Measures) -> dict:
    problems = m.check()
    if problems:
        raise ValueError("; ".join(problems))
    h = m.height_cm / 100
    bmi = m.weight_kg / h ** 2
    estimates = {}
    nv = navy_bf(m)
    if nv is not None:
        estimates["marina_usa"] = round(nv, 1)
    if m.bia_bf is not None:
        estimates["bilancia"] = round(m.bia_bf, 1)
    if not estimates and m.visual_bf:
        estimates["foto"] = round(sum(m.visual_bf) / 2, 1)
    if not estimates:
        raise ValueError("servono vita e collo (e fianchi per le donne) oppure la % della bilancia")
    # la Marina vale di più; la bilancia la affianca; la foto solo se manca tutto il resto
    if "marina_usa" in estimates and "bilancia" in estimates:
        bf = 0.6 * estimates["marina_usa"] + 0.4 * estimates["bilancia"]
    else:
        bf = next(iter(estimates.values()))
    bf = max(3.0, min(60.0, bf))
    warnings = []
    if m.visual_bf:
        lo, hi = m.visual_bf
        if bf < lo - 4 or bf > hi + 4:
            warnings.append(f"la foto suggerisce {lo:g}-{hi:g}% ma le misure danno {bf:.1f}%: ricontrolla come hai "
                            f"preso vita e collo (metro orizzontale, senza stringere, pancia rilassata)")
    fat = m.weight_kg * bf / 100
    lean = m.weight_kg - fat
    ffmi = lean / h ** 2 + 6.1 * (1.8 - h)
    s = 5 if m.sex == "m" else -161
    bmr = 10 * m.weight_kg + 6.25 * m.height_cm - 5 * m.age + s
    tdee = bmr * ACTIVITY[m.activity]
    out = {"bmi": round(bmi, 1), "grasso_percento": round(bf, 1), "stime_grasso": estimates,
           "massa_grassa_kg": round(fat, 1), "massa_magra_kg": round(lean, 1), "ffmi": round(ffmi, 1),
           "metabolismo_basale_kcal": round(bmr), "fabbisogno_kcal": round(tdee), "avvisi": warnings}

    minor = m.age < 18
    under = bmi < 18.5 or bf < FLOOR_BF[m.sex]
    goal = m.goal
    if (minor or under) and goal in ("dimagrire", "ricomposizione"):
        goal = "mantenimento"
        warnings.append("niente obiettivi di dimagrimento: " + ("sotto i 18 anni" if minor else
                        "peso o grasso già bassi") + " — meglio parlarne con un medico o un nutrizionista")
    lo_t, hi_t = TARGET_BF[m.sex]
    if m.age >= 40:                      # con l'età un po' di grasso in più è fisiologico
        lo_t, hi_t = lo_t + 2, hi_t + 2
    target_bf = min(bf, hi_t) if goal in ("dimagrire", "ricomposizione") else bf
    target_bf = max(target_bf, lo_t if goal == "dimagrire" else target_bf, FLOOR_BF[m.sex] + 2)
    mpm = muscle_per_month(m.sex, m.training_years)
    plan: dict = {"obiettivo": goal}
    protein = round(min(2.2, 1.8 if goal != "massa" else 1.8) * m.weight_kg)
    if goal == "dimagrire" or (goal == "ricomposizione" and bf > hi_t + 3):
        target_w = lean / (1 - target_bf / 100)
        to_lose = max(0.0, m.weight_kg - target_w)
        rate = min(0.0075 * m.weight_kg, 0.9)                     # kg/settimana: ≤ 0,75% del peso
        deficit = min(rate * KCAL_PER_KG_FAT / 7, 0.25 * tdee)
        kcal = max(MIN_KCAL[m.sex], tdee - deficit)
        rate = (tdee - kcal) * 7 / KCAL_PER_KG_FAT
        weeks = to_lose / rate if rate > 0 else None
        plan.update({"grasso_obiettivo_percento": round(target_bf, 1), "peso_obiettivo_kg": round(target_w, 1),
                     "grasso_da_perdere_kg": round(to_lose, 1), "calorie_giorno": round(kcal),
                     "ritmo_kg_settimana": round(rate, 2), "settimane_stimate": round(weeks) if weeks else None,
                     "proteine_g_giorno": round(2.0 * m.weight_kg),
                     "muscolo_possibile_nel_frattempo_kg": round(mpm * (weeks or 0) / 4.345 * 0.5, 1)})
    elif goal == "massa":
        surplus = 300 if m.training_years < 2 else 200
        months = 6
        plan.update({"calorie_giorno": round(tdee + surplus), "muscolo_al_mese_kg": round(mpm, 2),
                     "muscolo_in_6_mesi_kg": round(mpm * months, 1),
                     "peso_in_6_mesi_kg": round(m.weight_kg + mpm * months * 1.4, 1),
                     "proteine_g_giorno": protein,
                     "nota": "aumento di peso atteso un po' superiore al solo muscolo (acqua, glicogeno, poco grasso)"})
    else:   # ricomposizione o mantenimento
        kcal = tdee - (250 if goal == "ricomposizione" else 0)
        plan.update({"calorie_giorno": round(max(MIN_KCAL[m.sex], kcal)), "proteine_g_giorno": round(2.0 * m.weight_kg),
                     "muscolo_al_mese_kg": round(mpm * (0.6 if goal == "ricomposizione" else 0.5), 2),
                     "grasso_obiettivo_percento": round(target_bf, 1)})
    out["piano"] = plan
    out["note"] = ["stime da allenatore, non una diagnosi: per dati clinici DEXA o plicometria da un professionista",
                   "rifai misure e foto ogni 4 settimane, al mattino, a digiuno, nella stessa posa e luce"]
    return out
