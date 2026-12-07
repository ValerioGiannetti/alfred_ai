"""Resoconto mensile: una volta al mese nutrizionista, personal trainer e tutor scrivono com'è andato il mese.

- I numeri li calcola il codice (eventi dell'app, abitudini, peso, ripassi): il modello li commenta e propone 1-2
  obiettivi per il mese dopo, non li inventa.
- Ogni agent scrive solo se nel mese c'è qualcosa di suo (pasti, allenamenti, ripassi): niente sezioni vuote.
- Parte il 1° del mese dalle 9 (o nei 3 giorni dopo, se il server era spento), una volta per mese e per persona.
- Resta nella sezione "Resoconti" dell'app; in chat arriva una card che lo apre, più la notifica.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

MONTHS_IT = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
             "ottobre", "novembre", "dicembre"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS monthly_reports (
  user_id TEXT NOT NULL, month TEXT NOT NULL, created INTEGER NOT NULL, sections TEXT NOT NULL,
  PRIMARY KEY (user_id, month));
"""
SECTIONS = [("nutritionist", "nutrition", "🍽️"), ("personal_trainer", "training", "💪"), ("istruzione", "study", "📚")]
SEND_FROM_HOUR, CATCH_UP_DAYS = 9, 3

INSTRUCTION = (
    "Scrivi il resoconto di {month} per l'utente, come suo {label}. Usa SOLO i numeri dei dati, senza inventarne. "
    "Tre parti brevi, in prosa, massimo 130 parole in tutto: com'è andata (2-3 numeri chiave, anche il confronto con "
    "il mese prima se c'è), cosa ha funzionato o cosa è stato difficile (con un'ipotesi concreta dai dati, es. il "
    "giorno o la voce saltata), 1-2 obiettivi semplici e misurabili per {next_month}. Tono sincero e incoraggiante, "
    "mai giudicante; se i dati sono pochi, dillo e proponi come raccoglierne di più. Niente titoli né elenchi lunghi."
)


def month_bounds(month: str, tz: str) -> tuple[date, date, int, int]:
    """"2026-11" → primo giorno, primo giorno del mese dopo, e gli stessi istanti in ms nel fuso dell'utente."""
    y, m = map(int, month.split("-"))
    first = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    z = ZoneInfo(tz)
    ms = lambda d: int(datetime.combine(d, datetime.min.time(), z).timestamp() * 1000)   # noqa: E731
    return first, nxt, ms(first), ms(nxt)


def month_label(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{MONTHS_IT[m - 1]} {y}"


def previous_month(d: date) -> str:
    p = d.replace(day=1) - timedelta(days=1)
    return f"{p.year}-{p.month:02d}"


class MonthlyReports:
    def __init__(self, db, store, brain, registry, study=None):
        self.db, self.store, self.brain, self.registry, self.study = db, store, brain, registry, study

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ------------------------------------------------------------------ archivio
    async def get(self, uid: str, month: str) -> dict | None:
        cur = await self.db.execute("SELECT month, created, sections FROM monthly_reports WHERE user_id=? AND month=?",
                                    (uid, month))
        r = await cur.fetchone()
        return self._row(r) if r else None

    async def list(self, uid: str, limit: int = 24) -> list[dict]:
        cur = await self.db.execute("SELECT month, created, sections FROM monthly_reports WHERE user_id=? "
                                    "ORDER BY month DESC LIMIT ?", (uid, limit))
        return [x for x in (self._row(r) for r in await cur.fetchall()) if x["sections"]]   # i mesi vuoti no

    @staticmethod
    def _row(r) -> dict:
        return {"month": r[0], "title": f"Resoconto di {month_label(r[0])}", "created": r[1],
                "sections": json.loads(r[2])}

    # ------------------------------------------------------------------ dati (codice, zero token)
    async def collect(self, uid: str, month: str, tz: str) -> dict:
        first, nxt, start, end = month_bounds(month, tz)
        days = (nxt - first).days
        out: dict = {}

        # nutrizione: pasti registrati, kcal, obiettivo, peso, aderenza al programma
        meals = [m for m in await self.store.events(uid, "meal.log", start) if m.get("ts", 0) < end]
        by_day: dict[str, int] = {}
        for m in meals:
            by_day[m.get("date") or ""] = by_day.get(m.get("date") or "", 0) + int(m.get("kcal") or 0)
        weights = [w for w in await self.store.events(uid, "body.weight", start) if w.get("ts", 0) < end]
        patterns = await self.store.habit_patterns(uid, tz, nxt) if hasattr(self.store, "habit_patterns") else None
        nut = (patterns.get("nutrition") if patterns else None)
        profile = await self.store.profile(uid)
        from .service import kcal_need
        need = (kcal_need(profile).get("need") or {}).get("targetKcal")
        if meals or weights or nut:
            logged = [v for k, v in by_day.items() if k]
            out["nutrition"] = {
                "days_in_month": days, "meals_logged": len(meals), "days_with_meals": len(logged),
                "avg_kcal_logged_days": round(sum(logged) / len(logged)) if logged else None,
                "daily_target_kcal": need,
                "days_over_target": sum(1 for v in logged if need and v > need),
                "weight_start": weights[0].get("weightKg") if weights else None,
                "weight_end": weights[-1].get("weightKg") if weights else None,
                "plan_adherence_pct": round(100 * nut.rate) if nut else None,
                "days_without_any_check": nut.skipped_days if nut else None,
                "hardest_weekdays": _weekdays(nut), "often_skipped": [t for t, *_ in (nut.skipped_items if nut else [])],
                "meal_times": [f"{t.title}: piano {t.planned}, di solito {t.usual}" for t in (nut.timing if nut else [])],
            }

        # allenamento: sessioni con il coach, aderenza, orario reale
        sessions = [w for w in await self.store.events(uid, "workout.session", start) if w.get("ts", 0) < end]
        tr = patterns.get("training") if patterns else None
        if sessions or tr:
            out["training"] = {
                "days_in_month": days, "coach_sessions": len(sessions),
                "coach_kcal": sum(int(w.get("kcal") or 0) for w in sessions),
                "plan_adherence_pct": round(100 * tr.rate) if tr else None,
                "plan_days": tr.days if tr else None, "days_without_any_check": tr.skipped_days if tr else None,
                "hardest_weekdays": _weekdays(tr), "often_skipped": [t for t, *_ in (tr.skipped_items if tr else [])],
                "usual_start": tr.usual_start if tr else None, "planned_start": tr.planned_start if tr else None,
            }

        # studio: ripassi, risposte giuste, tappe completate, stato dei percorsi
        if self.study is not None:
            st = await self.study.month_stats(uid, start, end)
            if st and (st["subjects"] or any(p["done"] for p in st["paths"])):
                out["study"] = {
                    "subjects": {s: {"reviews": v["reviews"],
                                     "correct_pct": round(100 * v["correct"] / v["reviews"]) if v["reviews"] else None,
                                     "topics_completed": v["topics_done"]} for s, v in st["subjects"].items()},
                    "paths": st["paths"],
                }
        return out

    # ------------------------------------------------------------------ scrittura (un agent per sezione)
    async def generate(self, uid: str, month: str, tz: str) -> dict | None:
        """Crea (o rifà) il resoconto del mese. None se nel mese non c'è niente di cui parlare."""
        data = await self.collect(uid, month, tz)
        prev = await self.collect(uid, previous_month(month_bounds(month, tz)[0]), tz)
        _, nxt, _, _ = month_bounds(month, tz)
        sections = []
        for agent, key, emoji in SECTIONS:
            if key not in data:
                continue
            label = self.registry.label(agent)
            payload = json.dumps({"mese": month_label(month), "dati": data[key], "mese_prima": prev.get(key)},
                                 ensure_ascii=False, default=str)
            try:
                text = await self.brain.compose(agent, INSTRUCTION.format(
                    month=month_label(month), label=label.lower(), next_month=MONTHS_IT[nxt.month - 1]), payload)
            except Exception:
                log.exception("Resoconto %s: sezione %s non scritta", month, agent)
                continue
            sections.append({"agent": agent, "label": label, "emoji": emoji, "text": text.strip(),
                             "stats": _headline(key, data[key])})
        if not sections:
            return None
        now = int(time.time() * 1000)
        await self.db.execute("INSERT OR REPLACE INTO monthly_reports(user_id, month, created, sections) VALUES (?,?,?,?)",
                              (uid, month, now, json.dumps(sections, ensure_ascii=False)))
        await self.db.commit()
        return await self.get(uid, month)


def _weekdays(p) -> list[str]:
    from .habits import WEEKDAY_IT
    return [WEEKDAY_IT[wd] for wd, _ in (p.weak_days if p else [])]


def _headline(key: str, d: dict) -> list[dict]:
    """2-4 numeri da mostrare in grande nell'app, presi dai dati (non dal testo del modello)."""
    out = []
    if key == "nutrition":
        if d.get("plan_adherence_pct") is not None:
            out.append({"label": "programma seguito", "value": f"{d['plan_adherence_pct']}%"})
        out.append({"label": "pasti registrati", "value": str(d["meals_logged"])})
        if d.get("avg_kcal_logged_days"):
            out.append({"label": "kcal medie", "value": str(d["avg_kcal_logged_days"])})
        if d.get("weight_start") and d.get("weight_end"):
            diff = round(float(d["weight_end"]) - float(d["weight_start"]), 1)
            out.append({"label": "peso", "value": f"{'+' if diff > 0 else ''}{diff} kg"})
    elif key == "training":
        if d.get("plan_adherence_pct") is not None:
            out.append({"label": "programma seguito", "value": f"{d['plan_adherence_pct']}%"})
        out.append({"label": "sessioni con il coach", "value": str(d["coach_sessions"])})
        if d.get("usual_start"):
            out.append({"label": "ora abituale", "value": d["usual_start"]})
    elif key == "study":
        reviews = sum(s["reviews"] for s in d["subjects"].values())
        done = sum(len(s["topics_completed"]) for s in d["subjects"].values())
        right = [s["correct_pct"] for s in d["subjects"].values() if s["correct_pct"] is not None]
        out.append({"label": "ripassi", "value": str(reviews)})
        if right:
            out.append({"label": "risposte giuste", "value": f"{round(sum(right) / len(right))}%"})
        out.append({"label": "tappe completate", "value": str(done)})
    return out[:4]


class MonthlyScheduler:
    """Ogni ora: il 1° del mese (o nei 3 giorni dopo) dalle 9, per chi non l'ha ancora, prepara e consegna il
    resoconto del mese appena finito."""

    def __init__(self, reports: MonthlyReports, deliver, users, timezone_of, interval_s: float = 3600):
        self.reports, self.deliver, self.users, self.timezone_of = reports, deliver, users, timezone_of
        self.interval_s = interval_s
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        await asyncio.sleep(120)
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Resoconti mensili")
            await asyncio.sleep(self.interval_s)

    async def tick(self, now_utc: datetime | None = None) -> list[tuple[str, str]]:
        sent = []
        for uid in await self.users():
            tz = await self.timezone_of(uid)
            now = (now_utc or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
            if now.day > 1 + CATCH_UP_DAYS or now.hour < SEND_FROM_HOUR:
                continue
            month = previous_month(now.date())
            if await self.reports.get(uid, month):
                continue
            report = await self.reports.generate(uid, month, tz)
            if report:
                await self.deliver(uid, report)
                sent.append((uid, month))
                log.info("Resoconto di %s consegnato a %s (%d sezioni)", month, uid, len(report["sections"]))
            else:
                # niente di cui parlare: segno il mese come fatto (vuoto) per non ricontrollarlo ogni ora
                await self.reports.db.execute(
                    "INSERT OR IGNORE INTO monthly_reports(user_id, month, created, sections) VALUES (?,?,?,?)",
                    (uid, month, int(time.time() * 1000), "[]"))
                await self.reports.db.commit()
        return sent
