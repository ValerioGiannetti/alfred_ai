"""Database relazionale (SQLite) = fonte di verità: profilo, piani, eventi, dispositivi.

Qdrant contiene solo l'indice semantico dei ricordi e si può ricostruire; qui stanno i dati veri.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  user_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS plans (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, domain TEXT NOT NULL,
  status TEXT NOT NULL,                 -- proposed | active | rejected | archived
  source TEXT NOT NULL,                 -- PlanOut (formato agent)
  app TEXT NOT NULL,                    -- WeekPlan (formato app)
  created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS plans_user ON plans(user_id, domain, status);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, ts INTEGER NOT NULL,
  type TEXT NOT NULL, domain TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_user ON events(user_id, type, ts);
CREATE TABLE IF NOT EXISTS kv_cache (
  k TEXT PRIMARY KEY, data TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS user_settings (
  user_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS devices (
  token TEXT PRIMARY KEY, user_id TEXT NOT NULL, platform TEXT, timezone TEXT, app_version TEXT,
  updated INTEGER NOT NULL);
"""

# Campi del profilo che gli agent possono leggere e il learner aggiornare
PROFILE_FIELDS = {
    "name": "Nome", "sex": "Sesso", "age": "Età", "height_cm": "Altezza (cm)", "weight_kg": "Peso (kg)",
    "activity_level": "Attività quotidiana", "goal": "Obiettivo", "diet": "Regime alimentare",
    "allergies": "Allergie/intolleranze", "dislikes": "Cibi non graditi", "injuries": "Infortuni/limitazioni",
    "training_level": "Livello allenamento", "training_days": "Giorni di allenamento disponibili",
    "equipment": "Attrezzatura", "wake_time": "Sveglia", "city": "Città", "budget": "Budget abituale",
}
LIST_FIELDS = {"allergies", "dislikes", "injuries", "equipment", "training_days"}


def _now() -> int:
    return int(time.time() * 1000)


class Store:
    def __init__(self, path: str):
        self.path = path
        self.db: aiosqlite.Connection | None = None

    async def open(self) -> "Store":
        self.db = await aiosqlite.connect(self.path)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.executescript(SCHEMA)
        await self.db.commit()
        return self

    async def close(self) -> None:
        if self.db:
            await self.db.close()

    # ---------------- profilo ----------------
    async def profile(self, user_id: str) -> dict[str, Any]:
        cur = await self.db.execute("SELECT data FROM profiles WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return json.loads(row["data"]) if row else {}

    async def update_profile(self, user_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        prof = await self.profile(user_id)
        changed = False
        for k, v in patch.items():
            if k not in PROFILE_FIELDS or v in (None, "", []):
                continue
            if k in LIST_FIELDS:
                v = v if isinstance(v, list) else [v]
                merged = list(dict.fromkeys([*prof.get(k, []), *[str(x).strip() for x in v if str(x).strip()]]))
                if merged != prof.get(k):
                    prof[k], changed = merged, True
            elif prof.get(k) != v:
                prof[k], changed = v, True
        if changed:
            await self.db.execute(
                "INSERT INTO profiles(user_id,data,updated) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
                (user_id, json.dumps(prof, ensure_ascii=False), _now()))
            await self.db.commit()
        return prof

    async def remove_profile_values(self, user_id: str, field: str, values: list[str] | None = None) -> None:
        prof = await self.profile(user_id)
        if field not in prof:
            return
        if values and isinstance(prof[field], list):
            low = {v.lower() for v in values}
            prof[field] = [x for x in prof[field] if x.lower() not in low]
        else:
            prof.pop(field)
        await self.db.execute("UPDATE profiles SET data=?, updated=? WHERE user_id=?",
                              (json.dumps(prof, ensure_ascii=False), _now(), user_id))
        await self.db.commit()

    # ---------------- piani ----------------
    async def save_plan(self, user_id: str, domain: str, plan_id: str, status: str, source: dict, app: dict) -> None:
        now = _now()
        await self.db.execute(
            "INSERT INTO plans(id,user_id,domain,status,source,app,created,updated) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, source=excluded.source, app=excluded.app, "
            "updated=excluded.updated",
            (plan_id, user_id, domain, status, json.dumps(source, ensure_ascii=False),
             json.dumps(app, ensure_ascii=False), now, now))
        if status == "proposed":  # una sola proposta aperta per dominio
            await self.db.execute(
                "UPDATE plans SET status='archived', updated=? WHERE user_id=? AND domain=? AND status='proposed' AND id<>?",
                (now, user_id, domain, plan_id))
        await self.db.commit()

    async def plan(self, user_id: str, plan_id: str) -> dict | None:
        cur = await self.db.execute("SELECT * FROM plans WHERE id=? AND user_id=?", (plan_id, user_id))
        row = await cur.fetchone()
        return _plan_row(row)

    async def current_plan(self, user_id: str, domain: str, status: str) -> dict | None:
        cur = await self.db.execute(
            "SELECT * FROM plans WHERE user_id=? AND domain=? AND status=? ORDER BY updated DESC LIMIT 1",
            (user_id, domain, status))
        return _plan_row(await cur.fetchone())

    async def set_plan_status(self, user_id: str, plan_id: str, status: str) -> dict | None:
        plan = await self.plan(user_id, plan_id)
        if plan is None:
            return None
        now = _now()
        if status == "active":  # il vecchio programma attivo va in archivio
            await self.db.execute(
                "UPDATE plans SET status='archived', updated=? WHERE user_id=? AND domain=? AND status='active' AND id<>?",
                (now, user_id, plan["domain"], plan_id))
        plan["app"]["status"] = "active" if status == "active" else plan["app"].get("status", "proposed")
        await self.db.execute("UPDATE plans SET status=?, app=?, updated=? WHERE id=?",
                              (status, json.dumps(plan["app"], ensure_ascii=False), now, plan_id))
        await self.db.commit()
        plan["status"] = status
        return plan

    # ---------------- eventi ----------------
    async def log_event(self, user_id: str, type_: str, data: dict, domain: str | None = None,
                        ts: int | None = None) -> None:
        await self.db.execute("INSERT INTO events(user_id,ts,type,domain,data) VALUES(?,?,?,?,?)",
                              (user_id, ts or _now(), type_, domain, json.dumps(data, ensure_ascii=False)))
        await self.db.commit()

    async def events(self, user_id: str, type_: str, since_ms: int) -> list[dict]:
        cur = await self.db.execute(
            "SELECT ts, domain, data FROM events WHERE user_id=? AND type=? AND ts>=? ORDER BY ts", (user_id, type_, since_ms))
        return [{"ts": r["ts"], "domain": r["domain"], **json.loads(r["data"])} for r in await cur.fetchall()]

    async def habit_patterns(self, user_id: str, tz: str, today: date | None = None):
        """Abitudini dettagliate (habits.analyze) sulle ultime 4 settimane."""
        from .habits import WINDOW_DAYS, analyze
        z = ZoneInfo(tz)
        today = today or datetime.now(z).date()
        since = int((datetime.combine(today, datetime.min.time(), z) - timedelta(days=WINDOW_DAYS + 1)).timestamp() * 1000)
        plans = {}
        for domain in ("nutrition", "training"):
            plan = await self.current_plan(user_id, domain, "active")
            plans[domain] = plan["app"] if plan else None
        return analyze(plans, await self.events(user_id, "plan.progress", since),
                       await self.events(user_id, "meal.log", since), today, tz)

    async def habits_summary(self, user_id: str, days: int = 14, tz: str = "Europe/Rome") -> str:
        """Abitudini calcolate (numeri, non LLM): aderenza ai piani, orari reali, pasti, allenamenti."""
        from .habits import patterns_text
        since = int((datetime.now() - timedelta(days=days)).timestamp() * 1000)
        lines = patterns_text(await self.habit_patterns(user_id, tz))
        meals = await self.events(user_id, "meal.log", since)
        if meals:
            per_day: dict[str, int] = {}
            for m in meals:
                per_day[m.get("date", "")] = per_day.get(m.get("date", ""), 0) + int(m.get("kcal") or 0)
            avg = round(sum(per_day.values()) / len(per_day))
            lines.append(f"Pasti fotografati/registrati: {len(meals)} in {len(per_day)} giorni, media {avg} kcal/giorno registrate")
        workouts = await self.events(user_id, "workout.session", since)
        if workouts:
            kcal = sum(int(w.get("kcal") or 0) for w in workouts)
            lines.append(f"Sessioni con il coach: {len(workouts)} ({kcal} kcal stimate)")
        rejected = await self.events(user_id, "plan.rejected", since)
        if rejected:
            lines.append(f"Programmi rifiutati di recente: {len(rejected)}")
        return "\n".join(lines)

    # ---------------- dispositivi ----------------
    async def register_device(self, user_id: str, token: str, platform: str | None, tz: str | None,
                              app_version: str | None) -> None:
        await self.db.execute(
            "INSERT INTO devices(token,user_id,platform,timezone,app_version,updated) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(token) DO UPDATE SET user_id=excluded.user_id, platform=excluded.platform, "
            "timezone=excluded.timezone, app_version=excluded.app_version, updated=excluded.updated",
            (token, user_id, platform, tz, app_version, _now()))
        await self.db.commit()

    async def remove_device(self, token: str) -> None:
        await self.db.execute("DELETE FROM devices WHERE token=?", (token,))
        await self.db.commit()

    async def timezone(self, user_id: str, default: str) -> str:
        """Fuso orario dell'ultimo telefono registrato dall'utente."""
        cur = await self.db.execute(
            "SELECT timezone FROM devices WHERE user_id=? AND timezone IS NOT NULL ORDER BY updated DESC LIMIT 1",
            (user_id,))
        row = await cur.fetchone()
        return row["timezone"] if row and row["timezone"] else default

    # ---------------- cache (ricette…) ----------------
    async def cache_get(self, key: str, max_age_ms: int) -> dict | None:
        cur = await self.db.execute("SELECT data, updated FROM kv_cache WHERE k=?", (key,))
        row = await cur.fetchone()
        if row and _now() - row["updated"] < max_age_ms:
            return json.loads(row["data"])
        return None

    async def cache_set(self, key: str, data: dict) -> None:
        await self.db.execute("INSERT OR REPLACE INTO kv_cache(k,data,updated) VALUES(?,?,?)",
                              (key, json.dumps(data, ensure_ascii=False), _now()))
        await self.db.commit()

    # ---------------- impostazioni (briefing…) ----------------
    async def settings(self, user_id: str) -> dict[str, Any]:
        cur = await self.db.execute("SELECT data FROM user_settings WHERE user_id=?", (user_id,))
        row = await cur.fetchone()
        return json.loads(row["data"]) if row else {}

    async def update_settings(self, user_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        data = {**await self.settings(user_id), **patch}
        await self.db.execute(
            "INSERT INTO user_settings(user_id,data,updated) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
            (user_id, json.dumps(data, ensure_ascii=False), _now()))
        await self.db.commit()
        return data

    async def all_settings(self) -> dict[str, dict[str, Any]]:
        cur = await self.db.execute("SELECT user_id, data FROM user_settings")
        return {r["user_id"]: json.loads(r["data"]) for r in await cur.fetchall()}

    async def user_ids(self) -> list[str]:
        """Utenti con un telefono registrato o delle impostazioni salvate."""
        cur = await self.db.execute("SELECT user_id FROM devices UNION SELECT user_id FROM user_settings")
        return [r[0] for r in await cur.fetchall()]

    async def devices(self, user_id: str) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM devices WHERE user_id=?", (user_id,))
        return [dict(r) for r in await cur.fetchall()]

    async def forget_user(self, user_id: str) -> None:
        """Diritto alla cancellazione: elimina tutto ciò che riguarda l'utente (Qdrant a parte)."""
        for table in ("profiles", "plans", "events", "devices", "user_settings", "google_tokens"):
            try:
                await self.db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
            except aiosqlite.OperationalError:  # tabella non ancora creata
                pass
        await self.db.commit()


def _plan_row(row) -> dict | None:
    if row is None:
        return None
    return {"id": row["id"], "domain": row["domain"], "status": row["status"],
            "source": json.loads(row["source"]), "app": json.loads(row["app"]), "updated": row["updated"]}


def profile_text(profile: dict[str, Any]) -> str:
    lines = []
    for k, label in PROFILE_FIELDS.items():
        v = profile.get(k)
        if v in (None, "", []):
            continue
        lines.append(f"- {label}: {', '.join(map(str, v)) if isinstance(v, list) else v}")
    from .bmi import compute, text   # calcolato, mai salvato: cambia da solo con peso e altezza
    if b := text(compute(profile.get("weight_kg"), profile.get("height_cm"), profile.get("age"))):
        lines.append(f"- {b}")
    return "\n".join(lines) or "- (nessun dato ancora: chiedi solo ciò che serve)"
