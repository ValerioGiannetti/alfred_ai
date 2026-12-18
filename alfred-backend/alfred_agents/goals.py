"""Obiettivi lunghi: Alfred segue una cosa per giorni o settimane, un passo alla volta, e ti aggiorna.

"Segui la pratica del rimborso", "organizza le vacanze di agosto", "trovami un'auto usata entro marzo".

Come funziona
1. Alfred propone l'obiettivo con `goal_create`: titolo, risultato atteso, scadenza e un PIANO A PASSI (ognuno con
   l'esperto che lo fa, cosa deve fare e quando). Arriva una card: l'obiettivo parte solo se la confermi.
   Il piano si corregge a voce («sposta il passo 2 a lunedì», «aggiungi un passo») con `goal_step_edit` e
   `goal_step_add`.
2. Il motore (`GoalRunner`, ogni 5 minuti) fa partire i passi arrivati alla loro data: l'esperto lavora in
   background con i suoi strumenti, sapendo dell'obiettivo (titolo, risultato atteso, diario degli ultimi passi).
   Email, prenotazioni, eventi restano card da confermare (o azioni che hai autorizzato «anche dalle regole»).
3. Un passo può METTERSI IN ATTESA (`goal_wait`): di una data («ricontrolla il 15 marzo») o di un'email
   («aspetto la risposta dell'ufficio rimborsi»: si sblocca quando arriva una mail da quel mittente o con quella
   parola nell'oggetto). Se l'attesa scade senza novità, il passo riparte per sollecitare o chiederti cosa fare.
4. Finito un passo, il risultato va nel DIARIO dell'obiettivo e in chat (con push se l'app è chiusa); il passo
   successivo parte alla sua data. Quando l'esperto dice che l'obiettivo è raggiunto (`goal_complete`) o finiscono
   i passi, ricevi il resoconto finale.
5. Limiti: al massimo MAX_ACTIVE obiettivi attivi per persona e MAX_RUNS_PER_DAY passi al giorno per obiettivo;
   un passo che fallisce si riprova il giorno dopo, al secondo errore l'obiettivo va in pausa e te lo dico.
   Scadenza superata → te lo dico una volta e chiedo se continuare.

Nell'app: sezione Obiettivi (avanzamento, diario, pausa, riprendi, chiudi). Nel briefing del mattino: una riga
per obiettivo attivo. Spiegazione completa in docs/OBIETTIVI.md.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

MAX_ACTIVE = 5
MAX_RUNS_PER_DAY = 3
MAX_STEPS = 12
MAX_FAILURES = 2
DEFAULT_WAIT_DAYS = 7
DAY_S = 86400
MAX_REPEAT_DAYS = 60
HISTORY_CHARS = 6000          # risultati delle volte precedenti di un passo che si ripete
NOTHING_NEW = re.compile(r"^\W*niente di nuovo\b", re.I)
WEB_EXPERTS = "viaggi, finanze, pratiche, concierge, casa, spesa, istruzione, business"

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, title TEXT NOT NULL, outcome TEXT NOT NULL,
  deadline TEXT, status TEXT NOT NULL DEFAULT 'active', created INTEGER NOT NULL, updated INTEGER NOT NULL,
  runs_day TEXT, runs INTEGER NOT NULL DEFAULT 0, deadline_warned INTEGER NOT NULL DEFAULT 0, result TEXT);
CREATE TABLE IF NOT EXISTS goal_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, idx INTEGER NOT NULL, title TEXT NOT NULL,
  expert TEXT NOT NULL, instruction TEXT NOT NULL, due INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'todo',
  wait_kind TEXT, wait_value TEXT, wait_until INTEGER, failures INTEGER NOT NULL DEFAULT 0, result TEXT,
  done INTEGER);
CREATE TABLE IF NOT EXISTS goal_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL,
  text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS goal_steps_goal ON goal_steps(goal_id, idx);
CREATE INDEX IF NOT EXISTS goal_log_goal ON goal_log(goal_id, id);
"""

ACTIVE = ("active", "waiting")


def parse_when(when: str | None, tz: ZoneInfo, now: float) -> int:
    """'2026-03-15', '2026-03-15 09:00', '+3' (giorni), 'oggi', 'domani', vuoto = adesso → timestamp in secondi."""
    w = (when or "").strip().lower()
    base = datetime.fromtimestamp(now, tz)
    if not w or w in ("ora", "adesso", "subito", "oggi"):
        return int(now)
    if w == "domani":
        return int((base + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).timestamp())
    if m := re.fullmatch(r"\+?\s*(\d{1,3})\s*(g|giorni|giorno|d)?", w):
        return int((base + timedelta(days=int(m.group(1)))).replace(hour=9, minute=0, second=0,
                                                                     microsecond=0).timestamp())
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(w, fmt)
            if fmt == "%Y-%m-%d":
                d = d.replace(hour=9)
            return int(d.replace(tzinfo=tz).timestamp())
        except ValueError:
            continue
    raise ValueError(f"data non valida: {when!r} (usa AAAA-MM-GG, +N giorni, oggi, domani)")


def next_repeat(g: dict, step: dict, now: int, tz: ZoneInfo) -> int | None:
    """Prossima data di un passo che si ripete, o None se deve chiudersi: dopo la scadenza dell'obiettivo, o se il
    passo seguente del piano è già arrivato alla sua data (il piano va avanti)."""
    days = step.get("repeatDays")
    if not days:
        return None
    nxt = now + int(days) * DAY_S
    if g.get("deadline"):
        try:
            end = datetime.strptime(g["deadline"], "%Y-%m-%d").replace(tzinfo=tz) + timedelta(days=1)
        except ValueError:
            end = None
        if end is not None and nxt >= end.timestamp():
            return None
    later = [s for s in g.get("steps", []) if s["idx"] > step["idx"] and s["status"] in ("todo", "waiting")]
    if later and later[0]["due"] <= nxt:
        return None
    return nxt


class GoalStore:
    def __init__(self, db, clock: Callable[[], float] = time.time):
        self.db, self.clock = db, clock

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        # passi che si ripetono (ricerche periodiche): colonne aggiunte dopo, per i database già esistenti
        cur = await self.db.execute("PRAGMA table_info(goal_steps)")
        cols = {r[1] for r in await cur.fetchall()}
        if "repeat_days" not in cols:
            await self.db.execute("ALTER TABLE goal_steps ADD COLUMN repeat_days INTEGER")
        if "history" not in cols:
            await self.db.execute("ALTER TABLE goal_steps ADD COLUMN history TEXT")
        # un passo rimasto "in corso" per un riavvio del server riparte
        await self.db.execute("UPDATE goal_steps SET status='todo' WHERE status='running'")
        await self.db.commit()

    # ---------------------------------------------------------------- scrittura
    async def create(self, uid: str, title: str, outcome: str, deadline: str | None, steps: list[dict]) -> int:
        now = int(self.clock())
        cur = await self.db.execute(
            "INSERT INTO goals(user_id,title,outcome,deadline,status,created,updated) VALUES(?,?,?,?,?,?,?)",
            (uid, title[:120], outcome[:500], deadline, "active", now, now))
        gid = cur.lastrowid
        for i, s in enumerate(steps[:MAX_STEPS]):
            await self.db.execute(
                "INSERT INTO goal_steps(goal_id,idx,title,expert,instruction,due,repeat_days) VALUES(?,?,?,?,?,?,?)",
                (gid, i, s["title"][:120], s["expert"], s["instruction"][:1000], int(s["due"]),
                 s.get("repeat_days")))
        await self._log(gid, "piano", f"Obiettivo creato con {min(len(steps), MAX_STEPS)} passi")
        await self.db.commit()
        return gid

    async def _log(self, gid: int, kind: str, text: str) -> None:
        await self.db.execute("INSERT INTO goal_log(goal_id,ts,kind,text) VALUES(?,?,?,?)",
                              (gid, int(self.clock()), kind, text[:2000]))

    async def log(self, gid: int, kind: str, text: str) -> None:
        await self._log(gid, kind, text)
        await self.db.commit()

    async def set_status(self, uid: str, gid: int, status: str, note: str | None = None) -> bool:
        cur = await self.db.execute("UPDATE goals SET status=?, updated=? WHERE id=? AND user_id=?",
                                    (status, int(self.clock()), gid, uid))
        if cur.rowcount and note:
            await self._log(gid, "stato", note)
        await self.db.commit()
        return bool(cur.rowcount)

    async def complete(self, gid: int, result: str) -> None:
        await self.db.execute("UPDATE goals SET status='done', result=?, updated=? WHERE id=?",
                              (result[:2000], int(self.clock()), gid))
        await self.db.execute("UPDATE goal_steps SET status='skipped' WHERE goal_id=? AND status IN ('todo','waiting')",
                              (gid,))
        await self._log(gid, "fatto", result)
        await self.db.commit()

    async def step_update(self, uid: str, gid: int, idx: int, **fields) -> bool:
        if not await self.get(uid, gid):
            return False
        allowed = {k: v for k, v in fields.items() if k in ("title", "expert", "instruction", "due", "status",
                                                             "repeat_days")
                   and v is not None}
        if not allowed:
            return False
        sets = ", ".join(f"{k}=?" for k in allowed)
        cur = await self.db.execute(f"UPDATE goal_steps SET {sets} WHERE goal_id=? AND idx=?",
                                    (*allowed.values(), gid, idx))
        if cur.rowcount:
            await self._log(gid, "piano", f"Passo {idx + 1} modificato: " + ", ".join(allowed))
        await self.db.commit()
        return bool(cur.rowcount)

    async def step_add(self, uid: str, gid: int, title: str, expert: str, instruction: str, due: int,
                       after: int | None = None, repeat_days: int | None = None) -> int | None:
        g = await self.get(uid, gid)
        if not g or len(g["steps"]) >= MAX_STEPS:
            return None
        idx = len(g["steps"]) if after is None else max(0, min(after + 1, len(g["steps"])))
        await self.db.execute("UPDATE goal_steps SET idx=idx+1 WHERE goal_id=? AND idx>=?", (gid, idx))
        await self.db.execute(
            "INSERT INTO goal_steps(goal_id,idx,title,expert,instruction,due,repeat_days) VALUES(?,?,?,?,?,?,?)",
            (gid, idx, title[:120], expert, instruction[:1000], due, repeat_days))
        if g["status"] == "done":
            await self.db.execute("UPDATE goals SET status='active' WHERE id=?", (gid,))
        await self._log(gid, "piano", f"Aggiunto il passo {idx + 1}: {title}")
        await self.db.commit()
        return idx

    async def step_wait(self, step_id: int, kind: str, value: str, until: int) -> None:
        await self.db.execute("UPDATE goal_steps SET status='waiting', wait_kind=?, wait_value=?, wait_until=? "
                              "WHERE id=?", (kind, value[:200], until, step_id))
        await self.db.commit()

    async def repeat(self, step_id: int, due: int, result: str, day: str) -> None:
        """Passo che si ripete: torna da fare alla prossima data e tiene i risultati delle volte precedenti."""
        cur = await self.db.execute("SELECT history FROM goal_steps WHERE id=?", (step_id,))
        row = await cur.fetchone()
        hist = ((row[0] if row and row[0] else "") + f"\n[{day}] {result[:900]}").strip()
        hist = hist[-HISTORY_CHARS:]
        await self.db.execute("UPDATE goal_steps SET status='todo', due=?, result=?, history=?, done=?, "
                              "wait_kind=NULL, failures=0 WHERE id=?",
                              (due, result[:3000], hist, int(self.clock()), step_id))
        await self.db.commit()

    async def step_finish(self, step_id: int, status: str, result: str) -> None:
        await self.db.execute("UPDATE goal_steps SET status=?, result=?, done=?, wait_kind=NULL WHERE id=?",
                              (status, result[:3000], int(self.clock()), step_id))
        await self.db.commit()

    async def step_failed(self, step_id: int) -> int:
        await self.db.execute("UPDATE goal_steps SET failures=failures+1, due=?, status='todo' WHERE id=?",
                              (int(self.clock()) + DAY_S, step_id))
        await self.db.commit()
        cur = await self.db.execute("SELECT failures FROM goal_steps WHERE id=?", (step_id,))
        return (await cur.fetchone())[0]

    async def count_run(self, gid: int, today: str) -> int:
        cur = await self.db.execute("SELECT runs_day, runs FROM goals WHERE id=?", (gid,))
        day, runs = await cur.fetchone()
        runs = runs + 1 if day == today else 1
        await self.db.execute("UPDATE goals SET runs_day=?, runs=? WHERE id=?", (today, runs, gid))
        await self.db.commit()
        return runs

    async def runs_today(self, gid: int, today: str) -> int:
        cur = await self.db.execute("SELECT runs_day, runs FROM goals WHERE id=?", (gid,))
        day, runs = await cur.fetchone()
        return runs if day == today else 0

    async def mark_deadline_warned(self, gid: int) -> None:
        await self.db.execute("UPDATE goals SET deadline_warned=1 WHERE id=?", (gid,))
        await self.db.commit()

    # ---------------------------------------------------------------- lettura
    async def active_count(self, uid: str) -> int:
        cur = await self.db.execute("SELECT count(*) FROM goals WHERE user_id=? AND status IN ('active','waiting',"
                                    "'paused')", (uid,))
        return (await cur.fetchone())[0]

    async def get(self, uid: str | None, gid: int, log_limit: int = 30) -> dict | None:
        q = "SELECT id,user_id,title,outcome,deadline,status,created,updated,result,deadline_warned FROM goals " \
            "WHERE id=?" + (" AND user_id=?" if uid else "")
        cur = await self.db.execute(q, (gid, uid) if uid else (gid,))
        r = await cur.fetchone()
        if not r:
            return None
        g = {"id": r[0], "userId": r[1], "title": r[2], "outcome": r[3], "deadline": r[4], "status": r[5],
             "created": r[6], "updated": r[7], "result": r[8], "deadlineWarned": bool(r[9])}
        cur = await self.db.execute(
            "SELECT id,idx,title,expert,instruction,due,status,wait_kind,wait_value,wait_until,failures,result,done,"
            "repeat_days,history FROM goal_steps WHERE goal_id=? ORDER BY idx", (gid,))
        g["steps"] = [{"id": s[0], "idx": s[1], "title": s[2], "expert": s[3], "instruction": s[4], "due": s[5],
                       "status": s[6], "waitKind": s[7], "waitValue": s[8], "waitUntil": s[9], "failures": s[10],
                       "result": s[11], "done": s[12], "repeatDays": s[13], "history": s[14]}
                      for s in await cur.fetchall()]
        cur = await self.db.execute("SELECT ts,kind,text FROM goal_log WHERE goal_id=? ORDER BY id DESC LIMIT ?",
                                    (gid, log_limit))
        g["log"] = [{"ts": x[0], "kind": x[1], "text": x[2]} for x in await cur.fetchall()]
        done = sum(1 for s in g["steps"] if s["status"] in ("done", "skipped"))
        g["progress"] = round(100 * done / len(g["steps"])) if g["steps"] else (100 if g["status"] == "done" else 0)
        g["next"] = next((s for s in g["steps"] if s["status"] in ("todo", "waiting", "running")), None)
        return g

    async def list(self, uid: str, include_closed: bool = True) -> list[dict]:
        q = "SELECT id FROM goals WHERE user_id=?" + ("" if include_closed else
                                                      " AND status IN ('active','waiting','paused')")
        cur = await self.db.execute(q + " ORDER BY status IN ('done','cancelled'), updated DESC LIMIT 30", (uid,))
        return [g for (gid,) in await cur.fetchall() if (g := await self.get(uid, gid, log_limit=8))]

    async def due_steps(self, now: int) -> list[tuple[str, int, dict]]:
        """(utente, obiettivo, passo) pronti: il primo passo non finito di ogni obiettivo attivo, se è arrivata la
        sua data o se la sua attesa è scaduta."""
        cur = await self.db.execute("SELECT id, user_id FROM goals WHERE status IN ('active','waiting')")
        out = []
        for gid, uid in await cur.fetchall():
            g = await self.get(uid, gid, log_limit=0)
            nxt = g and g["next"]
            if not nxt or nxt["status"] == "running":
                continue
            if nxt["status"] == "todo" and nxt["due"] <= now:
                out.append((uid, gid, nxt))
            elif nxt["status"] == "waiting" and nxt["waitUntil"] and nxt["waitUntil"] <= now:
                out.append((uid, gid, nxt))
        return out

    async def waiting_for_email(self, uid: str) -> list[tuple[int, dict]]:
        cur = await self.db.execute(
            "SELECT s.goal_id, s.id, s.wait_value FROM goal_steps s JOIN goals g ON g.id=s.goal_id "
            "WHERE g.user_id=? AND g.status IN ('active','waiting') AND s.status='waiting' AND s.wait_kind='email'",
            (uid,))
        return [(r[0], {"id": r[1], "waitValue": r[2]}) for r in await cur.fetchall()]

    async def wake(self, step_id: int, note: str) -> None:
        await self.db.execute("UPDATE goal_steps SET status='todo', due=?, wait_kind=NULL, "
                              "instruction=instruction || ? WHERE id=?",
                              (int(self.clock()), f"\n[Novità: {note[:300]}]", step_id))
        await self.db.commit()

    async def deadlines_passed(self, today: str) -> list[dict]:
        cur = await self.db.execute("SELECT id, user_id FROM goals WHERE status IN ('active','waiting') AND "
                                    "deadline IS NOT NULL AND deadline < ? AND deadline_warned=0", (today,))
        return [g for gid, uid in await cur.fetchall() if (g := await self.get(uid, gid, log_limit=0))]


def goal_brief(g: dict, tz: ZoneInfo) -> str:
    """Una riga per briefing e contesto: titolo, avanzamento, prossimo passo."""
    nxt = g.get("next")
    when = ""
    if nxt:
        if nxt["status"] == "waiting":
            when = f"in attesa ({'email: ' + nxt['waitValue'] if nxt['waitKind'] == 'email' else 'fino al ' + datetime.fromtimestamp(nxt['waitUntil'], tz).strftime('%d/%m')})"
        else:
            when = "il " + datetime.fromtimestamp(nxt["due"], tz).strftime("%d/%m")
    return (f"«{g['title']}» {g['progress']}%" + (f", scadenza {g['deadline']}" if g.get("deadline") else "")
            + (f" — prossimo: {nxt['title']} {when}" if nxt else "") + (" [IN PAUSA]" if g["status"] == "paused" else ""))


# ============================================================================ motore
class GoalRunner:
    """Ogni `interval_s` fa partire i passi pronti (uno alla volta per obiettivo), con i limiti giornalieri."""

    def __init__(self, store: GoalStore, run_step: Callable[[str, dict, dict], Awaitable[dict]],
                 notify: Callable[[str, str, str], Awaitable[None]], tz: str = "Europe/Rome",
                 interval_s: float = 300, clock: Callable[[], float] = time.time):
        self.store, self.run_step, self.notify = store, run_step, notify
        self.tz, self.interval_s, self.clock = ZoneInfo(tz), interval_s, clock
        self._task: asyncio.Task | None = None
        self._busy: set[int] = set()

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        await asyncio.sleep(90)
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Obiettivi: giro non riuscito")
            await asyncio.sleep(self.interval_s)

    async def tick(self) -> list[int]:
        now = int(self.clock())
        today = datetime.fromtimestamp(now, self.tz).date().isoformat()
        for g in await self.store.deadlines_passed(today):
            await self.store.mark_deadline_warned(g["id"])
            await self.store.log(g["id"], "scadenza", "Scadenza superata")
            await self.notify(g["userId"], f"🎯 {g['title']}: scadenza superata",
                              f"La scadenza era il {g['deadline']} e l'obiettivo è al {g['progress']}%. "
                              "Vuole che continui, che sposti la scadenza o che lo chiuda?")
        started = []
        for uid, gid, step in await self.store.due_steps(now):
            if gid in self._busy:
                continue
            if await self.store.runs_today(gid, today) >= MAX_RUNS_PER_DAY:
                continue
            self._busy.add(gid)
            started.append(gid)
            try:
                await self.store.count_run(gid, today)
                await self._run(uid, gid, step)
            finally:
                self._busy.discard(gid)
        return started

    async def _run(self, uid: str, gid: int, step: dict) -> None:
        g = await self.store.get(uid, gid)
        if g is None or g["status"] not in ACTIVE:
            return
        expired_wait = step["status"] == "waiting"
        await self.store.step_finish(step["id"], "running", "")
        await self.store.log(gid, "passo", f"Parte il passo {step['idx'] + 1}: {step['title']}"
                             + (" (attesa scaduta senza novità)" if expired_wait else ""))
        try:
            res = await self.run_step(uid, g, {**step, "expiredWait": expired_wait})
        except Exception as e:  # noqa: BLE001
            log.exception("Obiettivo %s, passo %s fallito", gid, step["idx"])
            res = {"error": type(e).__name__, "message": ""}
        state = res.get("goal_state") or {}
        if res.get("error"):
            fails = await self.store.step_failed(step["id"])
            await self.store.log(gid, "errore", f"Passo {step['idx'] + 1} non riuscito ({res['error']})")
            if fails >= MAX_FAILURES:
                await self.store.set_status(uid, gid, "paused", "Messo in pausa dopo due errori")
                await self.notify(uid, f"🎯 {g['title']}: in pausa",
                                  f"Il passo «{step['title']}» non è riuscito due volte: ho messo l'obiettivo in "
                                  "pausa. Lo riprendo quando me lo dice.")
            return
        msg = (res.get("message") or "").strip()
        if state.get("complete") is not None:
            await self.store.step_finish(step["id"], "done", msg)
            await self.store.complete(gid, state["complete"] or msg)
            await self.notify(uid, f"🎯 Obiettivo raggiunto: {g['title']}", (state["complete"] or msg)[:300])
            return
        if state.get("wait"):
            w = state["wait"]
            await self.store.step_wait(step["id"], w["kind"], w["value"], w["until"])
            await self.store.log(gid, "attesa", f"Passo {step['idx'] + 1} in attesa: "
                                 + (f"email da/su «{w['value']}»" if w["kind"] == "email" else "fino a una data")
                                 + (f". {msg[:300]}" if msg else ""))
            return
        nxt_due = next_repeat(g, step, now=int(self.clock()), tz=self.tz)
        if nxt_due is not None:
            day = datetime.fromtimestamp(int(self.clock()), self.tz).strftime("%d/%m")
            await self.store.repeat(step["id"], nxt_due, msg, day)
            when = datetime.fromtimestamp(nxt_due, self.tz).strftime("%d/%m")
            quiet = bool(NOTHING_NEW.match(msg))
            await self.store.log(gid, "passo", f"Passo {step['idx'] + 1} fatto"
                                 + (" (niente di nuovo)" if quiet else f": {msg[:600]}") + f". Lo rifaccio il {when}")
            return
        await self.store.step_finish(step["id"], "done", msg)
        await self.store.log(gid, "passo", f"Passo {step['idx'] + 1} fatto: {msg[:600]}")
        g = await self.store.get(uid, gid)
        if g and g["next"] is None:
            await self.store.complete(gid, "Tutti i passi del piano sono stati fatti. " + msg[:600])
            await self.notify(uid, f"🎯 Piano completato: {g['title']}",
                              "Ho fatto tutti i passi del piano. Il resoconto è nella sezione Obiettivi.")

    async def on_email(self, uid: str, data: dict) -> int:
        """Una mail nuova sblocca i passi in attesa di quel mittente (o di quella parola nell'oggetto)."""
        sender = f"{data.get('from', '')} {data.get('name', '')}".lower()
        subject = str(data.get("subject", "")).lower()
        woke = 0
        for gid, step in await self.store.waiting_for_email(uid):
            key = (step["waitValue"] or "").lower().strip()
            if key and (key in sender or key in subject):
                await self.store.wake(step["id"], f"è arrivata un'email da {data.get('from', '?')} con oggetto "
                                                  f"«{data.get('subject', '')}»")
                await self.store.log(gid, "email", f"Arrivata la risposta attesa: «{data.get('subject', '')}»")
                woke += 1
        return woke


# ============================================================================ strumenti
_store: GoalStore | None = None
_experts: dict[str, str] = {}
_tz_default = "Europe/Rome"
# esito dei passi in corso: id del passo → {"wait": {...}} | {"complete": "…"}
_step_state: dict[int, dict] = {}


def configure(store: GoalStore | None, experts: dict[str, str] | None = None, tz: str = "Europe/Rome") -> None:
    global _store, _experts, _tz_default
    _store, _experts, _tz_default = store, dict(experts or {}), tz


def _turn():
    from .tools import _turn as t
    return t()


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(_turn().tz or _tz_default)
    except Exception:  # noqa: BLE001
        return ZoneInfo(_tz_default)


def _expert(name: str) -> str | None:
    """Nome dell'esperto da nome, etichetta o alias ("Viaggi", "posta", "dieta")."""
    from .brain import ALIASES
    key = (name or "").strip().lower().replace("-", "_")
    if key in _experts:
        return key
    for n, label in _experts.items():
        if label.lower() == key or label.lower().replace(" ", "_") == key:
            return n
    alias = ALIASES.get(key) or ALIASES.get(key.replace("_", " "))
    return alias if alias in _experts else None


class StepIn(BaseModel):
    titolo: str = Field(description="Cosa si fa in questo passo, in poche parole")
    esperto: str = Field(description="Esperto che lo fa (es. viaggi, comunicazioni, pratiche, finanze, agenda)")
    istruzione: str = Field(description="Istruzione operativa completa per l'esperto, con i dettagli necessari")
    quando: str = Field(default="oggi", description="Quando farlo: AAAA-MM-GG, +N (giorni da oggi), oggi, domani")
    ogni_giorni: int | None = Field(default=None, ge=1, le=MAX_REPEAT_DAYS,
                                    description="Per i passi da RIFARE (es. ricontrollare annunci o prezzi): ogni "
                                                "quanti giorni. Si ripete fino alla scadenza o fino al passo dopo")


class GoalCreateIn(BaseModel):
    titolo: str = Field(description="Titolo breve dell'obiettivo")
    risultato: str = Field(description="Il risultato atteso, concreto (quando si può dire 'fatto')")
    passi: list[StepIn] = Field(description="Il piano: da 2 a 12 passi in ordine, ognuno con esperto e data")
    scadenza: str | None = Field(default=None, description="Data entro cui raggiungerlo, AAAA-MM-GG (facoltativa)")


@tool(args_schema=GoalCreateIn)
async def goal_create(titolo: str, risultato: str, passi: list, scadenza: str | None = None) -> str:
    """Propone un OBIETTIVO LUNGO che Alfred segue per giorni o settimane, un passo alla volta in background
    (es. "segui la pratica del rimborso", "organizza le vacanze di agosto", "trovami un'auto usata entro marzo").
    NON per un promemoria singolo (usa i promemoria) né per una reazione a un evento (usa le regole quando/allora).
    L'utente conferma con una card; poi i passi partono da soli alla loro data.
    Ricerche sul web (annunci, prezzi, offerte, disponibilità, regole) solo con esperti che hanno la ricerca web:
    viaggi, finanze, pratiche, concierge, casa, spesa, istruzione, business. Una ricerca da ripetere (es. annunci di auto fino a marzo) è UN passo con ogni_giorni,
    seguito dal passo che decide o propone."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    t = _turn()
    if await _store.active_count(t.user_id) >= MAX_ACTIVE:
        return f"Ci sono già {MAX_ACTIVE} obiettivi aperti: chiedi all'utente di chiuderne uno prima."
    tz, now = _tz(), time.time()
    steps, errors = [], []
    for i, p in enumerate(passi[:MAX_STEPS]):
        p = p if isinstance(p, dict) else p.model_dump()
        ex = _expert(p.get("esperto", ""))
        if ex is None:
            errors.append(f"passo {i + 1}: esperto «{p.get('esperto')}» sconosciuto")
            continue
        try:
            due = parse_when(p.get("quando"), tz, now)
        except ValueError as e:
            errors.append(f"passo {i + 1}: {e}")
            continue
        steps.append({"title": p["titolo"], "expert": ex, "instruction": p["istruzione"], "due": due,
                      "repeat_days": p.get("ogni_giorni")})
    if errors:
        return "Piano non valido: " + "; ".join(errors) + ". Esperti: " + ", ".join(sorted(_experts))
    if not steps:
        return "Serve almeno un passo."
    if scadenza:
        try:
            date.fromisoformat(scadenza)
        except ValueError:
            return "Scadenza non valida: usa AAAA-MM-GG."
    from .assistant_tools import _propose
    details = [f"{i + 1}. {s['title']} — {_experts.get(s['expert'], s['expert'])}, "
               f"{datetime.fromtimestamp(s['due'], tz):%d/%m}" for i, s in enumerate(steps)]
    uid = t.user_id

    async def execute():
        gid = await _store.create(uid, titolo, risultato, scadenza, steps)
        return {"status": "done", "message": f"Obiettivo #{gid} avviato: il primo passo parte "
                f"{'subito' if steps[0]['due'] <= time.time() + 600 else datetime.fromtimestamp(steps[0]['due'], tz).strftime('il %d/%m')}"}
    return await _propose("goal.create", f"Obiettivo: {titolo}", f"{risultato}"
                          + (f" · entro il {scadenza}" if scadenza else ""), execute, details, agent="Alfred")


@tool
async def goal_list() -> str:
    """Gli obiettivi dell'utente: avanzamento, prossimo passo, stato (attivo, in attesa, in pausa, chiusi)."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    gs = await _store.list(_turn().user_id)
    if not gs:
        return "Nessun obiettivo."
    tz = _tz()
    return "\n".join(f"#{g['id']} [{g['status']}] " + goal_brief(g, tz) for g in gs)


@tool
async def goal_status(goal_id: int) -> str:
    """Dettaglio di un obiettivo: piano con lo stato di ogni passo e gli ultimi fatti del diario."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    g = await _store.get(_turn().user_id, goal_id, log_limit=12)
    if not g:
        return "Obiettivo non trovato."
    tz = _tz()
    lines = [f"#{g['id']} «{g['title']}» [{g['status']}] — {g['outcome']}"
             + (f" (scadenza {g['deadline']})" if g["deadline"] else "")]
    for s in g["steps"]:
        lines.append(f"  {s['idx'] + 1}. [{s['status']}] {s['title']} — {_experts.get(s['expert'], s['expert'])}, "
                     f"{datetime.fromtimestamp(s['due'], tz):%d/%m}" + (f": {s['result'][:160]}" if s["result"] else ""))
    lines.append("Diario: " + " | ".join(f"{datetime.fromtimestamp(x['ts'], tz):%d/%m} {x['text'][:120]}"
                                         for x in g["log"]))
    if g.get("result"):
        lines.append("Risultato: " + g["result"])
    return "\n".join(lines)


class GoalUpdateIn(BaseModel):
    goal_id: int
    azione: str = Field(description="pausa, riprendi, chiudi (abbandona) o completa (raggiunto)")
    nota: str | None = Field(default=None, description="Motivo o risultato, se c'è")


@tool(args_schema=GoalUpdateIn)
async def goal_update(goal_id: int, azione: str, nota: str | None = None) -> str:
    """Mette in pausa, riprende, chiude o segna come raggiunto un obiettivo (su richiesta dell'utente)."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    uid = _turn().user_id
    a = azione.strip().lower()
    if a.startswith("complet") or a.startswith("raggiunt"):
        if not await _store.get(uid, goal_id):
            return "Obiettivo non trovato."
        await _store.complete(goal_id, nota or "Segnato come raggiunto dall'utente")
        return "Obiettivo chiuso come raggiunto."
    status = {"pausa": "paused", "riprendi": "active", "chiudi": "cancelled"}.get(a.split()[0] if a else "")
    if status is None:
        return "Azione non valida: pausa, riprendi, chiudi o completa."
    ok = await _store.set_status(uid, goal_id, status, nota or f"Obiettivo: {a}")
    return "Fatto." if ok else "Obiettivo non trovato."


class StepEditIn(BaseModel):
    goal_id: int
    passo: int = Field(description="Numero del passo (da 1)")
    titolo: str | None = None
    esperto: str | None = None
    istruzione: str | None = None
    quando: str | None = Field(default=None, description="Nuova data: AAAA-MM-GG, +N, oggi, domani")
    salta: bool = Field(default=False, description="true per saltare il passo")
    ogni_giorni: int | None = Field(default=None, ge=0, le=MAX_REPEAT_DAYS,
                                    description="Ripeti il passo ogni N giorni (0 = smetti di ripeterlo)")


@tool(args_schema=StepEditIn)
async def goal_step_edit(goal_id: int, passo: int, titolo: str | None = None, esperto: str | None = None,
                         istruzione: str | None = None, quando: str | None = None, salta: bool = False,
                         ogni_giorni: int | None = None) -> str:
    """Corregge un passo del piano di un obiettivo (data, esperto, istruzione, ripetizione) o lo salta. Per
    «ricontrolla gli annunci ogni 3 giorni» usa ogni_giorni=3."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    ex = None
    if esperto:
        ex = _expert(esperto)
        if ex is None:
            return f"Esperto «{esperto}» sconosciuto."
    try:
        due = parse_when(quando, _tz(), time.time()) if quando else None
    except ValueError as e:
        return str(e)
    ok = await _store.step_update(_turn().user_id, goal_id, passo - 1, title=titolo, expert=ex,
                                  instruction=istruzione, due=due, status="skipped" if salta else None,
                                  repeat_days=None if ogni_giorni is None else (ogni_giorni or 0))
    return "Passo aggiornato." if ok else "Obiettivo o passo non trovato."


class StepAddIn(BaseModel):
    goal_id: int
    titolo: str
    esperto: str
    istruzione: str
    quando: str = "oggi"
    dopo_il_passo: int | None = Field(default=None, description="Inserisci dopo questo passo (da 1); vuoto = in fondo")
    ogni_giorni: int | None = Field(default=None, ge=1, le=MAX_REPEAT_DAYS, description="Ripeti ogni N giorni")


@tool(args_schema=StepAddIn)
async def goal_step_add(goal_id: int, titolo: str, esperto: str, istruzione: str, quando: str = "oggi",
                        dopo_il_passo: int | None = None, ogni_giorni: int | None = None) -> str:
    """Aggiunge un passo al piano di un obiettivo."""
    if _store is None:
        return "Gli obiettivi non sono attivi su questo server."
    ex = _expert(esperto)
    if ex is None:
        return f"Esperto «{esperto}» sconosciuto."
    try:
        due = parse_when(quando, _tz(), time.time())
    except ValueError as e:
        return str(e)
    idx = await _store.step_add(_turn().user_id, goal_id, titolo, ex, istruzione, due,
                                None if dopo_il_passo is None else dopo_il_passo - 1, ogni_giorni)
    return f"Aggiunto come passo {idx + 1}." if idx is not None else f"Obiettivo non trovato o già {MAX_STEPS} passi."


# --- strumenti per l'esperto che sta facendo un passo -------------------------------------------------------
class WaitIn(BaseModel):
    tipo: str = Field(description="'email' (aspetta una mail) oppure 'data' (riprendi a una data)")
    valore: str | None = Field(default=None, description="Per 'email': indirizzo, dominio o nome del mittente, "
                                                         "oppure una parola dell'oggetto")
    fino_a: str | None = Field(default=None, description="Fino a quando aspettare: AAAA-MM-GG o +N giorni "
                                                         "(per 'email' è il tempo massimo, poi si sollecita)")


@tool(args_schema=WaitIn)
async def goal_wait(tipo: str, valore: str | None = None, fino_a: str | None = None) -> str:
    """Solo durante un passo di un OBIETTIVO: mette il passo in attesa di un'email (es. la risposta dell'ufficio)
    o di una data. Quando arriva la mail o la data, il passo riparte da solo con la novità."""
    t = _turn()
    gctx = getattr(t, "goal", None)
    if not gctx:
        return "Non stai lavorando a un passo di un obiettivo."
    kind = "email" if tipo.strip().lower().startswith("e") else "data"
    if kind == "email" and not (valore or "").strip():
        return "Per aspettare un'email serve il mittente o una parola dell'oggetto."
    try:
        until = parse_when(fino_a or f"+{DEFAULT_WAIT_DAYS}", _tz(), time.time())
    except ValueError as e:
        return str(e)
    _step_state[gctx["step_id"]] = {"wait": {"kind": kind, "value": (valore or "").strip(), "until": until}}
    return ("Passo in attesa: " + (f"riparto quando arriva una mail da/su «{valore}»" if kind == "email"
                                  else "riparto alla data indicata")
            + f", al più tardi il {datetime.fromtimestamp(until, _tz()):%d/%m}. Spiega in breve cosa hai fatto.")


@tool
async def goal_complete(risultato: str) -> str:
    """Solo durante un passo di un OBIETTIVO: l'obiettivo è RAGGIUNTO (anche prima della fine del piano).
    Scrivi il risultato finale per l'utente."""
    gctx = getattr(_turn(), "goal", None)
    if not gctx:
        return "Non stai lavorando a un passo di un obiettivo."
    _step_state[gctx["step_id"]] = {"complete": risultato}
    return "Obiettivo segnato come raggiunto: scrivi il resoconto finale."


def take_step_state(step_id: int) -> dict:
    return _step_state.pop(step_id, {})


GOAL_TOOLS = [goal_create, goal_list, goal_status, goal_update, goal_step_edit, goal_step_add]
GOAL_STEP_TOOLS = [goal_wait, goal_complete]


def step_task(g: dict, step: dict, tz: ZoneInfo) -> str:
    """Il compito per l'esperto: obiettivo, piano, diario recente e il passo da fare."""
    lines = [f"Stai lavorando a un OBIETTIVO dell'utente, in background (l'utente non è in chat): «{g['title']}».",
             f"Risultato atteso: {g['outcome']}" + (f" — scadenza {g['deadline']}" if g.get("deadline") else ""),
             "Piano:"]
    for s in g["steps"]:
        mark = "→" if s["id"] == step["id"] else {"done": "✓", "skipped": "–"}.get(s["status"], " ")
        lines.append(f" {mark} {s['idx'] + 1}. {s['title']}" + (f" (fatto: {s['result'][:200]})" if s["result"] else ""))
    if g.get("log"):
        lines.append("Diario recente: " + " | ".join(
            f"{datetime.fromtimestamp(x['ts'], tz):%d/%m} {x['text'][:160]}" for x in reversed(g["log"][:8])))
    lines.append(f"ORA fai il passo {step['idx'] + 1}: {step['title']}.\nIstruzione: {step['instruction']}")
    if step.get("repeatDays"):
        lines.append(f"Questo passo si RIPETE ogni {step['repeatDays']} giorni. Cerca informazioni AGGIORNATE (sul web "
                     "se hai la ricerca). Segnala SOLO le novità rispetto alle volte precedenti (annunci nuovi, prezzi "
                     "cambiati, cose sparite), ognuna con prezzo e link. Se non c'è niente di nuovo, comincia la "
                     "risposta con «Niente di nuovo» e basta.")
        if step.get("history"):
            lines.append("Già trovato nelle volte precedenti (non ripeterlo):\n" + step["history"][-HISTORY_CHARS:])
    if step.get("expiredWait"):
        lines.append("L'attesa del passo è scaduta senza novità: sollecita (con una bozza o una card da confermare) "
                     "o proponi all'utente cosa fare.")
    lines.append("Regole: le azioni verso l'esterno (email, prenotazioni, eventi, acquisti) solo come card da "
                 "confermare o con autorizzazione. Se devi aspettare una risposta o una data usa goal_wait. Se "
                 "l'obiettivo è raggiunto usa goal_complete. Alla fine scrivi in 2-4 frasi cosa hai fatto e cosa "
                 "serve dall'utente, se serve qualcosa.")
    return "\n".join(lines)
