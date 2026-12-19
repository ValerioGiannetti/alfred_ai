"""«Riprendi da dove eri rimasto»: i fili aperti delle conversazioni.

La chat conserva solo gli ultimi messaggi e gli esperti ne leggono una dozzina: un discorso lasciato a metà (una
lezione spiegata in chat, un'idea di business senza concorrenti, un obiettivo da impostare) esce dalla finestra e
Alfred non sa più dove si era arrivati. Qui ogni argomento chiuso diventa una nota di una-due righe.

Come nasce un filo:
- `ThreadTracker.add` tiene in memoria i turni recenti di ogni utente (domanda, risposta, esperto);
- quando cambia argomento (esperti diversi dal turno prima), dopo 30 minuti di silenzio, o con troppi turni in
  sospeso, il modello veloce legge quei turni e i fili già aperti e decide: niente (domanda chiusa, come il meteo),
  un filo nuovo, l'aggiornamento di uno aperto, o la chiusura di quelli finiti;
- «segna qui» (tool `segna_qui`) salva subito, senza modello.

Dove si vede:
- nel contesto di ogni turno (i 3 più recenti): «riprendiamo lo studio» funziona con qualsiasi esperto;
- `fili_aperti` per «dove eravamo?», `chiudi_filo` per «fatto» / «non mi interessa più»;
- card «Riprendi» in cima alla chat (threads.list) e una riga nel briefing del mattino.

Privacy (CLAUDE.md): il contenuto delle email non va al modello delle note (turni di Comunicazioni e Briefing
ridotti a «posta controllata»); nessun documento personale. I fili aperti scadono dopo 30 giorni.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL,
  area TEXT NOT NULL DEFAULT 'altro', status TEXT NOT NULL DEFAULT 'open', created INTEGER NOT NULL,
  updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS threads_u ON threads(user_id, status, updated);
"""
AREAS = ("studio", "obiettivo", "progetto", "business", "ricerca", "casa", "viaggio", "altro")
KEEP_DAYS = 30                 # un filo aperto non toccato da un mese si chiude da solo
IDLE_S = 30 * 60               # 30 minuti senza messaggi: l'argomento si considera interrotto
MAX_PENDING = 10               # turni in sospeso oltre i quali si scrive comunque la nota
CONTEXT_THREADS = 3
# turni di questi esperti: al modello delle note va solo l'argomento, mai il contenuto (email)
PRIVATE_EXPERTS = {"comunicazioni": "posta controllata", "briefing": "briefing della giornata"}
TURN_CHARS = 1200


def _now() -> int:
    return int(time.time() * 1000)


class ThreadStore:
    def __init__(self, db, clock: Callable[[], float] = time.time):
        self.db, self.clock = db, clock

    def _ms(self) -> int:
        return int(self.clock() * 1000)

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.expire()

    async def expire(self) -> int:
        cur = await self.db.execute("UPDATE threads SET status='expired' WHERE status='open' AND updated < ?",
                                    (self._ms() - KEEP_DAYS * 86400_000,))
        await self.db.commit()
        return cur.rowcount

    async def open(self, user_id: str, limit: int = 20) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, title, note, area, created, updated FROM threads WHERE user_id=? AND status='open' "
            "ORDER BY updated DESC, id DESC LIMIT ?", (user_id, limit))
        cols = ("id", "title", "note", "area", "created", "updated")
        return [dict(zip(cols, r)) for r in await cur.fetchall()]

    async def add(self, user_id: str, title: str, note: str, area: str = "altro") -> int:
        now = self._ms()
        cur = await self.db.execute(
            "INSERT INTO threads(user_id, title, note, area, created, updated) VALUES (?,?,?,?,?,?)",
            (user_id, title.strip()[:80], note.strip()[:400], area if area in AREAS else "altro", now, now))
        await self.db.commit()
        return int(cur.lastrowid)

    async def update(self, user_id: str, tid: int, title: str | None, note: str) -> bool:
        cur = await self.db.execute(
            "UPDATE threads SET title=coalesce(?, title), note=?, updated=? WHERE id=? AND user_id=? AND status='open'",
            ((title or "").strip()[:80] or None, note.strip()[:400], self._ms(), tid, user_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def close(self, user_id: str, tid: int, status: str = "done") -> bool:
        if status not in ("done", "dismissed"):
            return False
        cur = await self.db.execute("UPDATE threads SET status=?, updated=? WHERE id=? AND user_id=? AND status='open'",
                                    (status, self._ms(), tid, user_id))
        await self.db.commit()
        return cur.rowcount > 0


def ago(ms: int, now_ms: int | None = None) -> str:
    m = max(0, ((now_ms or _now()) - ms) // 60000)
    if m < 60:
        return "poco fa"
    if m < 24 * 60:
        return f"{m // 60} ore fa"
    d = m // (24 * 60)
    return "ieri" if d == 1 else f"{d} giorni fa"


def context_text(threads: list[dict], now_ms: int | None = None) -> str:
    """Per il contesto dei turni: i fili più recenti, una riga ciascuno."""
    if not threads:
        return ""
    lines = [f"- n° {t['id']} «{t['title']}» ({t['area']}, {ago(t['updated'], now_ms)}): {t['note']}"
             for t in threads[:CONTEXT_THREADS]]
    return ("## Fili aperti (dove eravate rimasti; se l'utente dice «riprendiamo…» o «dove eravamo», parti da qui "
            "senza fargli rispiegare; non elencarli se non c'entrano)\n" + "\n".join(lines))


def briefing_line(threads: list[dict], now_ms: int | None = None) -> str | None:
    if not threads:
        return None
    return "Lasciato a metà: " + "; ".join(f"{t['title']} ({ago(t['updated'], now_ms)})" for t in threads[:3])


def app_item(t: dict) -> dict:
    return {"id": t["id"], "title": t["title"], "note": t["note"], "area": t["area"], "updated": t["updated"]}


# ------------------------------------------------------------------ nota scritta dal modello veloce

class ThreadNote(BaseModel):
    """Cosa resta aperto negli ultimi scambi."""
    open: bool = Field(description="true se resta qualcosa da riprendere (lezione a metà, idea da sviluppare, "
                                   "decisione rimandata, lavoro non finito); false se l'argomento è chiuso o era "
                                   "una domanda secca (meteo, una curiosità, un saluto, un'azione già fatta)")
    same_as: int | None = Field(default=None, description="numero del filo aperto che questi scambi continuano "
                                                          "(si aggiorna invece di crearne uno nuovo)")
    title: str = Field(default="", description="argomento in poche parole, es. «Studio reti neurali»")
    note: str = Field(default="", description="1-2 frasi: dove si è arrivati e cosa manca, concrete")
    area: Literal["studio", "obiettivo", "progetto", "business", "ricerca", "casa", "viaggio", "altro"] = "altro"
    closes: list[int] = Field(default_factory=list, description="numeri dei fili aperti che questi scambi "
                                                                "hanno concluso o che l'utente non vuole più")


NOTE_PROMPT = """Sei il taccuino di Alfred, maggiordomo di famiglia. Leggi gli ultimi scambi tra l'utente e Alfred
(con gli esperti che hanno risposto) e decidi se resta un filo da riprendere più avanti.

- Apri un filo solo per un discorso lasciato a metà: una lezione o un esercizio non finito, un'idea da sviluppare,
  una scelta rimandata, un lavoro in più passi. Domande secche e cose già fatte non sono fili.
- Se gli scambi continuano un filo già aperto, usa same_as con il suo numero e riscrivi la nota aggiornata.
- Se gli scambi concludono un filo aperto (o l'utente non lo vuole più), mettilo in closes.
- La nota dice dove si è arrivati e cosa manca, con i dettagli che servono a ripartire (argomento, numero
  dell'esercizio, cifre già decise). Niente saluti, niente frasi generiche.
- Niente dati personali sensibili nella nota: niente numeri di documenti, password, codici, indirizzi email.
Rispondi in italiano."""


class ThreadTracker:
    """Turni recenti per utente → nota del filo quando l'argomento cambia, si interrompe o si allunga."""

    def __init__(self, store: ThreadStore, write: Callable[[list], Awaitable[ThreadNote]] | None,
                 on_change: Callable[[str], Awaitable[None]] | None = None,
                 clock: Callable[[], float] = time.time, idle_s: int = IDLE_S):
        self.store, self.write, self.on_change, self.clock, self.idle_s = store, write, on_change, clock, idle_s
        self.pending: dict[str, list[dict]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._task: asyncio.Task | None = None

    async def add(self, user_id: str, user_text: str, results: list[dict]) -> None:
        experts = {r.get("name") for r in results if r.get("message")} - {None}
        reply = "\n\n".join(r["message"] for r in results if r.get("message"))
        if not reply or not user_text:
            return
        buf = self.pending.setdefault(user_id, [])
        prev = set().union(*(t["experts"] for t in buf[-1:])) if buf else set()
        if buf and experts and prev and not (experts & prev):   # cambio d'argomento: chiudi quello di prima
            await self.flush(user_id)
            buf = self.pending.setdefault(user_id, [])
        buf.append({"ts": self.clock(), "experts": experts, "user": user_text, "reply": reply})
        if len(buf) >= MAX_PENDING:
            await self.flush(user_id)

    async def flush(self, user_id: str) -> int | None:
        """Scrive (o aggiorna, o chiude) il filo dei turni in sospeso. Ritorna l'id del filo toccato."""
        turns = self.pending.pop(user_id, [])
        if not turns or self.write is None:
            return None
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            try:
                opened = await self.store.open(user_id, limit=8)
                note = await self.write(note_messages(turns, opened))
                return await self.apply(user_id, note, {t["id"] for t in opened})
            except Exception:
                log.exception("Filo della conversazione non scritto")
                return None

    async def apply(self, user_id: str, note: ThreadNote, open_ids: set[int]) -> int | None:
        changed, touched = False, None
        for tid in note.closes:
            if tid in open_ids and tid != note.same_as:
                changed |= await self.store.close(user_id, tid, "done")
        if note.open and note.note.strip():
            if note.same_as in open_ids:
                if await self.store.update(user_id, note.same_as, note.title, note.note):
                    touched, changed = note.same_as, True
            elif note.title.strip():
                touched, changed = await self.store.add(user_id, note.title, note.note, note.area), True
        if changed and self.on_change is not None:
            await self.on_change(user_id)
        return touched

    async def tick(self) -> None:
        now = self.clock()
        for uid in [u for u, b in self.pending.items() if b and now - b[-1]["ts"] >= self.idle_s]:
            await self.flush(uid)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        for uid in list(self.pending):   # spegnimento: i discorsi in corso non vanno persi
            try:
                await asyncio.wait_for(self.flush(uid), 20)
            except Exception:  # noqa: BLE001
                log.warning("Filo di %s non scritto allo spegnimento", uid)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(120)
            try:
                await self.tick()
                await self.store.expire()
            except Exception:
                log.exception("Fili: giro non riuscito")


def note_messages(turns: list[dict], opened: list[dict]) -> list:
    from langchain_core.messages import HumanMessage, SystemMessage
    lines = []
    for t in turns:
        private = [PRIVATE_EXPERTS[e] for e in t["experts"] if e in PRIVATE_EXPERTS]
        if private:   # email: solo l'argomento
            lines.append(f"Utente: (richiesta su {', '.join(private)})\nAlfred: ({', '.join(private)})")
            continue
        who = ", ".join(sorted(t["experts"])) or "alfred"
        lines.append(f"Utente: {t['user'][:TURN_CHARS]}\nAlfred ({who}): {t['reply'][:TURN_CHARS]}")
    fili = "\n".join(f"- n° {o['id']} «{o['title']}» ({o['area']}): {o['note']}" for o in opened) or "nessuno"
    return [SystemMessage(content=NOTE_PROMPT),
            HumanMessage(content=f"## Fili già aperti\n{fili}\n\n## Ultimi scambi\n" + "\n\n".join(lines))]


# ------------------------------------------------------------------ tool di Alfred

_store: ThreadStore | None = None
_on_change: Callable[[str], Awaitable[None]] | None = None


def configure(store: ThreadStore | None, on_change: Callable[[str], Awaitable[None]] | None = None) -> None:
    global _store, _on_change
    _store, _on_change = store, on_change


def _uid() -> str:
    from .tools import _turn
    return _turn().user_id


async def _changed(uid: str) -> None:
    if _on_change is not None:
        await _on_change(uid)


@tool
async def fili_aperti() -> str:
    """Discorsi lasciati a metà («dove eravamo?», «cosa avevo lasciato in sospeso?», «a che punto ero?»), dal più
    recente. Per riprenderne uno, riparti dalla sua nota."""
    if _store is None:
        return "Fili non disponibili."
    ts = await _store.open(_uid(), limit=10)
    if not ts:
        return "Nessun discorso lasciato a metà."
    return "\n".join(f"n° {t['id']} «{t['title']}» ({t['area']}, {ago(t['updated'])}): {t['note']}" for t in ts)


class _SegnaIn(BaseModel):
    titolo: str = Field(description="argomento in poche parole")
    nota: str = Field(description="dove si è arrivati e cosa manca, 1-2 frasi concrete")
    area: str = Field(default="altro", description="studio, obiettivo, progetto, business, ricerca, casa, viaggio, altro")


@tool(args_schema=_SegnaIn)
async def segna_qui(titolo: str, nota: str, area: str = "altro") -> str:
    """Segnalibro a mano: «segna qui», «ricordami dove sono arrivato», «riprendiamo domani». Scrivi la nota tu,
    dagli ultimi messaggi."""
    if _store is None:
        return "Fili non disponibili."
    uid = _uid()
    tid = await _store.add(uid, titolo, nota, area)
    await _changed(uid)
    return f"Segnato (filo n° {tid}): lo trovi nella card «Riprendi» in cima alla chat."


class _ChiudiIn(BaseModel):
    numero: int = Field(description="numero del filo")
    motivo: Literal["fatto", "non serve"] = Field(default="fatto")


@tool(args_schema=_ChiudiIn)
async def chiudi_filo(numero: int, motivo: str = "fatto") -> str:
    """Chiude un filo aperto: concluso («fatto», «finito») o non più interessante («lascia stare», «non mi
    interessa più»)."""
    if _store is None:
        return "Fili non disponibili."
    uid = _uid()
    ok = await _store.close(uid, numero, "done" if motivo == "fatto" else "dismissed")
    if ok:
        await _changed(uid)
    return f"Filo n° {numero} chiuso." if ok else f"Nessun filo aperto con il numero {numero}."


THREAD_TOOLS = [fili_aperti, segna_qui, chiudi_filo]
