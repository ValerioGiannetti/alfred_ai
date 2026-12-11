"""Piani settimanali: schema che compilano gli agent, modifiche mirate e conversione nel formato dell'app.

Gli agent compilano `PlanOut` (campi semplici, snake_case). Il server lo converte nel `WeekPlan` dell'app
(`plan.data`) e calcola da sé ciò che è meccanico: badge, ordinamento, orari, promemoria, calorie degli esercizi.
"""
from __future__ import annotations

import logging

import re
import secrets
import time
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from alfred_training.compendium import choose_activity
from alfred_training.energy import estimate

log = logging.getLogger(__name__)

DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
DAY_IT = {"MON": "Lunedì", "TUE": "Martedì", "WED": "Mercoledì", "THU": "Giovedì",
          "FRI": "Venerdì", "SAT": "Sabato", "SUN": "Domenica"}
_DAY_ALIASES = {
    **{d.lower(): d for d in DAYS},
    **{v.lower(): k for k, v in DAY_IT.items()},
    **{v.lower().replace("ì", "i"): k for k, v in DAY_IT.items()},
    "lun": "MON", "mar": "TUE", "mer": "WED", "gio": "THU", "ven": "FRI", "sab": "SAT", "dom": "SUN",
    "monday": "MON", "tuesday": "TUE", "wednesday": "WED", "thursday": "THU", "friday": "FRI",
    "saturday": "SAT", "sunday": "SUN", **{str(i + 1): d for i, d in enumerate(DAYS)},
}

# Esercizi che il coach con fotocamera dell'app sa contare
COACH_EXERCISES = ("squat", "push_up", "bicep_curl", "lunge", "shoulder_press", "lateral_raise", "deadlift", "plank")

Day = Literal["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
CoachExercise = Literal["squat", "push_up", "bicep_curl", "lunge", "shoulder_press", "lateral_raise", "deadlift", "plank"]


class PlanItemOut(BaseModel):
    time: str | None = Field(default=None, description="Orario 'HH:mm' (pasto o inizio sessione); null se indifferente")
    title: str = Field(description="Nome breve del pasto o dell'esercizio, in italiano")
    detail: str | None = Field(default=None, description="Alimenti con grammature, oppure note di esecuzione")
    kcal: int | None = Field(default=None, description="Pasti: kcal previste del pasto")
    protein_g: int | None = Field(default=None, description="Pasti: grammi di proteine")
    carbs_g: int | None = Field(default=None, description="Pasti: grammi di carboidrati")
    fat_g: int | None = Field(default=None, description="Pasti: grammi di grassi")
    exercise: CoachExercise | None = Field(default=None, description="Allenamento: codice per il coach con fotocamera, "
                                           "solo se l'esercizio è uno di quelli supportati")
    sets: int | None = Field(default=None, description="Allenamento: numero di serie")
    reps: int | None = Field(default=None, description="Allenamento: ripetizioni per serie")
    hold_sec: int | None = Field(default=None, description="Allenamento isometrico: secondi per serie")
    rest_sec: int | None = Field(default=None, description="Allenamento: recupero tra le serie in secondi")
    duration_min: int | None = Field(default=None, description="Cardio, mobilità o riscaldamento: durata in minuti")


class DayOut(BaseModel):
    day: Day = Field(description="Giorno: MON, TUE, WED, THU, FRI, SAT o SUN")
    title: str | None = Field(default=None, description="Titolo del giorno (es. 'Upper body', 'Riposo attivo')")
    items: list[PlanItemOut] = Field(default_factory=list, description="Pasti o esercizi del giorno, in ordine")


class PlanOut(BaseModel):
    title: str = Field(description="Titolo del programma")
    start_date: str | None = Field(default=None, description="Primo giorno del programma yyyy-MM-dd. Di norma "
                                   "DOMANI; oggi solo se l'utente lo chiede e le attività di oggi non sono già passate")
    notes: str | None = Field(default=None, description="Note generali (1-3 frasi)")
    target_kcal: int | None = Field(default=None, description="Nutrizione: kcal giornaliere target")
    protein_g: int | None = None
    carbs_g: int | None = None
    fat_g: int | None = None
    days: list[DayOut] = Field(default_factory=list, description="I 7 giorni della settimana")


class ItemOp(BaseModel):
    """Modifica puntuale di UNA voce di un giorno, lasciando intatte tutte le altre."""
    day: Day = Field(description="Giorno da modificare")
    op: Literal["add", "remove", "replace"] = Field(description="add = aggiungi; remove = togli; replace = sostituisci")
    target: str | None = Field(default=None, description="remove/replace: titolo (anche parziale) della voce esistente")
    position: int | None = Field(default=None, description="add: posizione (1 = prima); null = in fondo")
    item: PlanItemOut | None = Field(default=None, description="add/replace: la voce nuova, completa")


class DayMove(BaseModel):
    """Spostare la sessione di un giorno sulla SCHEDA (non in calendario)."""
    from_day: Day = Field(description="Giorno in cui la sessione è ora")
    to_day: Day = Field(description="Giorno in cui spostarla (uguale a from_day se cambia solo l'orario)")
    time: str | None = Field(default=None, description="Nuovo orario d'inizio 'HH:mm'; null = resta quello di prima")
    only_this_week: bool = Field(default=False, description="true se l'utente sposta solo questa volta ('oggi non "
                                 "posso', 'questa settimana'): dopo il giorno della sessione la scheda torna com'era. "
                                 "false se cambia per sempre ('d'ora in poi', 'da adesso il martedì')")


class ExpertOut(BaseModel):
    """Risposta strutturata di nutrizionista e personal trainer."""
    message: str = Field(description="Messaggio breve per la chat (2-6 frasi), in italiano, senza ripetere tutto il piano")
    plan_action: Literal["none", "create", "update"] = Field(
        description="'create' nuovo programma completo in `plan`; 'update' modifica del programma attuale "
                    "con i soli giorni cambiati in `replace_days`; 'none' solo risposta/consiglio")
    plan: PlanOut | None = Field(default=None, description="Solo con plan_action='create'")
    item_ops: list[ItemOp] = Field(default_factory=list, description=(
        "Solo con plan_action='update': modifiche puntuali (aggiungere, togliere o sostituire UNA voce). "
        "Preferisci queste a replace_days: le altre voci del giorno restano come sono"))
    replace_days: list[DayOut] = Field(default_factory=list, description=(
        "Solo con plan_action='update' e solo se cambi un giorno INTERO: i giorni rifatti, ciascuno COMPLETO"))
    move_days: list[DayMove] = Field(default_factory=list, description=(
        "Solo con plan_action='update': SPOSTARE una sessione a un altro giorno o a un altro orario. Le sessioni "
        "dei due giorni si scambiano (se il giorno di arrivo era riposo, il giorno di partenza diventa riposo)"))
    new_title: str | None = Field(default=None, description="Solo se cambia il titolo del programma")
    notes_to_add: list[str] = Field(default_factory=list, description="Note da aggiungere al programma")


class RecipeIngredient(BaseModel):
    name: str = Field(description="Ingrediente")
    quantity: str = Field(description="Quantità, es. '60 g', '1 cucchiaino', 'q.b.'")


class RecipeOut(BaseModel):
    """Ricetta di un pasto del programma (1 porzione, con le grammature del piano)."""
    title: str
    servings: int = Field(description="Porzioni (di norma 1)")
    minutes: int | None = Field(default=None, description="Tempo totale in minuti")
    ingredients: list[RecipeIngredient]
    steps: list[str] = Field(description="Passaggi in ordine, frasi brevi e concrete")
    tips: list[str] = Field(default_factory=list, description="0-3 consigli (varianti, conservazione…)")


class ExerciseOut(BaseModel):
    """Spiegazione di un esercizio del programma di allenamento."""
    title: str
    muscles: list[str] = Field(description="Muscoli principali coinvolti")
    equipment: list[str] = Field(default_factory=list, description="Attrezzi necessari; vuoto = corpo libero")
    setup: list[str] = Field(description="Posizione di partenza, 1-3 punti")
    steps: list[str] = Field(description="Esecuzione passo per passo, frasi brevi")
    breathing: str | None = Field(default=None, description="Come respirare")
    mistakes: list[str] = Field(default_factory=list, description="2-4 errori comuni da evitare")
    easier: str | None = Field(default=None, description="Variante più facile")
    harder: str | None = Field(default=None, description="Variante più difficile")
    safety: list[str] = Field(default_factory=list, description="Avvertenze legate a infortuni o limiti del profilo")


# ---------------------------------------------------------------------------
# Normalizzazione
# ---------------------------------------------------------------------------
_TIME = re.compile(r"^\s*(\d{1,2})[:.h](\d{2})\s*$")


def norm_day(value: str) -> str | None:
    return _DAY_ALIASES.get(str(value).strip().lower())


def norm_time(value: str | None) -> str | None:
    if not value:
        return None
    m = _TIME.match(str(value))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def new_plan_id(domain: str) -> str:
    return f"plan-{domain}-{datetime.now():%Y%m%d}-{secrets.token_hex(3)}"


def apply_update(base: PlanOut, out: ExpertOut) -> PlanOut:
    """Applica in modo deterministico solo le modifiche richieste (giorni sostituiti per intero)."""
    updated = base.model_copy(deep=True)
    if out.new_title:
        updated.title = out.new_title
    if out.plan is not None:  # alcuni modelli rimandano i target dentro `plan` anche in update
        for f in ("target_kcal", "protein_g", "carbs_g", "fat_g"):
            if getattr(out.plan, f) is not None:
                setattr(updated, f, getattr(out.plan, f))
    by_day = {d.day: d for d in updated.days}
    for mv in out.move_days:
        move_day(by_day, mv.from_day, mv.to_day, mv.time)
    for d in out.replace_days:
        key = norm_day(d.day)
        if key:
            by_day[key] = d.model_copy(update={"day": key})
    for opx in out.item_ops:
        key = norm_day(opx.day)
        if not key:
            continue
        day = by_day.get(key) or DayOut(day=key, items=[])
        items = list(day.items)
        idx = _find_item(items, opx.target) if opx.target else None
        if opx.op == "add" and opx.item is not None:
            pos = len(items) if opx.position is None else max(0, min(len(items), opx.position - 1))
            if opx.item.time is None and items and pos > 0:   # stesso orario della sessione del giorno
                opx.item.time = items[pos - 1].time
            items.insert(pos, opx.item)
        elif opx.op == "remove" and idx is not None:
            items.pop(idx)
        elif opx.op == "replace" and idx is not None and opx.item is not None:
            if opx.item.time is None:
                opx.item.time = items[idx].time
            items[idx] = opx.item
        else:
            log.info("Modifica puntuale ignorata (voce '%s' non trovata il %s)", opx.target, key)
            continue
        by_day[key] = day.model_copy(update={"items": items})
    updated.days = [by_day[d] for d in DAYS if d in by_day]
    for note in out.notes_to_add:
        if note and note not in (updated.notes or ""):
            updated.notes = f"{updated.notes}\n{note}".strip() if updated.notes else note
    return updated


def session_time(day: DayOut | None) -> str | None:
    """Orario d'inizio della sessione (il primo orario del giorno)."""
    return next((t for t in (norm_time(it.time) for it in (day.items if day else [])) if t), None)


def is_rest(day: DayOut | None) -> bool:
    return day is None or not day.items or bool(day.title and day.title.lower().startswith("riposo"))


def _with_time(day: DayOut, t: str | None) -> DayOut:
    """Stessa sessione con un altro orario d'inizio (resta sul primo esercizio, come vuole l'app)."""
    if not t or not day.items:
        return day
    items = [it.model_copy(update={"time": None}) for it in day.items]
    items[0] = items[0].model_copy(update={"time": t})
    return day.model_copy(update={"items": items})


def move_day(by_day: dict, from_day: str, to_day: str, time: str | None = None) -> bool:
    """Sposta la sessione di `from_day` a `to_day` scambiando i due giorni (la sessione si porta dietro il suo
    orario, salvo `time`). Stesso giorno + `time` = cambia solo l'orario. Ritorna False se non c'è nulla da spostare."""
    a, b = norm_day(from_day), norm_day(to_day)
    t = norm_time(time) if time else None
    if not a or not b or is_rest(by_day.get(a)):
        return False
    src = by_day[a]
    if a == b:
        if not t:
            return False
        by_day[a] = _with_time(src, t)
        return True
    dst = by_day.get(b) or DayOut(day=b, title="Riposo", items=[])
    by_day[b] = _with_time(src.model_copy(update={"day": b}), t)
    by_day[a] = dst.model_copy(update={"day": a})
    return True


def next_date(day_key: str, today: date) -> date:
    """La prossima data (oggi compreso) di quel giorno della settimana."""
    return today + timedelta(days=(DAYS.index(day_key) - today.weekday()) % 7)


def _find_item(items: list[PlanItemOut], target: str) -> int | None:
    """Indice della voce il cui titolo corrisponde meglio a `target` (uguale, poi contenuto, poi parole)."""
    t = target.strip().lower()
    for pred in (lambda x: x == t, lambda x: t in x or x in t,
                 lambda x: bool(set(t.split()) & set(x.split()) - {"di", "con", "e", "al", "alla", "il", "la"})):
        for i, it in enumerate(items):
            if pred(it.title.strip().lower()):
                return i
    return None


def _training_minutes(it: PlanItemOut) -> float:
    if it.duration_min:
        return float(it.duration_min)
    sets = it.sets or 1
    rest = it.rest_sec if it.rest_sec is not None else 60
    if it.hold_sec:
        work = it.hold_sec
    elif it.reps:
        work = it.reps * 3.0  # ~3 s per ripetizione
    else:
        return 0.0
    return (sets * work + max(0, sets - 1) * rest) / 60


def _tag(domain: str, it: PlanItemOut) -> str | None:
    if domain == "nutrition":
        return f"{it.kcal} kcal" if it.kcal else None
    if it.sets and it.hold_sec:
        return f"{it.sets}x{it.hold_sec}s"
    if it.sets and it.reps:
        return f"{it.sets}x{it.reps}"
    if it.duration_min:
        return f"{it.duration_min} min"
    return None


def _detail(domain: str, it: PlanItemOut) -> str | None:
    parts = [it.detail.strip()] if it.detail and it.detail.strip() else []
    if domain == "nutrition":
        macros = [f"{lbl} {v} g" for lbl, v in (("P", it.protein_g), ("C", it.carbs_g), ("G", it.fat_g)) if v is not None]
        if macros:
            parts.append(" · ".join(macros))
    elif it.rest_sec and it.sets and it.sets > 1:
        parts.append(f"Recupero {it.rest_sec}s")
    return " — ".join(parts) or None


def effective_start(plan: PlanOut, now: datetime) -> date:
    """Primo giorno da cui il programma conta davvero.

    - senza data: domani;
    - una data futura: quella;
    - oggi o una data già passata (es. conferma arrivata giorni dopo): oggi solo se la prima attività con
      orario di oggi non è ancora passata, altrimenti domani (niente colazione delle 7 segnata come
      saltata a un programma confermato alle 15)."""
    today = now.date()
    try:
        wanted = date.fromisoformat(plan.start_date) if plan.start_date else today + timedelta(days=1)
    except ValueError:
        wanted = today + timedelta(days=1)
    if wanted > today:
        return wanted
    key = DAYS[today.weekday()]
    day = next((d for d in plan.days if norm_day(d.day) == key), None)
    times = sorted(t for t in (norm_time(it.time) for it in (day.items if day else [])) if t)
    if not times:  # oggi riposo o senza orari: può partire oggi
        return today
    first = datetime.combine(today, datetime.strptime(times[0], "%H:%M").time(), now.tzinfo)
    return today if now < first else today + timedelta(days=1)


def to_app_plan(plan: PlanOut, domain: str, plan_id: str, status: str = "proposed",
                weight_kg: float | None = None) -> dict:
    """PlanOut → WeekPlan dell'app (camelCase, come in Protocol.kt)."""
    days_by_key: dict[str, DayOut] = {}
    for d in plan.days:
        key = norm_day(d.day)
        if key:
            days_by_key[key] = d
    out_days = []
    for key in DAYS:
        d = days_by_key.get(key)
        if d is None:
            continue
        items = []
        first_timed = True
        for it in d.items:
            t = norm_time(it.time)
            notify = True
            if domain == "training":
                # un solo promemoria per sessione: l'orario resta sul primo esercizio che lo indica
                if t and first_timed:
                    first_timed = False
                else:
                    t, notify = None, False
            kcal = it.kcal
            if domain == "training" and kcal is None:
                minutes = _training_minutes(it)
                if minutes > 0:
                    kcal = estimate(choose_activity(it.exercise or "", it.title, it.detail, False),
                                    minutes * 60, weight_kg).kcal
            item = {"time": t, "title": it.title.strip(), "detail": _detail(domain, it), "tag": _tag(domain, it),
                    "notify": notify, "kcal": kcal}
            if domain == "training":
                item.update({"exercise": it.exercise, "sets": it.sets, "reps": it.reps,
                             "holdSec": it.hold_sec, "restSec": it.rest_sec})
            items.append({k: v for k, v in item.items() if v is not None})
        # pasti in ordine di orario (quelli senza orario restano in fondo, nell'ordine dato)
        if domain == "nutrition":
            items.sort(key=lambda x: x.get("time") or "99:99")
        out_days.append({"day": key, "title": d.title or DAY_IT[key], "summary": _summary(domain, d, items),
                         "items": items})

    notes = [plan.notes] if plan.notes else []
    if domain == "nutrition" and plan.target_kcal:
        macro = " · ".join(f"{lbl} {v} g" for lbl, v in (("Proteine", plan.protein_g), ("Carboidrati", plan.carbs_g),
                                                          ("Grassi", plan.fat_g)) if v)
        notes.append(f"Obiettivo: {plan.target_kcal} kcal/giorno" + (f" ({macro})" if macro else ""))
    return {"domain": domain, "id": plan_id, "status": status, "title": plan.title, "startDate": plan.start_date,
            "generatedAt": int(time.time() * 1000), "notes": "\n".join(notes) or None, "days": out_days}


def _summary(domain: str, day: DayOut, items: list[dict]) -> str | None:
    if not items:
        return "Riposo"
    if domain == "nutrition":
        total = sum(i.get("kcal") or 0 for i in items)
        return f"≈ {total} kcal · {len(items)} pasti" if total else f"{len(items)} pasti"
    minutes = round(sum(_training_minutes(it) for it in day.items))
    return f"{len(items)} esercizi" + (f" · ~{minutes} min" if minutes else "")


def check_plan(plan: PlanOut, domain: str) -> list[str]:
    """Controlli di coerenza: problemi da far correggere all'agent (lista vuota = ok)."""
    problems = []
    keys = [norm_day(d.day) for d in plan.days]
    missing = [DAY_IT[d] for d in DAYS if d not in keys]
    if missing:
        problems.append("mancano i giorni: " + ", ".join(missing))
    if domain == "nutrition":
        for d in plan.days:
            if not d.items:
                problems.append(f"{d.day}: nessun pasto")
                continue
            if any(it.kcal is None for it in d.items):
                problems.append(f"{d.day}: ogni pasto deve avere le kcal")
            if plan.target_kcal and all(it.kcal for it in d.items):
                total = sum(it.kcal for it in d.items)
                if abs(total - plan.target_kcal) > 0.1 * plan.target_kcal:
                    problems.append(f"{d.day}: {total} kcal, lontano dal target {plan.target_kcal} (±10%)")
            if any(norm_time(it.time) is None for it in d.items):
                problems.append(f"{d.day}: ogni pasto deve avere l'orario HH:mm")
    return problems


def plan_digest(plan: PlanOut) -> str:
    """Versione compatta del piano da passare all'agent per le modifiche (meno token del JSON)."""
    lines = [f"Titolo: {plan.title}" + (f" · inizia il {plan.start_date}" if plan.start_date else "")]
    if plan.target_kcal:
        lines.append(f"Target: {plan.target_kcal} kcal, P {plan.protein_g} g, C {plan.carbs_g} g, G {plan.fat_g} g")
    for d in plan.days:
        lines.append(f"{d.day} ({d.title or ''}):")
        for i, it in enumerate(d.items, 1):
            bits = [f"{i}.", it.time or "", it.title]
            if it.kcal:
                bits.append(f"{it.kcal} kcal (P {it.protein_g} C {it.carbs_g} G {it.fat_g})")
            if it.sets:
                bits.append(f"{it.sets}x{it.reps or (str(it.hold_sec) + 's')}")
            if it.rest_sec is not None:
                bits.append(f"rec {it.rest_sec}s")
            if it.duration_min:
                bits.append(f"{it.duration_min} min")
            if it.exercise:
                bits.append(f"[{it.exercise}]")
            if it.detail:
                bits.append(f"— {it.detail}")
            lines.append("  - " + " ".join(b for b in bits if b))
    if plan.notes:
        lines.append(f"Note: {plan.notes}")
    return "\n".join(lines)
