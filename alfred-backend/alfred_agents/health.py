"""Dati di salute e attività da Health Connect (telefono, smartwatch, il bracciale fatto in casa…).

L'app legge da Health Connect, solo con il permesso dell'utente e solo se ha acceso "Dati salute per Alfred",
e manda un riepilogo per giorno: passi, calorie attive, battito (a riposo, medio, minimo, massimo) e sonno
della notte che finisce quel giorno. Niente campioni grezzi: solo numeri del giorno.
Spegnendo l'interruttore l'app chiede di cancellare tutto (clear).

I riepiloghi finiscono nel quadro della giornata (quindi agli esperti) e nei segnali del Consigliere.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS health_daily (
  user_id TEXT NOT NULL, day TEXT NOT NULL, steps INTEGER, active_kcal INTEGER, resting_hr INTEGER, avg_hr INTEGER,
  min_hr INTEGER, max_hr INTEGER, sleep_min INTEGER, sleep_start TEXT, sleep_end TEXT, sources TEXT,
  updated INTEGER NOT NULL, PRIMARY KEY (user_id, day));
"""
FIELDS = {"steps": ("steps", 0, 100_000), "activeKcal": ("active_kcal", 0, 10_000),
          "restingHr": ("resting_hr", 25, 220), "avgHr": ("avg_hr", 25, 230), "minHr": ("min_hr", 25, 230),
          "maxHr": ("max_hr", 25, 240), "sleepMin": ("sleep_min", 0, 24 * 60)}
COLS = ("day", "steps", "active_kcal", "resting_hr", "avg_hr", "min_hr", "max_hr", "sleep_min", "sleep_start",
        "sleep_end", "sources")


def _num(v, lo, hi):
    try:
        x = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


class HealthData:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def save(self, uid: str, days: list[dict]) -> int:
        n = 0
        for d in days[:31]:
            try:
                day = date.fromisoformat(str(d.get("date"))[:10]).isoformat()
            except ValueError:
                continue
            vals = {col: _num(d.get(key), lo, hi) for key, (col, lo, hi) in FIELDS.items()}
            if all(v is None for v in vals.values()):
                continue
            srcs = ",".join(str(s)[:40] for s in (d.get("sources") or [])[:5]) or None
            await self.db.execute(
                "INSERT OR REPLACE INTO health_daily(user_id, day, steps, active_kcal, resting_hr, avg_hr, min_hr, "
                "max_hr, sleep_min, sleep_start, sleep_end, sources, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, day, vals["steps"], vals["active_kcal"], vals["resting_hr"], vals["avg_hr"], vals["min_hr"],
                 vals["max_hr"], vals["sleep_min"], str(d.get("sleepStart") or "")[:5] or None,
                 str(d.get("sleepEnd") or "")[:5] or None, srcs, int(time.time() * 1000)))
            n += 1
        await self.db.commit()
        return n

    async def clear(self, uid: str) -> None:
        await self.db.execute("DELETE FROM health_daily WHERE user_id=?", (uid,))
        await self.db.commit()

    async def recent(self, uid: str, today: date, days: int = 14) -> list[dict]:
        cur = await self.db.execute(
            f"SELECT {', '.join(COLS)} FROM health_daily WHERE user_id=? AND day>=? AND day<=? ORDER BY day",
            (uid, (today - timedelta(days=days - 1)).isoformat(), today.isoformat()))
        return [dict(zip(COLS, r)) for r in await cur.fetchall()]

    async def overview(self, uid: str, today: date) -> dict | None:
        """Oggi, ultima notte e medie dei 14 giorni prima (per confrontare con il solito)."""
        rows = await self.recent(uid, today, 15)
        if not rows:
            return None
        by_day = {r["day"]: r for r in rows}
        t = by_day.get(today.isoformat()) or {}
        past = [r for r in rows if r["day"] < today.isoformat()]

        def avg(key):
            v = [r[key] for r in past if r.get(key)]
            return round(sum(v) / len(v)) if len(v) >= 3 else None

        return {"steps_today": t.get("steps"), "active_kcal_today": t.get("active_kcal"),
                "sleep_min": t.get("sleep_min"), "sleep_start": t.get("sleep_start"), "sleep_end": t.get("sleep_end"),
                "resting_hr": t.get("resting_hr"),
                "avg_steps": avg("steps"), "avg_sleep_min": avg("sleep_min"), "avg_resting_hr": avg("resting_hr"),
                "days": len(rows)}


def health_text(h: dict) -> str:
    parts = []
    if h.get("sleep_min"):
        s = f"sonno stanotte {h['sleep_min'] // 60}h{h['sleep_min'] % 60:02d}"
        if h.get("sleep_start") and h.get("sleep_end"):
            s += f" ({h['sleep_start']}–{h['sleep_end']})"
        if h.get("avg_sleep_min"):
            s += f", di solito {h['avg_sleep_min'] // 60}h{h['avg_sleep_min'] % 60:02d}"
        parts.append(s)
    if h.get("steps_today") is not None:
        parts.append(f"passi oggi {h['steps_today']}" + (f" (media {h['avg_steps']})" if h.get("avg_steps") else ""))
    if h.get("resting_hr"):
        parts.append(f"battito a riposo {h['resting_hr']} bpm"
                     + (f" (di solito {h['avg_resting_hr']})" if h.get("avg_resting_hr") else ""))
    return "; ".join(parts)
