"""Abitudini calcolate dai dati dell'app (codice puro, zero token).

Da `plan.progress` (spunte), `meal.log` (pasti fotografati/registrati) e dal programma attivo ricava:
- aderenza vera: le voci previste dal programma, compresi i giorni in cui non è stato spuntato niente;
- giorni della settimana più difficili;
- voci saltate quasi sempre;
- orari reali dei pasti rispetto al piano (dall'ora della foto o, in mancanza, della spunta);
- a che ora ci si allena davvero.

Si contano solo i giorni da quando l'utente ha iniziato a usare le spunte per quel programma:
chi non spunta mai non risulta "uno che salta tutto".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from .plans import DAYS

WEEKDAY_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
DOMAIN_IT = {"nutrition": "Alimentazione", "training": "Allenamento"}

WINDOW_DAYS = 28
MIN_ITEM_SAMPLES = 3        # una voce è "saltata spesso" solo se prevista almeno 3 volte…
SKIPPED_ITEM_RATE = 0.34    # …e fatta al massimo un terzo delle volte
MIN_WEEKDAY_SAMPLES = 2     # settimane osservate per giudicare un giorno
WEAK_DAY_GAP = 0.30         # 30 punti sotto la media…
WEAK_DAY_MAX = 0.50         # …e comunque sotto il 50%
MEAL_SHIFT_MIN = 45         # pasti: scarto mediano che vale la pena segnalare
TRAINING_SHIFT_MIN = 90
MIN_TIME_SAMPLES = 3


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _hm(s: str | None) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})", s or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def fmt_hm(minutes: float) -> str:
    m = int(round(minutes)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def _items(plan_app: dict | None, d: date) -> list[dict]:
    if not plan_app:
        return []
    key = DAYS[d.weekday()]
    for day in plan_app.get("days", []):
        if day.get("day") == key:
            return day.get("items", []) or []
    return []


@dataclass
class SlotTiming:
    planned: str          # "13:00"
    title: str
    usual: str            # "13:40"
    delta_min: int        # +40 = più tardi del piano
    samples: int


@dataclass
class DomainPattern:
    domain: str
    done: int = 0
    total: int = 0
    days: int = 0
    skipped_days: int = 0
    weekdays: dict[int, list[int]] = field(default_factory=dict)       # wd -> [done, total]
    weak_days: list[tuple[int, float]] = field(default_factory=list)   # (wd, rate)
    skipped_items: list[tuple[str, int, int]] = field(default_factory=list)  # (titolo, fatte, previste)
    timing: list[SlotTiming] = field(default_factory=list)
    usual_start: str | None = None      # allenamento: ora tipica della prima spunta
    planned_start: str | None = None
    start_samples: int = 0

    @property
    def rate(self) -> float:
        return self.done / self.total if self.total else 0.0


@dataclass
class Patterns:
    domains: dict[str, DomainPattern] = field(default_factory=dict)

    def get(self, domain: str) -> DomainPattern | None:
        return self.domains.get(domain)


def analyze(plans: dict[str, dict | None], progress: list[dict], meals: list[dict], today: date,
            tz: str, window_days: int = WINDOW_DAYS) -> Patterns:
    z = ZoneInfo(tz)
    out = Patterns()
    for domain, plan in plans.items():
        if not plan:
            continue
        evs = sorted((e for e in progress if e.get("domain") == domain and e.get("date")), key=lambda e: e.get("ts") or 0)
        if not evs:
            continue   # non usa le spunte per questo programma: niente conclusioni
        first_use = min(date.fromisoformat(e["date"]) for e in evs)
        start = max(today - timedelta(days=window_days), first_use)
        if plan.get("startDate"):
            start = max(start, date.fromisoformat(plan["startDate"]))

        # ultimo stato per (giorno, voce) e ora della prima spunta "fatto"
        state: dict[tuple[str, str], bool] = {}
        first_done_ts: dict[tuple[str, str], int] = {}
        for e in evs:
            k = (e["date"], _norm(e.get("title")))
            state[k] = bool(e.get("done", True))
            if e.get("done", True) and e.get("ts") and k not in first_done_ts:
                first_done_ts[k] = int(e["ts"])
        meal_ts: dict[tuple[str, str], int] = {}
        if domain == "nutrition":
            for m in meals:
                if m.get("date") and m.get("ts"):
                    meal_ts.setdefault((m["date"], _norm(m.get("title"))), int(m["ts"]))
                    if m.get("plannedItemIndex") is not None:
                        meal_ts.setdefault((m["date"], f"#{m['plannedItemIndex']}"), int(m["ts"]))

        p = DomainPattern(domain)
        per_title: dict[str, list] = {}
        per_slot: dict[int, dict] = {}
        starts: list[int] = []
        wd_days: dict[int, int] = {}
        d = start
        while d < today:
            items = _items(plan, d)
            if items:
                ds = d.isoformat()
                p.days += 1
                wd_days[d.weekday()] = wd_days.get(d.weekday(), 0) + 1
                day_done = 0
                day_first: int | None = None
                for i, it in enumerate(items):
                    title = it.get("title") or ""
                    k = (ds, _norm(title))
                    done = state.get(k, False)
                    day_done += done
                    t = per_title.setdefault(_norm(title), [title, 0, 0])
                    t[1] += done
                    t[2] += 1
                    wd = p.weekdays.setdefault(d.weekday(), [0, 0])
                    wd[0] += done
                    wd[1] += 1
                    if not done:
                        continue
                    ts = meal_ts.get(k) or meal_ts.get((ds, f"#{i}")) or first_done_ts.get(k)
                    if ts is None:
                        continue
                    local = datetime.fromtimestamp(ts / 1000, z)
                    if local.date() != d:
                        continue   # spuntato il giorno dopo: l'ora non dice niente
                    actual = local.hour * 60 + local.minute
                    day_first = actual if day_first is None else min(day_first, actual)
                    planned = _hm(it.get("time"))
                    if domain == "nutrition" and planned is not None:
                        s = per_slot.setdefault(planned, {"titles": {}, "actual": []})
                        s["titles"][title] = s["titles"].get(title, 0) + 1
                        s["actual"].append(actual)
                p.done += day_done
                p.total += len(items)
                if day_done == 0:
                    p.skipped_days += 1
                if day_first is not None:
                    starts.append(day_first)
            d += timedelta(days=1)

        if not p.total:
            continue
        overall = p.rate
        for wd, (dn, tot) in sorted(p.weekdays.items()):
            if wd_days.get(wd, 0) < MIN_WEEKDAY_SAMPLES or not tot:
                continue
            r = dn / tot
            if r <= WEAK_DAY_MAX and overall - r >= WEAK_DAY_GAP:
                p.weak_days.append((wd, r))
        p.skipped_items = sorted(
            [(t, dn, tot) for t, dn, tot in per_title.values() if tot >= MIN_ITEM_SAMPLES and dn / tot <= SKIPPED_ITEM_RATE],
            key=lambda x: (x[1] / x[2], -x[2]))[:3]
        for planned, s in sorted(per_slot.items()):
            if len(s["actual"]) < MIN_TIME_SAMPLES:
                continue
            usual = median(s["actual"])
            delta = int(round(usual - planned))
            if abs(delta) >= MEAL_SHIFT_MIN:
                title = max(s["titles"].items(), key=lambda kv: kv[1])[0]
                p.timing.append(SlotTiming(fmt_hm(planned), title, fmt_hm(usual), delta, len(s["actual"])))
        if domain == "training" and len(starts) >= MIN_TIME_SAMPLES:
            p.usual_start = fmt_hm(median(starts))
            p.start_samples = len(starts)
            planned_times = []   # ora della prima voce di ogni giorno della settimana
            for x in range(7):
                times = [t for t in (_hm(it.get("time")) for it in _items(plan, today - timedelta(days=x))) if t is not None]
                if times:
                    planned_times.append(min(times))
            if planned_times:
                p.planned_start = fmt_hm(median(planned_times))
        out.domains[domain] = p
    return out


def patterns_text(p: Patterns) -> list[str]:
    lines: list[str] = []
    for domain, dp in p.domains.items():
        label = DOMAIN_IT.get(domain, domain)
        skipped = f", {dp.skipped_days} giorni senza nessuna voce fatta" if dp.skipped_days else ""
        lines.append(f"{label}: {round(100 * dp.rate)}% delle voci previste fatte in {dp.days} giorni di programma{skipped}")
        for wd, r in dp.weak_days:
            lines.append(f"{label}, giorno più difficile: {WEEKDAY_IT[wd]} ({round(100 * r)}% contro {round(100 * dp.rate)}% di media)")
        for title, dn, tot in dp.skipped_items:
            lines.append(f"{label}, voce saltata spesso: «{title}» fatta {dn} volte su {tot}")
        for t in dp.timing:
            when = "più tardi" if t.delta_min > 0 else "prima"
            lines.append(f"{t.title} (piano {t.planned}): di solito verso le {t.usual}, {abs(t.delta_min)} min {when} "
                         f"({t.samples} volte, dall'ora di foto o spunta)")
        if dp.usual_start and dp.planned_start and abs(_hm(dp.usual_start) - _hm(dp.planned_start)) >= TRAINING_SHIFT_MIN:
            lines.append(f"Si allena di solito verso le {dp.usual_start} (il programma prevede le {dp.planned_start})")
        elif dp.usual_start:
            lines.append(f"Si allena di solito verso le {dp.usual_start}")
    return lines
