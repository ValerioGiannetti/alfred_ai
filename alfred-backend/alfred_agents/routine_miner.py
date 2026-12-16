"""Regole suggerite dalle abitudini: Alfred nota quello che chiedi sempre allo stesso modo e propone di farlo da solo.

Cosa si annota (solo quando lo chiedi tu, mai per regole, obiettivi o iniziative di Alfred):
- i comandi al telefono: sveglia singola, «non disturbare», timer (device_control._run);
- i messaggi brevi in chat (fino a 60 caratteri, senza foto), normalizzati: «che tempo fa domani», «com'è la mia
  giornata».
Per ognuno: una chiave (cosa), l'istruzione da usare nella regola, giorno della settimana e ora, e, se è successo
entro 20 minuti dall'arrivo o dall'uscita da un luogo segnato, quel luogo. Nessuna posizione: solo il nome del
luogo che hai salvato. Si tiene 28 giorni (tabella `events`, tipo `routine.seen`).

Cosa si cerca, ogni notte alle 3:40 (ora dell'utente), solo con il CODICE:
- **legato a un luogo**: la stessa cosa almeno 3 volte, in 3 giorni diversi, entro 20 minuti da arrivo/uscita dallo
  stesso luogo → regola `place.enter`/`place.exit`;
- **legato all'ora**: la stessa cosa almeno 3 volte in 3 giorni diversi, a ±30 minuti dalla stessa ora → regola
  `time.daily` (giorni feriali se cade solo dal lunedì al venerdì, altrimenti i giorni ripetuti almeno 2 volte).
  Per le domande in chat la regola parte 5 minuti prima: la risposta ti aspetta.

Al massimo una proposta al giorno, con la card «Nuova regola» (la creazione di regole chiede sempre conferma). Una
proposta scartata non torna (`routine_suggestions`). Spegnibile: impostazione `routine_suggest`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

EVENT = "routine.seen"
WINDOW_DAYS = 28
MIN_DAYS = 3
SLOT_MIN = 30
PLACE_WINDOW_MIN = 20
CHAT_MAX = 60
RUN_AT = (3, 40)
WEEKDAYS = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
# domande che non ha senso ripetere da sole (saluti, conferme, correzioni)
CHAT_SKIP = re.compile(r"^(?:ciao|grazie|ok|sì|si|no|va bene|perfetto|buongiorno|buonasera|buonanotte|annulla|"
                       r"stop|basta|ripeti|cosa\??|eh\??)\b|\b(?:sì|si),? (?:fallo|applica|conferma)\b", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS routine_suggestions (
  user_id TEXT NOT NULL, sig TEXT NOT NULL, status TEXT NOT NULL, ts INTEGER NOT NULL, text TEXT NOT NULL,
  PRIMARY KEY(user_id, sig));
"""


def norm_chat(text: str) -> str | None:
    """Un messaggio di chat → chiave confrontabile, oppure None se non va annotato."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    t = re.sub(r"[.!?…]+$", "", t).strip()
    if not t or len(t) > CHAT_MAX or "[foto allegata" in t or CHAT_SKIP.search(t):
        return None
    if re.search(r"\d{1,2}[/-]\d{1,2}|\d{4}-\d{2}-\d{2}", t):   # date precise: non si ripetono uguali
        return None
    return t


def _mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(m: int) -> str:
    m %= 24 * 60
    return f"{m // 60:02d}:{m % 60:02d}"


def _round5(m: float) -> int:
    return int(5 * round(m / 5))


def find_patterns(rows: list[dict]) -> list[dict]:
    """Righe annotate → proposte di regola, le più ripetute prima.

    Ogni riga: {key, kind, instruction, label, day (yyyy-mm-dd), weekday (0-6), hhmm, place?, transition?}."""
    out: list[dict] = []
    by_key: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_key[r["key"]].append(r)
    for key, rs in by_key.items():
        first = rs[-1]
        # 1) legato a un luogo
        by_place: dict[tuple, set] = defaultdict(set)
        for r in rs:
            if r.get("place") and r.get("transition") in ("enter", "exit"):
                by_place[(r["place"], r["transition"])].add(r["day"])
        placed = False
        for (place, tr), days in sorted(by_place.items(), key=lambda kv: -len(kv[1])):
            if len(days) >= MIN_DAYS:
                out.append({"sig": f"{key}|place|{place.lower()}|{tr}", "event": f"place.{tr}", "place": place,
                            "instruction": first["instruction"], "label": first["label"], "kind": first["kind"],
                            "count": len(days)})
                placed = True
                break
        if placed:
            continue
        # 2) legato all'ora: il gruppo più numeroso entro ±30 minuti
        mins = sorted(_mins(r["hhmm"]) for r in rs)
        best: list[dict] = []
        for m in mins:
            grp = [r for r in rs if abs(_mins(r["hhmm"]) - m) <= SLOT_MIN]
            if len({r["day"] for r in grp}) > len({r["day"] for r in best}):
                best = grp
        days = {r["day"] for r in best}
        if len(days) < MIN_DAYS:
            continue
        wd = Counter({r["day"]: r["weekday"] for r in best}.values())   # un voto per giorno
        if set(wd) <= {0, 1, 2, 3, 4} and len(wd) >= 3:
            weekdays = WEEKDAYS[:5]
        else:
            weekdays = [WEEKDAYS[d] for d in sorted(d for d, c in wd.items() if c >= 2)]
            if not weekdays and len(wd) < 5:
                continue        # sparso su giorni diversi: non è un'abitudine
        at = median(_mins(r["hhmm"]) for r in best)
        at = _round5(at - (5 if first["kind"] == "chat" else 0))
        out.append({"sig": f"{key}|time|{_hhmm(at)}|{','.join(weekdays)}", "event": "time.daily", "at": _hhmm(at),
                    "weekdays": weekdays, "instruction": first["instruction"], "label": first["label"],
                    "kind": first["kind"], "count": len(days)})
    return sorted(out, key=lambda p: -p["count"])


def describe(p: dict) -> str:
    if p["event"] == "time.daily":
        days = "dal lunedì al venerdì" if p["weekdays"] == WEEKDAYS[:5] else (
            ("il " + ", ".join(p["weekdays"])) if p["weekdays"] else "ogni giorno")
        when = f"{days} verso le {p['at']}"
    else:
        when = ("quando arrivi a " if p["event"] == "place.enter" else "quando esci da ") + f"«{p['place']}»"
    return f"Ho notato che {when} {p['label']}."


class RoutineMiner:
    def __init__(self, db, svc, interval_s: float = 600, clock=time.time):
        self.db = db
        self.svc = svc
        self.interval_s = interval_s
        self.clock = clock
        self._task: asyncio.Task | None = None

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def _tz(self, uid: str) -> ZoneInfo:
        return ZoneInfo(await self.svc.store.timezone(uid, getattr(self.svc.s, "timezone", "Europe/Rome")))

    # ---------------------------------------------------------------- annotare
    async def record(self, uid: str, kind: str, key: str, instruction: str, label: str) -> None:
        """Una cosa chiesta dall'utente adesso. Non blocca mai chi la chiama."""
        try:
            st = await self.svc.store.settings(uid)
            if st.get("routine_suggest") is False:
                return
            now = datetime.now(await self._tz(uid))
            row: dict[str, Any] = {"key": f"{kind}:{key}", "kind": kind, "instruction": instruction[:200],
                                   "label": label[:160], "day": now.date().isoformat(), "weekday": now.weekday(),
                                   "hhmm": now.strftime("%H:%M")}
            places = getattr(self.svc, "places", None)
            if places is not None:
                ctx = await places.recent_transition(uid, PLACE_WINDOW_MIN)
                if ctx:
                    row["place"], row["transition"] = ctx
            await self.svc.store.log_event(uid, EVENT, row)
        except Exception:  # noqa: BLE001
            log.exception("Abitudine non annotata")

    async def record_chat(self, uid: str, text: str) -> None:
        k = norm_chat(text)
        if k:
            await self.record(uid, "chat", k, text.strip()[:200], f"mi chiedi «{text.strip()[:60]}»")

    # ---------------------------------------------------------------- cercare
    async def candidates(self, uid: str) -> list[dict]:
        since = int((self.clock() - WINDOW_DAYS * 86400) * 1000)
        rows = await self.svc.store.events(uid, EVENT, since)
        cur = await self.db.execute("SELECT sig FROM routine_suggestions WHERE user_id=?", (uid,))
        done = {r[0] for r in await cur.fetchall()}
        rules = []
        trig = getattr(self.svc, "triggers", None)
        if trig is not None:
            rules = [(r["event"], r["text"].strip().lower()) for r in await trig.list(uid)]
        out = []
        for p in find_patterns(rows):
            if p["sig"] in done or (p["event"], p["instruction"].strip().lower()) in rules:
                continue
            out.append(p)
        return out

    async def _mark(self, uid: str, p: dict, status: str) -> None:
        await self.db.execute("INSERT OR REPLACE INTO routine_suggestions(user_id,sig,status,ts,text) VALUES(?,?,?,?,?)",
                              (uid, p["sig"], status, int(self.clock() * 1000), describe(p)))
        await self.db.commit()

    async def propose(self, uid: str, p: dict) -> None:
        """Card «Nuova regola» con la regola già pronta. Conferma → regola attiva; Annulla → non la ripropongo."""
        from . import assistant_tools as at_
        from .tools import Turn, current_turn
        trig = getattr(self.svc, "triggers", None)
        if trig is None:
            return
        cond: dict[str, Any] = {}
        if p["event"] == "time.daily":
            cond["at"] = p["at"]
            if p["weekdays"]:
                cond["weekdays"] = p["weekdays"]
        else:
            cond["place"] = [p["place"]]
        from .triggers import describe as tdesc
        desc = tdesc(p["event"], cond, "ask", p["instruction"])
        fam = uid.split("_")[0]
        member = uid[len(fam) + 1:] if uid.startswith(fam + "_") else uid
        name = p["instruction"][:40]

        async def execute():
            try:
                tid = await trig.add(uid, fam, member, name, p["event"], cond, "ask", p["instruction"], 2)
            except ValueError as e:
                return {"status": "failed", "message": f"Regola non creata: {e}"}
            await self._mark(uid, p, "accepted")
            return {"status": "done", "message": f"Regola n° {tid} attiva: {desc}"}

        async def on_cancel():
            await self._mark(uid, p, "rejected")

        turn = Turn(user_id=uid, profile={}, default_city=self.svc.s.default_city, tz=self.svc.s.timezone,
                    household=fam, user_text="")
        token = current_turn.set(turn)
        try:
            await at_._propose("trigger.create", f"Lo faccio io? {name}",
                               describe(p) + " Vuoi che lo faccia da solo?", execute,
                               [describe(p), desc, "Annulla = non te lo propongo più"],
                               on_cancel=on_cancel, agent="Alfred", ttl_s=86_400)
        finally:
            current_turn.reset(token)
        await self._mark(uid, p, "proposed")
        for prop in turn.proposals:
            await self.svc.hub.broadcast(uid, prop)
        await self.svc.push(uid, "Ho notato un'abitudine", describe(p) + " Vuoi che lo faccia da solo?", tag="routine")
        log.info("Abitudine proposta a %s: %s", uid, p["sig"])

    async def tick(self) -> int:
        n = 0
        for uid, st in (await self.svc.store.all_settings()).items():
            if st.get("routine_suggest") is False:
                continue
            now = datetime.now(await self._tz(uid))
            if (now.hour, now.minute) < RUN_AT or now.hour >= 6:
                continue
            today = now.date().isoformat()
            if st.get("routine_mined") == today:
                continue
            await self.svc.store.update_settings(uid, {"routine_mined": today})
            await self.prune(uid)
            cands = await self.candidates(uid)
            if cands:
                await self.propose(uid, cands[0])     # una al giorno
                n += 1
        return n

    async def prune(self, uid: str) -> None:
        cutoff = int((self.clock() - (WINDOW_DAYS + 1) * 86400) * 1000)
        await self.db.execute("DELETE FROM events WHERE user_id=? AND type=? AND ts<?", (uid, EVENT, cutoff))
        await self.db.commit()

    async def forget(self, uid: str) -> None:
        """Spegnere = dimenticare: si cancellano anche le annotazioni."""
        await self.db.execute("DELETE FROM events WHERE user_id=? AND type=?", (uid, EVENT))
        await self.db.commit()

    async def data(self, uid: str) -> dict:
        st = await self.svc.store.settings(uid)
        cur = await self.db.execute("SELECT status, ts, text FROM routine_suggestions WHERE user_id=? ORDER BY ts DESC "
                                    "LIMIT 10", (uid,))
        return {"on": st.get("routine_suggest") is not False,
                "recent": [{"status": r[0], "ts": r[1], "text": r[2]} for r in await cur.fetchall()]}

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Abitudini: giro non riuscito")
            await asyncio.sleep(self.interval_s)


# =========================================================================== tool
_rm: RoutineMiner | None = None


def configure(rm: RoutineMiner | None) -> None:
    global _rm
    _rm = rm


class RoutineInput(BaseModel):
    attive: bool | None = Field(default=None, description="true/false per accendere/spegnere le proposte di regole "
                                                          "dalle abitudini (spegnere cancella anche le annotazioni)")


@tool(args_schema=RoutineInput)
async def abitudini_notate(attive: bool | None = None) -> str:
    """Le abitudini che Alfred ha notato e le regole che ha proposto; accende o spegne le proposte. Usala per «che
    abitudini hai notato?», «smetti di propormi regole», «cosa hai imparato di me?»."""
    from .tools import _turn
    if _rm is None:
        return "Le proposte dalle abitudini non sono attive su questo server."
    uid = _turn().user_id
    if attive is not None:
        await _rm.svc.store.update_settings(uid, {"routine_suggest": bool(attive)})
        if not attive:
            await _rm.forget(uid)
            return "Proposte dalle abitudini spente: ho cancellato anche quello che avevo annotato."
    d = await _rm.data(uid)
    lines = [f"Proposte dalle abitudini {'accese' if d['on'] else 'spente'}."]
    pending = await _rm.candidates(uid) if d["on"] else []
    if pending:
        lines.append("Abitudini notate, non ancora proposte: " + "; ".join(describe(p) for p in pending[:5]))
    stat = {"proposed": "proposta", "accepted": "accettata", "rejected": "scartata"}
    for r in d["recent"]:
        lines.append(f"- {r['text']} ({stat.get(r['status'], r['status'])})")
    if len(lines) == 1:
        lines.append("Per ora non ho notato abitudini ripetute.")
    return "\n".join(lines)


ROUTINE_TOOLS = [abitudini_notate]
