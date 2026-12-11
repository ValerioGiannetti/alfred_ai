"""Istruzione: percorsi di studio, lezioni, schede di ripasso, esercizi e quiz, modalità ripasso, PDF del corso.

- Percorso: materia, obiettivo, livello, per chi (tu o un figlio), tappe con stato.
- Lezione: per ogni tappa il Tutor scrive la spiegazione (markdown), i punti chiave e le fonti.
- Schede domanda/risposta in 5 "scatole": giusta → scatola dopo (ripasso più distante), sbagliata → scatola 1.
  Intervalli: 1, 2, 4, 8, 16 giorni. Le schede da ripassare oggi finiscono nel briefing del mattino.
- Esercizi: quiz a scelta multipla (anche vero/falso) ed esercizi aperti con la soluzione, legati a una tappa.
  Seguono le stesse scatole delle schede, così gli esercizi sbagliati tornano.
- Ripasso (`start_session` / `answer` / `finish_session`): modalità oggi, tutto, errori, esame; a fine sessione
  un rapporto con punteggio, voto, tappe deboli e i loro punti chiave da rileggere.
- PDF del corso e schede di esercizi stampabili: study_pdf.py, generati al volo da questi dati.
Le tabelle sono per utente: ogni membro della famiglia ha i suoi percorsi.
"""
from __future__ import annotations

import json
import random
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
CREATE TABLE IF NOT EXISTS study_lessons (
  path_id INTEGER NOT NULL, topic_idx INTEGER NOT NULL, body TEXT NOT NULL, key_points TEXT NOT NULL,
  sources TEXT NOT NULL, updated INTEGER NOT NULL, PRIMARY KEY(path_id, topic_idx));
CREATE TABLE IF NOT EXISTS study_exercises (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, path_id INTEGER NOT NULL, topic_idx INTEGER,
  kind TEXT NOT NULL, question TEXT NOT NULL, options TEXT, answer_index INTEGER, solution TEXT NOT NULL,
  explanation TEXT, difficulty INTEGER NOT NULL DEFAULT 2, box INTEGER NOT NULL DEFAULT 1, due TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, right INTEGER NOT NULL DEFAULT 0, last_correct INTEGER);
CREATE INDEX IF NOT EXISTS study_ex_path ON study_exercises(path_id, topic_idx);
CREATE TABLE IF NOT EXISTS study_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, path_id INTEGER, mode TEXT NOT NULL,
  started INTEGER NOT NULL, finished INTEGER, total INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0,
  report TEXT);
CREATE TABLE IF NOT EXISTS study_answers (
  session_id INTEGER NOT NULL, item TEXT NOT NULL, item_id INTEGER NOT NULL, topic_idx INTEGER,
  correct INTEGER NOT NULL, ts INTEGER NOT NULL, PRIMARY KEY(session_id, item, item_id));
"""

MODES = {
    "oggi": "le schede e gli esercizi da ripassare oggi",
    "tutto": "tutto il percorso (o le tappe scelte), mescolato",
    "errori": "solo quello che hai sbagliato o non sai ancora bene",
    "esame": "simulazione d'esame: solo quiz ed esercizi, con il tempo e il voto alla fine",
}
SESSION_LIMIT = 40
EXAM_ITEMS = 15
WEAK = 0.7     # sotto il 70% di risposte giuste una tappa è "da ripassare"


class Study:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        cur = await self.db.execute("PRAGMA table_info(study_cards)")
        if "topic_idx" not in {r[1] for r in await cur.fetchall()}:   # schede legate a una tappa (facoltativo)
            await self.db.execute("ALTER TABLE study_cards ADD COLUMN topic_idx INTEGER")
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
        """Elimina per sempre il percorso con tappe, schede, lezioni ed esercizi (archive lo nasconde soltanto)."""
        if not await self._owns(uid, pid):
            return False
        await self.db.execute("DELETE FROM study_cards WHERE path_id=?", (pid,))
        await self.db.execute("DELETE FROM study_lessons WHERE path_id=?", (pid,))
        await self.db.execute("DELETE FROM study_exercises WHERE path_id=?", (pid,))
        await self.db.execute("DELETE FROM study_answers WHERE session_id IN (SELECT id FROM study_sessions "
                              "WHERE path_id=?)", (pid,))
        await self.db.execute("DELETE FROM study_sessions WHERE path_id=?", (pid,))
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
        await self.db.execute("DELETE FROM study_lessons WHERE path_id=? AND topic_idx=?", (pid, idx))
        await self.db.execute("UPDATE study_lessons SET topic_idx=topic_idx-1 WHERE path_id=? AND topic_idx>?", (pid, idx))
        # schede ed esercizi restano, senza tappa; quelli delle tappe dopo scalano con loro
        for table in ("study_cards", "study_exercises"):
            await self.db.execute(f"UPDATE {table} SET topic_idx=NULL WHERE path_id=? AND topic_idx=?", (pid, idx))
            await self.db.execute(f"UPDATE {table} SET topic_idx=topic_idx-1 WHERE path_id=? AND topic_idx>?", (pid, idx))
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
        cur = await self.db.execute("SELECT id, front, back, box, due, topic_idx FROM study_cards WHERE path_id=? "
                                    "AND user_id=? ORDER BY id LIMIT ?", (pid, uid, limit))
        return [dict(zip(("id", "front", "back", "box", "due", "topic_idx"), r)) for r in await cur.fetchall()]

    async def add_cards(self, uid: str, pid: int, cards: list[tuple[str, str]], today: date,
                        topic_idx: int | None = None) -> int:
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
            await self.db.execute("INSERT INTO study_cards(user_id,path_id,front,back,box,due,topic_idx) "
                                  "VALUES(?,?,?,?,1,?,?)", (uid, pid, front, back, today.isoformat(), topic_idx))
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

    # ------------------------------------------------------------------ lezioni
    async def save_lesson(self, uid: str, pid: int, idx: int, body: str, key_points: list[str],
                          sources: list[str]) -> bool:
        if not await self._owns(uid, pid):
            return False
        c = await self.db.execute("SELECT 1 FROM study_topics WHERE path_id=? AND idx=?", (pid, idx))
        if await c.fetchone() is None:
            return False
        await self.db.execute(
            "INSERT OR REPLACE INTO study_lessons(path_id,topic_idx,body,key_points,sources,updated) VALUES(?,?,?,?,?,?)",
            (pid, idx, body.strip()[:20000], json.dumps([k.strip()[:300] for k in key_points if k.strip()][:12],
                                                         ensure_ascii=False),
             json.dumps([x.strip()[:300] for x in sources if x.strip()][:10], ensure_ascii=False),
             int(time.time() * 1000)))
        await self.db.commit()
        return True

    async def lessons(self, uid: str, pid: int) -> dict[int, dict]:
        if not await self._owns(uid, pid):
            return {}
        cur = await self.db.execute("SELECT topic_idx, body, key_points, sources, updated FROM study_lessons "
                                    "WHERE path_id=? ORDER BY topic_idx", (pid,))
        return {r[0]: {"topic_idx": r[0], "body": r[1], "key_points": json.loads(r[2]), "sources": json.loads(r[3]),
                       "updated": r[4]} for r in await cur.fetchall()}

    # ------------------------------------------------------------------ esercizi e quiz
    async def add_exercises(self, uid: str, pid: int, items: list[dict], today: date) -> tuple[int, list[str]]:
        """Aggiunge quiz ({kind:'quiz', question, options, answer_index, explanation}) ed esercizi aperti
        ({kind:'open', question, solution}). Ritorna (aggiunti, problemi)."""
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        cur = await self.db.execute("SELECT lower(question) FROM study_exercises WHERE path_id=?", (pid,))
        have = {r[0] for r in await cur.fetchall()}
        n, problems = 0, []
        for i, it in enumerate(items, 1):
            q = str(it.get("question") or "").strip()[:1500]
            kind = it.get("kind")
            if not q or q.lower() in have:
                problems.append(f"{i}: domanda vuota o già presente")
                continue
            options, ans = None, None
            if kind == "quiz":
                opts = [str(o).strip()[:300] for o in (it.get("options") or []) if str(o).strip()]
                ans = it.get("answer_index")
                if not 2 <= len(opts) <= 6 or len({o.lower() for o in opts}) != len(opts):
                    problems.append(f"{i}: un quiz vuole da 2 a 6 risposte diverse")
                    continue
                if not isinstance(ans, int) or not 0 <= ans < len(opts):
                    problems.append(f"{i}: answer_index deve indicare una delle risposte (da 0)")
                    continue
                options = json.dumps(opts, ensure_ascii=False)
                solution = str(it.get("solution") or opts[ans]).strip()[:3000]
            elif kind == "open":
                solution = str(it.get("solution") or "").strip()[:3000]
                if not solution:
                    problems.append(f"{i}: un esercizio aperto vuole la soluzione")
                    continue
            else:
                problems.append(f"{i}: kind deve essere quiz o open")
                continue
            have.add(q.lower())
            await self.db.execute(
                "INSERT INTO study_exercises(user_id,path_id,topic_idx,kind,question,options,answer_index,solution,"
                "explanation,difficulty,due) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (uid, pid, it.get("topic_idx"), kind, q, options, ans, solution,
                 (str(it.get("explanation") or "").strip()[:1500] or None),
                 max(1, min(3, int(it.get("difficulty") or 2))), today.isoformat()))
            n += 1
        await self.db.commit()
        return n, problems

    async def exercises(self, uid: str, pid: int, topics: list[int] | None = None) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, topic_idx, kind, question, options, answer_index, solution, explanation, difficulty, box, due, "
            "attempts, right, last_correct FROM study_exercises WHERE path_id=? AND user_id=? ORDER BY topic_idx, id",
            (pid, uid))
        cols = ("id", "topic_idx", "kind", "question", "options", "answer_index", "solution", "explanation",
                "difficulty", "box", "due", "attempts", "right", "last_correct")
        out = []
        for r in await cur.fetchall():
            d = dict(zip(cols, r))
            d["options"] = json.loads(d["options"]) if d["options"] else None
            if topics and d["topic_idx"] not in topics:
                continue
            out.append(d)
        return out

    async def delete_exercise(self, uid: str, ex_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM study_exercises WHERE id=? AND user_id=?", (ex_id, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def exercise_result(self, uid: str, ex_id: int, correct: bool, today: date, advance: bool = True) -> dict | None:
        """Esito di un esercizio: stesse scatole delle schede. advance=False (ripasso extra, esame): una risposta
        giusta non sposta il prossimo ripasso, una sbagliata lo riporta a domani."""
        cur = await self.db.execute("SELECT box, path_id FROM study_exercises WHERE id=? AND user_id=?", (ex_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        box = (min(5, row[0] + 1) if advance else row[0]) if correct else 1
        sets = "box=?, attempts=attempts+1, right=right+?, last_correct=?"
        args: list = [box, int(correct), int(correct)]
        if advance or not correct:
            sets += ", due=?"
            args.append((today + timedelta(days=INTERVALS[box])).isoformat())
        await self.db.execute(f"UPDATE study_exercises SET {sets} WHERE id=?", (*args, ex_id))
        await self._log(uid, "exercise", path_id=row[1], correct=correct)
        await self.db.commit()
        return {"box": box}

    async def _card_answer(self, uid: str, card_id: int, correct: bool, today: date, advance: bool) -> bool:
        if advance:
            return await self.review(uid, card_id, correct, today) is not None
        cur = await self.db.execute("SELECT 1 FROM study_cards WHERE id=? AND user_id=?", (card_id, uid))
        if await cur.fetchone() is None:
            return False
        if not correct:
            await self.db.execute("UPDATE study_cards SET box=1, due=?, reviews=reviews+1, lapses=lapses+1 WHERE id=?",
                                  ((today + timedelta(days=1)).isoformat(), card_id))
        else:
            await self.db.execute("UPDATE study_cards SET reviews=reviews+1 WHERE id=?", (card_id,))
        await self._log(uid, "review", correct=correct, card_id=card_id)
        await self.db.commit()
        return True

    # ------------------------------------------------------------------ modalità ripasso
    async def start_session(self, uid: str, pid: int | None, mode: str, today: date, topics: list[int] | None = None,
                            limit: int | None = None, seed: int | None = None) -> dict:
        """Prepara una sessione di ripasso: schede e/o esercizi mescolati secondo la modalità."""
        if mode not in MODES:
            raise ValueError("modalità non valida")
        if pid is not None and not await self._owns(uid, pid):
            raise KeyError(pid)
        if pid is None and mode != "oggi":
            raise ValueError("serve il percorso")
        rnd = random.Random(seed)
        items: list[dict] = []
        pids = [pid] if pid is not None else [p["id"] for p in await self.paths(uid)]
        subj = {p["id"]: p["subject"] for p in await self.paths(uid, active_only=False)}
        for path in pids:
            cards = [] if mode == "esame" else [
                c for c in await self.cards(uid, path) if not topics or c["topic_idx"] in topics]
            if pid is not None or mode == "oggi":
                exs = await self.exercises(uid, path, topics)
            else:
                exs = []
            lapses = {}
            if mode == "errori":
                cur = await self.db.execute("SELECT id, lapses FROM study_cards WHERE path_id=?", (path,))
                lapses = {r[0]: r[1] for r in await cur.fetchall()}
            for c in cards:
                if mode == "oggi" and c["due"] > today.isoformat():
                    continue
                if mode == "errori" and not (lapses.get(c["id"], 0) > 0 and c["box"] <= 2):
                    continue
                items.append({"type": "card", "id": c["id"], "pathId": path, "subject": subj.get(path, ""),
                              "topicIdx": c["topic_idx"], "front": c["front"], "back": c["back"], "box": c["box"]})
            for e in exs:
                if mode == "oggi" and e["due"] > today.isoformat():
                    continue
                if mode == "errori" and e["last_correct"] != 0:   # sbagliato l'ultima volta
                    continue
                items.append({"type": e["kind"], "id": e["id"], "pathId": path, "subject": subj.get(path, ""),
                              "topicIdx": e["topic_idx"], "question": e["question"], "options": e["options"],
                              "answerIndex": e["answer_index"], "solution": e["solution"],
                              "explanation": e["explanation"], "difficulty": e["difficulty"]})
        if mode == "oggi":
            items.sort(key=lambda x: x.get("box", 1))
        else:
            rnd.shuffle(items)
        n = limit or (EXAM_ITEMS if mode == "esame" else SESSION_LIMIT)
        items = items[:max(1, min(n, 100))]
        cur = await self.db.execute("INSERT INTO study_sessions(user_id,path_id,mode,started,total) VALUES(?,?,?,?,?)",
                                    (uid, pid, mode, int(time.time() * 1000), len(items)))
        await self.db.commit()
        out = {"sessionId": cur.lastrowid, "pathId": pid, "mode": mode, "items": items}
        if mode == "esame":
            out["timeLimitS"] = sum(60 if it["type"] == "quiz" else 240 for it in items)
        return out

    async def answer(self, uid: str, sid: int, item: str, item_id: int, correct: bool, today: date) -> bool:
        cur = await self.db.execute("SELECT mode, finished FROM study_sessions WHERE id=? AND user_id=?", (sid, uid))
        row = await cur.fetchone()
        if row is None or row[1]:
            return False
        advance = row[0] in ("oggi", "errori")
        if item == "card":
            ok = await self._card_answer(uid, item_id, correct, today, advance)
            c = await self.db.execute("SELECT topic_idx FROM study_cards WHERE id=?", (item_id,))
        elif item in ("quiz", "open"):
            ok = await self.exercise_result(uid, item_id, correct, today, advance) is not None
            c = await self.db.execute("SELECT topic_idx FROM study_exercises WHERE id=?", (item_id,))
        else:
            return False
        if not ok:
            return False
        trow = await c.fetchone()
        await self.db.execute("INSERT OR REPLACE INTO study_answers(session_id,item,item_id,topic_idx,correct,ts) "
                              "VALUES(?,?,?,?,?,?)", (sid, item, item_id, trow[0] if trow else None, int(correct),
                                                      int(time.time() * 1000)))
        await self.db.commit()
        return True

    async def finish_session(self, uid: str, sid: int) -> dict | None:
        """Chiude la sessione: punteggio, voto in decimi, risultato per tappa, tappe deboli con i punti chiave."""
        cur = await self.db.execute("SELECT path_id, mode, total, finished, report FROM study_sessions "
                                    "WHERE id=? AND user_id=?", (sid, uid))
        row = await cur.fetchone()
        if row is None:
            return None
        if row[3] and row[4]:
            return json.loads(row[4])
        pid, mode, total = row[0], row[1], row[2]
        cur = await self.db.execute("SELECT topic_idx, correct FROM study_answers WHERE session_id=?", (sid,))
        answers = await cur.fetchall()
        right = sum(a[1] for a in answers)
        if mode != "esame":
            total = len(answers)    # nel ripasso conta ciò che hai fatto; all'esame anche le domande saltate
        per: dict = {}
        for t, c in answers:
            d = per.setdefault(t, [0, 0])
            d[0] += c
            d[1] += 1
        titles, lessons = {}, {}
        if pid is not None:
            c = await self.db.execute("SELECT idx, title FROM study_topics WHERE path_id=?", (pid,))
            titles = dict(await c.fetchall())
            lessons = await self.lessons(uid, pid)
        topics = [{"idx": t, "title": titles.get(t, "Senza tappa") if t is not None else "Senza tappa",
                   "correct": v[0], "total": v[1]} for t, v in sorted(per.items(), key=lambda kv: (kv[0] is None,
                                                                                               kv[0] or 0))]
        weak = [dict(x, keyPoints=(lessons.get(x["idx"]) or {}).get("key_points", []))
                for x in topics if x["total"] >= 2 and x["correct"] / x["total"] < WEAK]
        rep = {"sessionId": sid, "pathId": pid, "mode": mode, "total": total, "correct": right,
               "unanswered": max(0, total - len(answers)), "percent": round(100 * right / total) if total else 0,
               "grade": round(10 * right / total, 1) if total and mode == "esame" else None,
               "topics": topics, "weak": weak}
        await self.db.execute("UPDATE study_sessions SET finished=?, total=?, correct=?, report=? WHERE id=?",
                              (int(time.time() * 1000), total, right, json.dumps(rep, ensure_ascii=False), sid))
        await self.db.commit()
        return rep

    async def sessions(self, uid: str, pid: int, limit: int = 10) -> list[dict]:
        cur = await self.db.execute("SELECT report FROM study_sessions WHERE user_id=? AND path_id=? AND finished "
                                    "IS NOT NULL ORDER BY id DESC LIMIT ?", (uid, pid, limit))
        out = []
        for (r,) in await cur.fetchall():
            d = json.loads(r)
            d.pop("weak", None)
            out.append(d)
        return out

    async def pdf(self, uid: str, pid: int, kind: str = "corso", solutions: bool = True,
                  topics: list[int] | None = None, today: date | None = None) -> tuple[str, bytes] | None:
        """PDF del corso o scheda di esercizi (study_pdf.py), generato al volo. None se il percorso non è tuo."""
        from . import study_pdf
        path = next((x for x in await self.paths(uid, active_only=False) if x["id"] == pid), None)
        if path is None:
            return None
        import asyncio
        data = await asyncio.to_thread(study_pdf.build, path, await self.lessons(uid, pid), await self.cards(uid, pid),
                                       await self.exercises(uid, pid), kind, solutions, topics, today)
        return study_pdf.filename(path["subject"], kind), data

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
            exs = await self.exercises(uid, p["id"])
            p["exercises"] = sum(1 for e in exs if e["kind"] == "open")
            p["quizzes"] = sum(1 for e in exs if e["kind"] == "quiz")
            p["ex_due"] = sum(1 for e in exs if e["due"] <= today.isoformat())
            p["ex_wrong"] = sum(1 for e in exs if e["attempts"] and (e["last_correct"] == 0 or e["box"] <= 2))
            ls = await self.lessons(uid, p["id"])
            p["lessons"] = list(ls.values())
            p["sessions"] = await self.sessions(uid, p["id"], 5)
        return {"paths": paths, "due": due, "modes": MODES}

    async def briefing(self, uid: str, today: date) -> dict | None:
        due: dict[str, int] = {}
        for table in ("study_cards", "study_exercises"):   # anche gli esercizi sbagliati tornano nel ripasso
            cur = await self.db.execute(
                f"SELECT p.subject, count(*) FROM {table} c JOIN study_paths p ON p.id=c.path_id "
                "WHERE c.user_id=? AND p.active=1 AND c.due<=? GROUP BY p.subject", (uid, today.isoformat()))
            for subj, n in await cur.fetchall():
                due[subj] = due.get(subj, 0) + n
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
    topic_idx: int | None = Field(default=None, description="Numero della tappa a cui appartengono le schede")


@tool(args_schema=CardsInput)
async def study_cards_add(path_id: int, cards: list[Card], topic_idx: int | None = None) -> str:
    """Aggiunge schede di ripasso al percorso (da ripassare già oggi, poi a intervalli crescenti)."""
    if _study is None:
        return "Studio non disponibile."
    pairs = [(c.front, c.back) if hasattr(c, "front") else (c["front"], c["back"]) for c in cards]
    try:
        n = await _study.add_cards(_turn().user_id, path_id, pairs, _today(), topic_idx)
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


class LessonInput(BaseModel):
    path_id: int
    topic_idx: int = Field(description="Numero della tappa")
    body: str = Field(description="La lezione in markdown: spiegazione chiara, esempi, errori tipici; titoli con ##, "
                                  "elenchi, `codice`, blocchi ``` e tabelle con |. 300-1500 parole")
    key_points: list[str] = Field(description="3-8 punti chiave da ricordare, una riga ciascuno")
    sources: list[str] = Field(default_factory=list, description="Link o titoli delle fonti usate")


@tool(args_schema=LessonInput)
async def study_lesson_save(path_id: int, topic_idx: int, body: str, key_points: list[str],
                            sources: list[str] | None = None) -> str:
    """Salva (o riscrive) la LEZIONE di una tappa: finisce nella sezione Studio, nel ripasso degli errori e nel
    PDF del corso. Usala quando spieghi una tappa o prima di preparare il PDF."""
    if _study is None:
        return "Studio non disponibile."
    ok = await _study.save_lesson(_turn().user_id, path_id, topic_idx, body, key_points, sources or [])
    _turn().study_changed = True
    return "Lezione salvata." if ok else "Percorso o tappa non trovati."


class Exercise(BaseModel):
    kind: Literal["quiz", "open"] = Field(description="quiz = scelta multipla (anche vero/falso con 2 risposte); "
                                                      "open = esercizio aperto con soluzione")
    question: str
    options: list[str] | None = Field(default=None, description="quiz: 2-6 risposte, una sola giusta, "
                                                                "sbagliate plausibili")
    answer_index: int | None = Field(default=None, description="quiz: indice della risposta giusta (da 0)")
    solution: str | None = Field(default=None, description="open: soluzione completa con il procedimento "
                                                           "(markdown); quiz: facoltativa")
    explanation: str | None = Field(default=None, description="Perché è così, in 1-2 righe")
    difficulty: int = Field(default=2, ge=1, le=3, description="1 facile, 2 medio, 3 difficile")


class ExercisesInput(BaseModel):
    path_id: int
    topic_idx: int | None = Field(default=None, description="Tappa a cui appartengono")
    exercises: list[Exercise] = Field(description="Scheda di esercizi: di solito 4-8 quiz e 2-4 esercizi aperti")


@tool(args_schema=ExercisesInput)
async def study_exercises_add(path_id: int, exercises: list[Exercise], topic_idx: int | None = None) -> str:
    """Aggiunge una SCHEDA DI ESERCIZI a una tappa: quiz a scelta multipla ed esercizi aperti con soluzione.
    Si fanno nell'app (modalità ripasso ed esame) o si stampano in PDF."""
    if _study is None:
        return "Studio non disponibile."
    items = [{**(e.model_dump() if hasattr(e, "model_dump") else dict(e)), "topic_idx": topic_idx} for e in exercises]
    try:
        n, problems = await _study.add_exercises(_turn().user_id, path_id, items, _today())
    except KeyError:
        return "Percorso non trovato."
    _turn().study_changed = True
    out = f"{n} esercizi aggiunti."
    if problems:
        out += " Scartati: " + "; ".join(problems[:6]) + ". Correggili e riprova solo quelli."
    return out


class ExListInput(BaseModel):
    path_id: int
    topic_idx: int | None = None
    only_wrong: bool = Field(default=False, description="solo quelli sbagliati o non ancora consolidati")


@tool(args_schema=ExListInput)
async def study_exercises(path_id: int, topic_idx: int | None = None, only_wrong: bool = False) -> str:
    """Quiz ed esercizi di un percorso, con le risposte NASCOSTE (per fare il quiz in chat una domanda alla volta;
    poi study_exercise_result)."""
    if _study is None:
        return "Studio non disponibile."
    exs = await _study.exercises(_turn().user_id, path_id, [topic_idx] if topic_idx else None)
    if only_wrong:
        exs = [e for e in exs if e["attempts"] and (e["last_correct"] == 0 or e["box"] <= 2)]
    if not exs:
        return "Nessun esercizio." + (" Preparane con study_exercises_add." if not only_wrong else "")
    lines = []
    for e in exs[:30]:
        if e["kind"] == "quiz":
            opts = " | ".join(f"{'ABCDEF'[i]}) {o}" for i, o in enumerate(e["options"] or []))
            ans = f"{'ABCDEF'[e['answer_index']]}"
        else:
            opts, ans = "", e["solution"][:300]
        lines.append(f"- exercise_id={e['id']} · tappa {e['topic_idx'] or '-'} · {e['kind']} · D: {e['question']}"
                     + (f" · {opts}" if opts else "") + f" · R (nascosta): {ans} · fatto {e['attempts']} volte, "
                     f"{e['right']} giuste")
    return f"{len(exs)} esercizi:\n" + "\n".join(lines)


class ExResultInput(BaseModel):
    exercise_id: int
    correct: bool


@tool(args_schema=ExResultInput)
async def study_exercise_result(exercise_id: int, correct: bool) -> str:
    """Registra l'esito di un esercizio fatto in chat: sbagliato → torna nel ripasso di domani."""
    if _study is None:
        return "Studio non disponibile."
    res = await _study.exercise_result(_turn().user_id, exercise_id, correct, _today())
    _turn().study_changed = True
    return "Registrato." if res else "Esercizio non trovato."


class ProgressInput(BaseModel):
    path_id: int


@tool(args_schema=ProgressInput)
async def study_progress(path_id: int) -> str:
    """Come vanno i ripassi e le simulazioni d'esame di un percorso: punteggi recenti e tappe deboli."""
    if _study is None:
        return "Studio non disponibile."
    uid = _turn().user_id
    ss = await _study.sessions(uid, path_id, 10)
    if not ss:
        return "Nessuna sessione di ripasso finita su questo percorso."
    lines = []
    agg: dict = {}
    for x in ss:
        lines.append(f"- {MODES.get(x['mode'], x['mode']).split(':')[0]}: {x['correct']}/{x['total']}"
                     + (f", voto {x['grade']}" if x.get("grade") is not None else ""))
        for t in x["topics"]:
            a = agg.setdefault(t["title"], [0, 0])
            a[0] += t["correct"]
            a[1] += t["total"]
    weak = [f"{k} ({v[0]}/{v[1]})" for k, v in agg.items() if v[1] >= 3 and v[0] / v[1] < WEAK]
    return "Ultime sessioni:\n" + "\n".join(lines) + ("\nTappe deboli: " + ", ".join(weak) if weak else "")


class PdfInput(BaseModel):
    path_id: int
    kind: Literal["corso", "esercizi"] = Field(default="corso", description="corso = dispensa completa; "
                                                                           "esercizi = scheda da stampare")
    topics: list[int] | None = Field(default=None, description="Solo queste tappe (vuoto = tutte)")
    solutions: bool = Field(default=True, description="Soluzioni in fondo (false per un compito o una verifica)")


@tool(args_schema=PdfInput)
async def study_pdf(path_id: int, kind: str = "corso", topics: list[int] | None = None, solutions: bool = True) -> str:
    """Prepara il PDF del CORSO (lezioni, punti chiave, schede, esercizi, soluzioni) o una SCHEDA DI ESERCIZI da
    stampare. L'utente lo apre o lo condivide dalla card in chat o dalla sezione Studio."""
    if _study is None:
        return "Studio non disponibile."
    t = _turn()
    path = next((x for x in await _study.paths(t.user_id, active_only=False) if x["id"] == path_id), None)
    if path is None:
        return "Percorso non trovato."
    lessons = await _study.lessons(t.user_id, path_id)
    exs = await _study.exercises(t.user_id, path_id, topics)
    want = [x for x in path["topics"] if not topics or x["idx"] in topics]
    missing = [x["idx"] for x in want if x["idx"] not in lessons]
    if kind == "esercizi" and not exs:
        return "Nessun esercizio su queste tappe: preparali prima con study_exercises_add, poi rifai il PDF."
    t.study_pdf = {"pathId": path_id, "kind": kind, "solutions": solutions, "topics": topics or [],
                   "title": ("Corso: " if kind == "corso" else "Esercizi: ") + path["subject"]}
    out = "PDF pronto: l'utente lo apre dalla card in chat (o da Studio → menu del percorso)."
    if kind == "corso" and missing:
        out += (f" Mancano le lezioni delle tappe {missing}: se l'utente vuole un PDF completo, scrivile con "
                "study_lesson_save e rifai il PDF.")
    return out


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
        t.refused_actions.append("eliminazione")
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

    return await at._propose("study.delete", f"Elimina il percorso «{path['subject']}»",
                       f"{len(path['topics'])} tappe e {path['cards']} schede di ripasso.", execute,
                       ["Si cancellano anche tutte le schede e i progressi del ripasso",
                        "Se vuoi solo metterlo in pausa, chiedi di archiviarlo"], agent="Tutor")


STUDY_TOOLS = [study_delete, study_paths, study_path_create, study_topic_update, study_cards_add, study_due, study_review,
               study_path_archive, study_lesson_save, study_exercises_add, study_exercises, study_exercise_result,
               study_progress, study_pdf]
