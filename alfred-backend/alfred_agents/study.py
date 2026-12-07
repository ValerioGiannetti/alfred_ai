"""Istruzione: percorsi di studio, schede di ripasso (metodo Leitner) e quiz in chat.

- Percorso: materia, obiettivo, livello, per chi (tu o un figlio), tappe con stato.
- Schede domanda/risposta in 5 "scatole": giusta → scatola dopo (ripasso più distante), sbagliata → scatola 1.
  Intervalli: 1, 2, 4, 8, 16 giorni. Le schede da ripassare oggi finiscono nel briefing del mattino.
Le tabelle sono per utente: ogni membro della famiglia ha i suoi percorsi.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .tools import _turn

INTERVALS = {1: 1, 2: 2, 3: 4, 4: 8, 5: 16}

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_paths (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, subject TEXT NOT NULL, goal TEXT, level TEXT,
  learner TEXT, minutes_per_day INTEGER, active INTEGER NOT NULL DEFAULT 1, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS study_topics (
  id INTEGER PRIMARY KEY AUTOINCREMENT, path_id INTEGER NOT NULL, idx INTEGER NOT NULL, title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'todo', notes TEXT);
CREATE TABLE IF NOT EXISTS study_cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, path_id INTEGER NOT NULL, front TEXT NOT NULL,
  back TEXT NOT NULL, box INTEGER NOT NULL DEFAULT 1, due TEXT NOT NULL, reviews INTEGER NOT NULL DEFAULT 0,
  lapses INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS study_cards_due ON study_cards(user_id, due);
CREATE TABLE IF NOT EXISTS study_log (
  user_id TEXT NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL, path_id INTEGER, correct INTEGER, title TEXT);
CREATE INDEX IF NOT EXISTS study_log_u ON study_log(user_id, ts);
"""


class Study:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def paths(self, uid: str, active_only: bool = True) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, subject, goal, level, learner, minutes_per_day, active FROM study_paths WHERE user_id=?"
            + (" AND active=1" if active_only else "") + " ORDER BY id", (uid,))
        out = []
        for r in await cur.fetchall():
            p = dict(zip(("id", "subject", "goal", "level", "learner", "minutes_per_day", "active"), r))
            c = await self.db.execute("SELECT idx, title, status, notes FROM study_topics WHERE path_id=? ORDER BY idx",
                                      (p["id"],))
            p["topics"] = [dict(zip(("idx", "title", "status", "notes"), t)) for t in await c.fetchall()]
            c = await self.db.execute("SELECT count(*), sum(CASE WHEN box>=4 THEN 1 ELSE 0 END) FROM study_cards "
                                      "WHERE path_id=?", (p["id"],))
            n, known = await c.fetchone()
            p["cards"], p["cards_known"] = n or 0, known or 0
            out.append(p)
        return out

    async def create(self, uid: str, subject: str, goal: str | None, level: str | None, learner: str | None,
                     minutes: int | None, topics: list[str]) -> int:
        cur = await self.db.execute(
            "INSERT INTO study_paths(user_id,subject,goal,level,learner,minutes_per_day,created) VALUES(?,?,?,?,?,?,?)",
            (uid, subject.strip()[:80], goal, level, learner, minutes, int(time.time() * 1000)))
        pid = cur.lastrowid
        for i, t in enumerate(topics[:40], 1):
            await self.db.execute("INSERT INTO study_topics(path_id,idx,title,status) VALUES(?,?,?,?)",
                                  (pid, i, t.strip()[:120], "doing" if i == 1 else "todo"))
        await self.db.commit()
        return pid

    async def _owns(self, uid: str, pid: int) -> bool:
        cur = await self.db.execute("SELECT 1 FROM study_paths WHERE id=? AND user_id=?", (pid, uid))
        return await cur.fetchone() is not None

    async def set_topic(self, uid: str, pid: int, idx: int, status: str, notes: str | None) -> bool:
        if status not in ("todo", "doing", "done") or not await self._owns(uid, pid):
            return False
        cur = await self.db.execute("UPDATE study_topics SET status=?, notes=coalesce(?, notes) WHERE path_id=? AND idx=?",
                                    (status, notes, pid, idx))
        if status == "done":   # la tappa successiva diventa "in corso"
            await self.db.execute("UPDATE study_topics SET status='doing' WHERE path_id=? AND idx=? AND status='todo'",
                                  (pid, idx + 1))
            if cur.rowcount > 0:
                c2 = await self.db.execute("SELECT title FROM study_topics WHERE path_id=? AND idx=?", (pid, idx))
                row = await c2.fetchone()
                await self._log(uid, "topic_done", path_id=pid, title=row[0] if row else None)
        await self.db.commit()
        return cur.rowcount > 0

    async def _log(self, uid: str, kind: str, path_id: int | None = None, correct: bool | None = None,
                   title: str | None = None, card_id: int | None = None) -> None:
        """Storico per il resoconto mensile (ripassi e tappe completate): le schede tengono solo lo stato attuale."""
        if card_id is not None and path_id is None:
            c = await self.db.execute("SELECT path_id FROM study_cards WHERE id=?", (card_id,))
            row = await c.fetchone()
            path_id = row[0] if row else None
        await self.db.execute("INSERT INTO study_log(user_id, ts, kind, path_id, correct, title) VALUES (?,?,?,?,?,?)",
                              (uid, int(time.time() * 1000), kind, path_id,
                               None if correct is None else int(correct), title))

    async def month_stats(self, uid: str, start_ms: int, end_ms: int) -> dict | None:
        """Ripassi, risposte giuste e tappe completate nel periodo, per materia; più lo stato dei percorsi."""
        cur = await self.db.execute(
            "SELECT p.subject, l.kind, l.correct, l.title FROM study_log l LEFT JOIN study_paths p ON p.id=l.path_id "
            "WHERE l.user_id=? AND l.ts>=? AND l.ts<?", (uid, start_ms, end_ms))
        per: dict[str, dict] = {}
        for subject, kind, correct, title in await cur.fetchall():
            s = per.setdefault(subject or "?", {"reviews": 0, "correct": 0, "topics_done": []})
            if kind == "review":
                s["reviews"] += 1
                s["correct"] += int(correct or 0)
            elif kind == "topic_done" and title:
                s["topics_done"].append(title)
        paths = [{"subject": p["subject"], "done": sum(t["status"] == "done" for t in p["topics"]),
                  "total": len(p["topics"]), "cards": p["cards"]} for p in await self.paths(uid)]
        return {"subjects": per, "paths": paths} if per or paths else None

    async def archive(self, uid: str, pid: int) -> bool:
        cur = await self.db.execute("UPDATE study_paths SET active=0 WHERE id=? AND user_id=?", (pid, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def delete_path(self, uid: str, pid: int) -> bool:
        """Elimina per sempre il percorso con tappe e schede (archive invece lo nasconde soltanto)."""
        if not await self._owns(uid, pid):
            return False
        await self.db.execute("DELETE FROM study_cards WHERE path_id=?", (pid,))
        await self.db.execute("DELETE FROM study_topics WHERE path_id=?", (pid,))
        await self.db.execute("DELETE FROM study_paths WHERE id=?", (pid,))
        await self.db.commit()
        return True

    async def delete_topic(self, uid: str, pid: int, idx: int) -> bool:
        """Toglie una tappa e rinumera le successive; se era in corso, passa in corso la prossima da fare."""
        if not await self._owns(uid, pid):
            return False
        cur = await self.db.execute("SELECT status FROM study_topics WHERE path_id=? AND idx=?", (pid, idx))
        row = await cur.fetchone()
        if row is None:
            return False
        await self.db.execute("DELETE FROM study_topics WHERE path_id=? AND idx=?", (pid, idx))
        await self.db.execute("UPDATE study_topics SET idx=idx-1 WHERE path_id=? AND idx>?", (pid, idx))
        if row[0] == "doing":
            await self.db.execute(
                "UPDATE study_topics SET status='doing' WHERE id=(SELECT id FROM study_topics WHERE path_id=? "
                "AND status='todo' ORDER BY idx LIMIT 1) AND NOT EXISTS (SELECT 1 FROM study_topics WHERE path_id=? "
                "AND status='doing')", (pid, pid))
        await self.db.commit()
        return True

    async def delete_card(self, uid: str, card_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM study_cards WHERE id=? AND user_id=?", (card_id, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def cards(self, uid: str, pid: int, limit: int = 300) -> list[dict]:
        cur = await self.db.execute("SELECT id, front, back, box, due FROM study_cards WHERE path_id=? AND user_id=? "
                                    "ORDER BY id LIMIT ?", (pid, uid, limit))
        return [dict(zip(("id", "front", "back", "box", "due"), r)) for r in await cur.fetchall()]

    async def add_cards(self, uid: str, pid: int, cards: list[tuple[str, str]], today: date) -> int:
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        cur = await self.db.execute("SELECT lower(front) FROM study_cards WHERE path_id=?", (pid,))
        have = {r[0] for r in await cur.fetchall()}
        n = 0
        for front, back in cards:
            front, back = front.strip()[:300], back.strip()[:600]
            if not front or not back or front.lower() in have:
                continue
            have.add(front.lower())
            await self.db.execute("INSERT INTO study_cards(user_id,path_id,front,back,box,due) VALUES(?,?,?,?,1,?)",
                                  (uid, pid, front, back, today.isoformat()))
            n += 1
        await self.db.commit()
        return n

    async def due(self, uid: str, today: date, path_id: int | None = None, limit: int = 20) -> list[dict]:
        q = ("SELECT c.id, c.path_id, p.subject, c.front, c.back, c.box FROM study_cards c JOIN study_paths p "
             "ON p.id=c.path_id WHERE c.user_id=? AND p.active=1 AND c.due<=?")
        args: list = [uid, today.isoformat()]
        if path_id:
            q += " AND c.path_id=?"
            args.append(path_id)
        cur = await self.db.execute(q + " ORDER BY c.box, c.due LIMIT ?", (*args, limit))
        return [dict(zip(("id", "path_id", "subject", "front", "back", "box"), r)) for r in await cur.fetchall()]

    async def review(self, uid: str, card_id: int, correct: bool, today: date) -> dict | None:
        cur = await self.db.execute("SELECT box FROM study_cards WHERE id=? AND user_id=?", (card_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        box = min(5, row[0] + 1) if correct else 1
        due = today + timedelta(days=INTERVALS[box])
        await self.db.execute("UPDATE study_cards SET box=?, due=?, reviews=reviews+1, lapses=lapses+? WHERE id=?",
                              (box, due.isoformat(), 0 if correct else 1, card_id))
        await self._log(uid, "review", correct=correct, card_id=card_id)
        await self.db.commit()
        return {"box": box, "due": due.isoformat()}

    async def app_data(self, uid: str, today: date) -> dict:
        """Per la schermata Studio: percorsi con tappe, schede da ripassare oggi (con risposta) e statistiche."""
        paths = await self.paths(uid)
        due = await self.due(uid, today, limit=100)
        for p in paths:
            p["due"] = sum(1 for c in due if c["path_id"] == p["id"])
            cur = await self.db.execute("SELECT min(due) FROM study_cards WHERE path_id=? AND due>?",
                                        (p["id"], today.isoformat()))
            p["next_review"] = (await cur.fetchone())[0]
            p["card_list"] = await self.cards(uid, p["id"])
        return {"paths": paths, "due": due}

    async def briefing(self, uid: str, today: date) -> dict | None:
        cur = await self.db.execute(
            "SELECT p.subject, count(*) FROM study_cards c JOIN study_paths p ON p.id=c.path_id "
            "WHERE c.user_id=? AND p.active=1 AND c.due<=? GROUP BY p.subject", (uid, today.isoformat()))
        due = {r[0]: r[1] for r in await cur.fetchall()}
        doing = [(p["subject"], t["title"]) for p in await self.paths(uid) for t in p["topics"] if t["status"] == "doing"]
        return {"due": due, "doing": doing[:3]} if due or doing else None


# ---------------------------------------------------------------------------- tool
_study: Study | None = None


DELETE_WORDS = re.compile(r"\b(?:elimin|cancell|rimuov|togli|butt|leva)\w*", re.I)
_on_deleted = None   # callback(uid): aggiorna la schermata Studio dopo una conferma


def configure(study: Study | None, on_deleted=None) -> None:
    global _study, _on_deleted
    _study = study
    if on_deleted is not None:
        _on_deleted = on_deleted


def _today() -> date:
    return datetime.now(ZoneInfo(_turn().tz)).date()


@tool
async def study_paths() -> str:
    """Percorsi di studio attivi dell'utente con tappe (stato) e quante schede conosce già."""
    if _study is None:
        return "Studio non disponibile."
    paths = await _study.paths(_turn().user_id)
    if not paths:
        return "Nessun percorso di studio attivo."
    out = []
    for p in paths:
        done = sum(1 for t in p["topics"] if t["status"] == "done")
        who = f" (per {p['learner']})" if p["learner"] else ""
        out.append(f"id={p['id']} · {p['subject']}{who} · obiettivo: {p['goal'] or '-'} · livello {p['level'] or '-'} · "
                   f"tappe {done}/{len(p['topics'])} · schede {p['cards_known']}/{p['cards']} imparate")
        for t in p["topics"]:
            mark = {"done": "✓", "doing": "▶", "todo": "·"}.get(t["status"], "·")
            out.append(f"   {mark} {t['idx']}. {t['title']}")
    return "\n".join(out)


class PathInput(BaseModel):
    subject: str = Field(description="Materia, es. 'Flutter e Dart', 'Inglese B2', 'Matematica 2ª media'")
    goal: str | None = Field(default=None, description="Obiettivo concreto, es. 'pubblicare un'app', 'esame il 15/06'")
    level: str | None = Field(default=None, description="Livello di partenza: principiante, intermedio, avanzato…")
    learner: str | None = Field(default=None, description="Per chi, se non è l'utente stesso (es. il figlio 'Luca')")
    minutes_per_day: int | None = Field(default=None, description="Tempo al giorno disponibile")
    topics: list[str] = Field(description="Tappe in ordine (5-15), piccole e concrete")


@tool(args_schema=PathInput)
async def study_path_create(subject: str, topics: list[str], goal: str | None = None, level: str | None = None,
                            learner: str | None = None, minutes_per_day: int | None = None) -> str:
    """Crea un percorso di studio con le tappe in ordine (la prima diventa 'in corso')."""
    if _study is None:
        return "Studio non disponibile."
    pid = await _study.create(_turn().user_id, subject, goal, level, learner, minutes_per_day, topics)
    _turn().study_changed = True
    return f"Percorso creato (id={pid}) con {len(topics)} tappe. Proponi le prime schede di ripasso con study_cards_add."


class TopicInput(BaseModel):
    path_id: int
    topic_idx: int = Field(description="Numero della tappa")
    status: Literal["todo", "doing", "done"]
    notes: str | None = Field(default=None, description="Cosa è stato fatto o cosa resta difficile")


@tool(args_schema=TopicInput)
async def study_topic_update(path_id: int, topic_idx: int, status: str, notes: str | None = None) -> str:
    """Aggiorna lo stato di una tappa (fatta → passa alla successiva)."""
    if _study is None:
        return "Studio non disponibile."
    ok = await _study.set_topic(_turn().user_id, path_id, topic_idx, status, notes)
    _turn().study_changed = True
    return "Tappa aggiornata." if ok else "Percorso o tappa non trovati."


class Card(BaseModel):
    front: str = Field(description="Domanda breve e precisa (una sola cosa)")
    back: str = Field(description="Risposta corretta, breve; un esempio se aiuta")


class CardsInput(BaseModel):
    path_id: int
    cards: list[Card] = Field(description="3-10 schede sulla tappa in corso")


@tool(args_schema=CardsInput)
async def study_cards_add(path_id: int, cards: list[Card]) -> str:
    """Aggiunge schede di ripasso al percorso (da ripassare già oggi, poi a intervalli crescenti)."""
    if _study is None:
        return "Studio non disponibile."
    pairs = [(c.front, c.back) if hasattr(c, "front") else (c["front"], c["back"]) for c in cards]
    try:
        n = await _study.add_cards(_turn().user_id, path_id, pairs, _today())
    except KeyError:
        return "Percorso non trovato."
    _turn().study_changed = True
    return f"{n} schede aggiunte."


@tool
async def study_due(path_id: int | None = None) -> str:
    """Schede da ripassare oggi (con la risposta: NON mostrarla subito, fai il quiz una domanda alla volta)."""
    if _study is None:
        return "Studio non disponibile."
    cards = await _study.due(_turn().user_id, _today(), path_id)
    if not cards:
        return "Nessuna scheda da ripassare oggi."
    return f"{len(cards)} schede da ripassare:\n" + "\n".join(
        f"- card_id={c['id']} · {c['subject']} · scatola {c['box']} · D: {c['front']} · R (nascosta): {c['back']}"
        for c in cards)


@tool
async def study_review(card_id: int, correct: bool) -> str:
    """Registra l'esito di una scheda del quiz: giusta → ripasso più in là, sbagliata → si ricomincia."""
    if _study is None:
        return "Studio non disponibile."
    res = await _study.review(_turn().user_id, card_id, correct, _today())
    _turn().study_changed = True
    if not res:
        return "Scheda non trovata."
    return f"Registrato: prossimo ripasso il {res['due']} (scatola {res['box']}/5)."


@tool
async def study_path_archive(path_id: int) -> str:
    """Chiude un percorso di studio (non compare più nei ripassi)."""
    if _study is None:
        return "Studio non disponibile."
    ok = await _study.archive(_turn().user_id, path_id)
    _turn().study_changed = True
    return "Percorso archiviato." if ok else "Percorso non trovato."


class StudyDeleteInput(BaseModel):
    path_id: int
    what: Literal["path", "topic", "card"] = Field(description="path = percorso intero (tappe e schede), "
                                                   "topic = una tappa, card = una scheda")
    topic_idx: int | None = Field(default=None, description="Numero della tappa, se what='topic'")
    card_id: int | None = Field(default=None, description="card_id della scheda (da study_due), se what='card'")


@tool(args_schema=StudyDeleteInput)
async def study_delete(path_id: int, what: str, topic_idx: int | None = None, card_id: int | None = None) -> str:
    """Elimina per sempre un percorso di studio, una tappa o una scheda. Solo se l'utente chiede esplicitamente
    di eliminare/cancellare/togliere; per mettere in pausa un percorso usa study_path_archive.
    Il percorso intero chiede conferma nell'app."""
    if _study is None:
        return "Studio non disponibile."
    t = _turn()
    if not DELETE_WORDS.search(t.user_text or ""):
        return "NON eliminato: l'utente non ha chiesto di eliminare. Chiedi prima se vuole davvero cancellarlo."
    uid = t.user_id
    if what == "card":
        ok = card_id is not None and await _study.delete_card(uid, card_id)
        t.study_changed = True
        return "Scheda eliminata." if ok else "Scheda non trovata."
    if what == "topic":
        ok = topic_idx is not None and await _study.delete_topic(uid, path_id, topic_idx)
        t.study_changed = True
        return "Tappa eliminata (le successive sono state rinumerate)." if ok else "Percorso o tappa non trovati."
    path = next((p for p in await _study.paths(uid, active_only=False) if p["id"] == path_id), None)
    if path is None:
        return "Percorso non trovato."
    from . import assistant_tools as at
    if at._actions is None:
        return "Eliminazione non disponibile."
    study, hub_notify = _study, _on_deleted

    async def execute():
        ok = await study.delete_path(uid, path_id)
        if ok and hub_notify is not None:
            await hub_notify(uid)
        return {"status": "done" if ok else "failed",
                "message": f"Percorso «{path['subject']}» eliminato" if ok else "Percorso non trovato"}

    return at._propose("study.delete", f"Elimina il percorso «{path['subject']}»",
                       f"{len(path['topics'])} tappe e {path['cards']} schede di ripasso.", execute,
                       ["Si cancellano anche tutte le schede e i progressi del ripasso",
                        "Se vuoi solo metterlo in pausa, chiedi di archiviarlo"], agent="Tutor")


STUDY_TOOLS = [study_delete, study_paths, study_path_create, study_topic_update, study_cards_add, study_due, study_review,
               study_path_archive]
