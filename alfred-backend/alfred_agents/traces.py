"""Tracce e giudizi: la materia prima per addestrare gli esperti di Alfred.

Ogni risposta di un esperto (o di Alfred in prima persona) lascia una TRACCIA:
- chi ha risposto (esperto) e con quale modello (Groq o un adattatore locale);
- il prompt di sistema (salvato una volta sola in `trace_prompts`, per hash);
- la conversazione che l'esperto ha visto davvero: cronologia, contesto del turno, chiamate ai tool e risultati;
- la risposta finale.
L'id della traccia è l'id del messaggio che arriva all'app: così il pollice su/giù si aggancia alla traccia giusta.

Giudizi:
- espliciti: 👍 (+1) / 👎 (-1) dall'app, con un commento facoltativo ("cosa non andava");
- impliciti: se il messaggio successivo dell'utente è una correzione ("no, intendevo…", "hai sbagliato"),
  le risposte del turno prima vengono segnate `corrected` con il testo della correzione.

scripts/export_sft.py legge da qui. I documenti personali non passano mai dai modelli, quindi non finiscono
neppure qui; l'esportazione anonimizza comunque nomi, email, telefoni e IBAN.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time

log = logging.getLogger(__name__)

KEEP_DAYS = 365
SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
  id TEXT PRIMARY KEY, ts INTEGER NOT NULL, user_id TEXT NOT NULL, expert TEXT NOT NULL, model TEXT,
  prompt_hash TEXT, user_text TEXT, reply TEXT NOT NULL, messages TEXT NOT NULL, error TEXT,
  rating INTEGER, comment TEXT, signal TEXT, correction TEXT);
CREATE INDEX IF NOT EXISTS traces_user_ts ON traces(user_id, ts);
CREATE INDEX IF NOT EXISTS traces_expert ON traces(expert);
CREATE TABLE IF NOT EXISTS trace_prompts (hash TEXT PRIMARY KEY, name TEXT NOT NULL, text TEXT NOT NULL);
"""

# "no, intendevo…", "hai sbagliato", "non è quello che ho chiesto": l'ultima risposta non andava
CORRECTION = re.compile(
    r"^\s*(?:no[,.!\s]|non\s+(?:intendevo|è\s+(?:quello|giusto|corretto)|hai\s+capito|va\s+bene)|"
    r"hai\s+sbagliato|sbagliato|errore|ma\s+no\b|ti\s+ho\s+detto|intendevo)", re.I)
CORRECTION_WINDOW_MS = 30 * 60_000   # una correzione vale solo per una risposta recente


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class TraceStore:
    def __init__(self, db, enabled: bool = True):
        self.db = db
        self.enabled = enabled

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.execute("DELETE FROM traces WHERE ts < ?", (int((time.time() - KEEP_DAYS * 86400) * 1000),))
        await self.db.commit()

    # ------------------------------------------------------------------ scrittura
    async def add(self, trace_id: str, user_id: str, expert: str, user_text: str, reply: str,
                  trace: dict, error: str | None = None) -> None:
        """trace = {"prompt": str, "prompt_name": str, "model": str, "messages": [dict, ...]}"""
        if not self.enabled or not trace:
            return
        ph = None
        if trace.get("prompt"):
            ph = prompt_hash(trace["prompt"])
            await self.db.execute("INSERT OR IGNORE INTO trace_prompts(hash, name, text) VALUES (?,?,?)",
                                  (ph, trace.get("prompt_name") or expert, trace["prompt"]))
        await self.db.execute(
            "INSERT OR REPLACE INTO traces(id, ts, user_id, expert, model, prompt_hash, user_text, reply, messages, "
            "error) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (trace_id, int(time.time() * 1000), user_id, expert, trace.get("model"), ph, user_text[:4000], reply,
             json.dumps(trace.get("messages") or [], ensure_ascii=False), error))
        await self.db.commit()

    async def rate(self, user_id: str, trace_id: str, rating: int, comment: str | None = None) -> bool:
        """👍 = +1, 👎 = -1, 0 = tolto. Solo sulle proprie risposte."""
        rating = max(-1, min(1, int(rating)))
        cur = await self.db.execute(
            "UPDATE traces SET rating=?, comment=coalesce(?, comment) WHERE id=? AND user_id=?",
            (rating or None, (comment or "").strip()[:1000] or None, trace_id, user_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def ratings(self, user_id: str, ids: list[str]) -> dict[str, int]:
        """Giudizi già dati (0 = nessuno) per le risposte che hanno una traccia: per la cronologia dell'app."""
        ids = [i for i in ids if i]
        if not ids:
            return {}
        out: dict[str, int] = {}
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            cur = await self.db.execute(
                f"SELECT id, rating FROM traces WHERE user_id=? AND id IN ({','.join('?' * len(part))})",
                (user_id, *part))
            out.update({r[0]: int(r[1] or 0) for r in await cur.fetchall()})
        return out

    async def mark_signal(self, user_id: str, trace_id: str, signal: str) -> bool:
        """Segnale su una risposta (es. 'overclaim': diceva "fatto" ma l'azione aspettava conferma)."""
        if not self.enabled:
            return False
        cur = await self.db.execute("UPDATE traces SET signal=? WHERE id=? AND user_id=? AND signal IS NULL",
                                    (signal, trace_id, user_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def mark_correction(self, user_id: str, text: str, now_ms: int | None = None) -> int:
        """Se `text` è una correzione, segna le risposte dell'ultimo turno dell'utente. Ritorna quante."""
        if not self.enabled or not CORRECTION.match(text or ""):
            return 0
        now_ms = now_ms or int(time.time() * 1000)
        cur = await self.db.execute("SELECT max(ts) FROM traces WHERE user_id=? AND ts>=?",
                                    (user_id, now_ms - CORRECTION_WINDOW_MS))
        last = (await cur.fetchone())[0]
        if last is None:
            return 0
        # le risposte dello stesso turno nascono a pochi secondi l'una dall'altra
        cur = await self.db.execute(
            "UPDATE traces SET signal='corrected', correction=? WHERE user_id=? AND ts BETWEEN ? AND ? "
            "AND signal IS NULL", (text[:1000], user_id, last - 60_000, last))
        await self.db.commit()
        return cur.rowcount

    # ------------------------------------------------------------------ lettura (esportazione)
    async def rows(self, since_ms: int = 0, experts: set[str] | None = None) -> list[dict]:
        cur = await self.db.execute(
            "SELECT t.id, t.ts, t.user_id, t.expert, t.model, t.prompt_hash, p.text, t.user_text, t.reply, "
            "t.messages, t.error, t.rating, t.comment, t.signal, t.correction FROM traces t "
            "LEFT JOIN trace_prompts p ON p.hash = t.prompt_hash WHERE t.ts >= ? ORDER BY t.ts", (since_ms,))
        cols = ("id", "ts", "user_id", "expert", "model", "prompt_hash", "prompt", "user_text", "reply",
                "messages", "error", "rating", "comment", "signal", "correction")
        out = []
        for r in await cur.fetchall():
            d = dict(zip(cols, r))
            if experts and d["expert"] not in experts:
                continue
            d["messages"] = json.loads(d["messages"])
            out.append(d)
        return out

    async def stats(self) -> dict:
        cur = await self.db.execute(
            "SELECT expert, count(*), sum(rating=1), sum(rating=-1), sum(signal='corrected') FROM traces "
            "GROUP BY expert ORDER BY count(*) DESC")
        return {r[0]: {"total": r[1], "up": r[2] or 0, "down": r[3] or 0, "corrected": r[4] or 0}
                for r in await cur.fetchall()}


def quality(row: dict) -> str:
    """good: 👍 · ok: nessun segnale negativo · bad: 👎, corretta o in errore."""
    if row.get("rating") == -1 or row.get("signal") == "corrected" or row.get("error"):
        return "bad"
    if row.get("rating") == 1:
        return "good"
    return "ok"
