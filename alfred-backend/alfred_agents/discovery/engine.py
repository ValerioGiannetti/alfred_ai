"""Motore di scoperta: un ciclo evolutivo guidato da un modello linguistico, come AlphaEvolve in piccolo.

    programma genitore + ispirazioni + resoconto del verificatore
        → il modello propone un programma nuovo (una mutazione: ritocco, idea nuova, ricerca locale, sintesi…)
        → sandbox: il programma gira isolato e restituisce DATI
        → verificatore del problema (codice nostro): punteggio, validità, resoconto
        → archivio con isole (diversità) → si riparte dai migliori, con un po' di caso

Gira in background per ore ("missione"), con un budget di iterazioni e di tempo; si ferma prima se raggiunge
l'obiettivo o se non migliora più. Alla fine: rapporto, programma migliore, grafico dei progressi e i file del
problema (disegni, STL…).
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from . import sandbox
from .problems import Eval, Problem, registry

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, problem TEXT NOT NULL, params TEXT NOT NULL,
  goal TEXT, status TEXT NOT NULL, iterations INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
  best_score REAL, best_id INTEGER, initial_score REAL, reference TEXT, project_id INTEGER, folder TEXT,
  report TEXT, error TEXT, started INTEGER NOT NULL, finished INTEGER);
CREATE TABLE IF NOT EXISTS discovery_programs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, parent_id INTEGER, island INTEGER NOT NULL,
  iteration INTEGER NOT NULL, strategy TEXT, code TEXT NOT NULL, hash TEXT NOT NULL, score REAL NOT NULL,
  valid INTEGER NOT NULL, metrics TEXT, feedback TEXT, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS discovery_programs_run ON discovery_programs(run_id, score);
"""

STRATEGIES = {
    "ritocco": "Fai una modifica MIRATA al genitore: correggi il difetto indicato dal verificatore o ritocca i "
               "parametri che contano di più. Cambia poco, ma cambia qualcosa di sostanziale.",
    "idea_nuova": "Prova un'IDEA STRUTTURALMENTE DIVERSA da quella del genitore (un'altra costruzione, un'altra "
                  "topologia, un altro algoritmo). Il punteggio può peggiorare all'inizio: conta la novità.",
    "ricerca_locale": "Aggiungi dentro solve() una RICERCA LOCALE o un'ottimizzazione numerica (perturbazioni "
                      "casuali con seme fisso, discesa del gradiente, scambi) che parte dalla soluzione del "
                      "genitore e la migliora, restando nel limite di tempo.",
    "sintesi": "COMBINA le idee migliori del genitore e delle ispirazioni in un programma solo.",
    "semplifica": "SEMPLIFICA: togli ciò che non serve, rendi la costruzione più pulita e generale, poi usa il "
                  "tempo risparmiato per migliorare il punteggio.",
}
WEIGHTS = {"ritocco": 0.35, "idea_nuova": 0.15, "ricerca_locale": 0.25, "sintesi": 0.15, "semplifica": 0.10}

SYSTEM = (
    "Sei un ricercatore che scopre soluzioni migliori di quelle note scrivendo PROGRAMMI. Ricevi un problema, un "
    "programma genitore con il resoconto del suo verificatore, e alcune ispirazioni. Scrivi un programma Python "
    "NUOVO e completo che definisce `solve()` e restituisce la soluzione come dati (liste, numeri, dizionari).\n"
    "Regole: solo i moduli math, numpy, itertools, functools, random, heapq, collections, statistics, fractions, "
    "bisect, cmath, operator, decimal; niente file, niente rete, niente nomi che iniziano con '_'; deterministico "
    "(semi fissi); deve finire entro il limite di tempo. Il punteggio lo calcola il verificatore, non tu: non "
    "provare a ingannarlo, rispetta ogni vincolo.\n"
    "Rispondi con una o due frasi sull'idea, poi UN SOLO blocco ```python con il programma completo.")


def _now() -> int:
    return int(time.time() * 1000)


def _hash(code: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", re.sub(r"#.*", "", code)).strip().encode()).hexdigest()


def extract_code(text: str) -> str | None:
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text or "", re.S)
    blocks = [b for b in blocks if "def " in b]
    if not blocks:
        return None
    return max(blocks, key=len).strip() + "\n"


@dataclass
class Program:
    id: int
    island: int
    iteration: int
    code: str
    score: float
    valid: bool
    metrics: dict = field(default_factory=dict)
    feedback: str = ""
    parent_id: int | None = None
    strategy: str | None = None


class DiscoveryStore:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def create(self, uid: str, problem: str, params: dict, goal: str | None, iterations: int,
                     project_id: int | None) -> int:
        cur = await self.db.execute(
            "INSERT INTO discovery_runs(user_id,problem,params,goal,status,iterations,project_id,started) "
            "VALUES(?,?,?,?,?,?,?,?)", (uid, problem, json.dumps(params), goal, "running", iterations, project_id,
                                       _now()))
        await self.db.commit()
        return cur.lastrowid

    async def update(self, rid: int, **kw) -> None:
        if not kw:
            return
        cols = ", ".join(f"{k}=?" for k in kw)
        await self.db.execute(f"UPDATE discovery_runs SET {cols} WHERE id=?", (*kw.values(), rid))
        await self.db.commit()

    async def add(self, rid: int, p: Program, h: str) -> int:
        cur = await self.db.execute(
            "INSERT INTO discovery_programs(run_id,parent_id,island,iteration,strategy,code,hash,score,valid,"
            "metrics,feedback,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, p.parent_id, p.island, p.iteration, p.strategy, p.code, h, p.score, int(p.valid),
             json.dumps(p.metrics, ensure_ascii=False), p.feedback, _now()))
        await self.db.commit()
        return cur.lastrowid

    async def get(self, uid: str, rid: int) -> dict | None:
        cur = await self.db.execute("SELECT * FROM discovery_runs WHERE id=? AND user_id=?", (rid, uid))
        row = await cur.fetchone()
        if not row:
            return None
        return dict(zip([c[0] for c in cur.description], row))

    async def runs(self, uid: str, limit: int = 20) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM discovery_runs WHERE user_id=? ORDER BY id DESC LIMIT ?",
                                    (uid, limit))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in await cur.fetchall()]

    async def running(self, uid: str) -> dict | None:
        cur = await self.db.execute("SELECT id, problem FROM discovery_runs WHERE user_id=? AND status='running'",
                                    (uid,))
        row = await cur.fetchone()
        return {"id": row[0], "problem": row[1]} if row else None

    async def program(self, pid: int) -> dict | None:
        cur = await self.db.execute("SELECT * FROM discovery_programs WHERE id=?", (pid,))
        row = await cur.fetchone()
        return dict(zip([c[0] for c in cur.description], row)) if row else None

    async def history(self, rid: int) -> list[tuple[int, float, int]]:
        cur = await self.db.execute("SELECT iteration, score, valid FROM discovery_programs WHERE run_id=? "
                                    "ORDER BY iteration, id", (rid,))
        return [(r[0], r[1], r[2]) for r in await cur.fetchall()]

    async def mark_interrupted(self) -> None:
        """All'avvio: le missioni rimaste 'running' (server riavviato) si segnano interrotte."""
        await self.db.execute("UPDATE discovery_runs SET status='interrupted', finished=? WHERE status='running'",
                              (_now(),))
        await self.db.commit()


LLM = Callable[[list[dict]], Awaitable[str]]


class Evolution:
    """Una missione: archivio in memoria (e nel database), isole, selezione, mutazioni, valutazione."""

    def __init__(self, problem: Problem, params: dict, llm: LLM, store: DiscoveryStore, rid: int, *,
                 iterations: int = 200, parallel: int = 2, islands: int = 3, max_hours: float = 4.0,
                 patience: int = 120, target: float | None = None, goal: str | None = None, seed: int = 0,
                 progress: Callable[[dict], Awaitable[None]] | None = None):
        self.pb, self.params, self.llm, self.store, self.rid = problem, params, llm, store, rid
        self.iterations, self.parallel, self.n_islands = iterations, parallel, islands
        self.deadline = time.time() + max_hours * 3600
        self.patience, self.target, self.goal = patience, target, goal
        self.rng = random.Random(seed)
        self.progress = progress
        self.islands: list[list[Program]] = [[] for _ in range(islands)]
        self.best: Program | None = None
        self.initial: Program | None = None
        self.seen: dict[str, Program] = {}
        self.failures: list[str] = []
        self.done = 0
        self.last_improve = 0
        self.llm_errors = 0

    # ------------------------------------------------------------------ valutazione
    async def _evaluate(self, code: str) -> Eval:
        res = await asyncio.to_thread(sandbox.run, code, self.pb.entry, self.pb.timeout)
        if not res.get("ok"):
            where = f" (riga {res['line']})" if res.get("line") else ""
            return Eval(-10_000, False, {}, f"il programma non gira{where}: {res.get('error')}")
        try:
            return await asyncio.to_thread(self.pb.evaluate, res["result"], self.params)
        except Exception as e:  # noqa: BLE001  — un verificatore non deve mai rompere la missione
            log.exception("Verificatore %s", self.pb.id)
            return Eval(-10_000, False, {}, f"risultato non verificabile: {type(e).__name__}: {e}"[:300])

    async def _store(self, code: str, ev: Eval, island: int, iteration: int, parent: Program | None,
                     strategy: str | None) -> Program:
        p = Program(0, island, iteration, code, float(ev.score), ev.valid, ev.metrics, ev.feedback,
                    parent.id if parent else None, strategy)
        p.id = await self.store.add(self.rid, p, _hash(code))
        self.islands[island].append(p)
        self.islands[island].sort(key=lambda x: -x.score)
        del self.islands[island][40:]
        self.seen[_hash(code)] = p
        if self.best is None or p.score > self.best.score:
            improved = self.best is not None
            self.best = p
            self.last_improve = iteration
            await self.store.update(self.rid, best_score=p.score, best_id=p.id)
            if improved and self.progress is not None:
                await self.progress({"iteration": iteration, "score": p.score, "feedback": p.feedback})
        return p

    # ------------------------------------------------------------------ selezione e prompt
    def _parent(self, island: int) -> Program:
        isl = self.islands[island] or [self.best]
        r = self.rng.random()
        if r < 0.6:
            return max(self.rng.sample(isl[:8], min(3, len(isl[:8]))), key=lambda x: x.score)
        if r < 0.9:
            return self.rng.choice(isl)
        return self.best

    def _inspirations(self, island: int, parent: Program) -> list[Program]:
        pool = [p for i, isl in enumerate(self.islands) if i != island for p in isl[:3]]
        pool += [p for p in self.islands[island][:6] if p.id != parent.id]
        pool = [p for p in pool if p.id != parent.id and p.valid]
        self.rng.shuffle(pool)
        uniq, ids = [], set()
        for p in sorted(pool[:8], key=lambda x: -x.score):
            if p.id not in ids:
                uniq.append(p)
                ids.add(p.id)
        return uniq[:2]

    def _prompt(self, parent: Program, insp: list[Program], strategy: str) -> list[dict]:
        best = self.best
        lines = [f"## Problema\n{self.pb.describe(self.params)}"]
        if self.goal:
            lines.append(f"## Obiettivo indicato dall'utente\n{self.goal}")
        lines.append(f"## Stato della ricerca\nIterazione {self.done + 1}/{self.iterations}. Miglior punteggio "
                     f"finora: {best.score:.6g} ({'valido' if best.valid else 'non valido'}): {best.feedback}")
        lines.append(f"## Programma genitore (punteggio {parent.score:.6g})\nResoconto del verificatore: "
                     f"{parent.feedback}\n```python\n{parent.code}```")
        for k, p in enumerate(insp, 1):
            code = p.code if len(p.code) < 5000 else p.code[:5000] + "\n# … (troncato)\n"
            lines.append(f"## Ispirazione {k} (punteggio {p.score:.6g}): {p.feedback}\n```python\n{code}```")
        if self.failures:
            lines.append("## Errori recenti da evitare\n" + "\n".join(f"- {f}" for f in self.failures[-4:]))
        lines.append(f"## Cosa fare ora\n{STRATEGIES[strategy]}\nScrivi il programma completo.")
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "\n\n".join(lines)}]

    # ------------------------------------------------------------------ un passo
    async def _step(self, iteration: int) -> None:
        island = iteration % self.n_islands
        parent = self._parent(island)
        strategy = self.rng.choices(list(WEIGHTS), weights=list(WEIGHTS.values()))[0]
        msgs = self._prompt(parent, self._inspirations(island, parent), strategy)
        try:
            text = await self.llm(msgs)
            self.llm_errors = 0
        except Exception as e:  # noqa: BLE001
            self.llm_errors += 1
            log.warning("Scoperta %s: modello non disponibile (%s)", self.rid, str(e)[:200])
            await asyncio.sleep(min(60, 5 * self.llm_errors))
            return
        code = extract_code(text)
        if not code:
            self.failures.append("risposta senza blocco ```python con solve()")
            return
        h = _hash(code)
        if h in self.seen:
            self.failures.append("programma identico a uno già provato: cambia davvero qualcosa")
            return
        ev = await self._evaluate(code)
        if not ev.valid and ev.score <= -10_000:
            self.failures.append(ev.feedback[:200])
        await self._store(code, ev, island, iteration, parent, strategy)

    def _migrate(self) -> None:
        for i in range(self.n_islands):
            src = self.islands[i][:1]
            dst = self.islands[(i + 1) % self.n_islands]
            for p in src:
                if all(p.id != q.id for q in dst):
                    dst.append(p)
                    dst.sort(key=lambda x: -x.score)

    # ------------------------------------------------------------------ missione
    async def run(self, cancel: asyncio.Event | None = None) -> str:
        code0 = self.pb.initial(self.params)
        ev0 = await self._evaluate(code0)
        self.initial = await self._store(code0, ev0, 0, 0, None, "partenza")
        for i in range(1, self.n_islands):
            self.islands[i].append(self.initial)
        await self.store.update(self.rid, initial_score=self.initial.score)
        it = 0
        reason = "budget di iterazioni esaurito"
        while it < self.iterations:
            if cancel is not None and cancel.is_set():
                reason = "fermata su richiesta"
                break
            if time.time() > self.deadline:
                reason = "tempo massimo raggiunto"
                break
            if self.llm_errors >= 8:
                reason = "il modello non risponde più"
                break
            if self.target is not None and self.best.valid and self.best.score >= self.target:
                reason = "obiettivo raggiunto"
                break
            if it - self.last_improve > self.patience:
                reason = f"nessun miglioramento nelle ultime {self.patience} iterazioni"
                break
            batch = list(range(it + 1, min(it + self.parallel, self.iterations) + 1))
            await asyncio.gather(*(self._step(k) for k in batch))
            it = batch[-1]
            self.done = it
            if it % 25 == 0:
                self._migrate()
            await self.store.update(self.rid, done=it)
        return reason


# ---------------------------------------------------------------------------- rapporto
def score_chart(history: list[tuple[int, float, int]], reference: float | None, title: str) -> bytes:
    from PIL import Image, ImageDraw
    W, H, x0, y0, x1, y1 = 900, 420, 70, 40, 880, 370
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    pts_valid = [(i, s) for i, s, v in history if v]
    best, run = [], None
    for i, s, v in history:
        if v and (run is None or s > run):
            run = s
        if run is not None:
            best.append((i, run))
    if not best:
        d.text((x0, y0), "Nessuna soluzione valida trovata", fill=(176, 72, 26))
    else:
        vals = [s for _, s in pts_valid] + ([reference] if reference is not None else [])
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            hi = lo + 1
        n = max(i for i, _, _ in history) or 1

        def P(i, s):
            return x0 + i / n * (x1 - x0), y1 - (s - lo) / (hi - lo) * (y1 - y0)
        d.rectangle([x0, y0, x1, y1], outline=(200, 200, 200))
        for i, s in pts_valid:
            x, y = P(i, s)
            d.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(180, 180, 180))
        d.line([P(i, s) for i, s in best], fill=(232, 119, 46), width=3)
        if reference is not None:
            yr = P(0, reference)[1]
            d.line([x0, yr, x1, yr], fill=(74, 122, 155), width=2)
            d.text((x1 - 170, yr - 16), "riferimento", fill=(74, 122, 155))
        d.text((x0, y1 + 8), "iterazione →", fill=(122, 113, 106))
        d.text((x0 - 60, y0 - 4), f"{hi:.4g}", fill=(122, 113, 106))
        d.text((x0 - 60, y1 - 10), f"{lo:.4g}", fill=(122, 113, 106))
    d.text((x0, 12), title[:90] + " · arancione = migliore finora, grigio = soluzioni valide", fill=(43, 43, 43))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def report_md(run: dict, pb: Problem, params: dict, best: dict | None, reason: str, reference: dict | None,
              files: list[str]) -> str:
    out = [f"# Scoperta: {pb.title}", "",
           f"> Missione {run['id']} · {pb.domain} · {reason} · {run['done']} iterazioni", ""]
    out += ["## Problema", "", pb.describe(params), ""]
    if run.get("goal"):
        out += [f"**Obiettivo dell'utente:** {run['goal']}", ""]
    out += ["## Risultato", ""]
    if best:
        m = json.loads(best.get("metrics") or "{}")
        out.append(f"- **Migliore**: punteggio {best['score']:.6g} ({'valido' if best['valid'] else 'NON valido'}), "
                   f"iterazione {best['iteration']}, strategia «{best.get('strategy') or '-'}»")
        out.append(f"- Partenza: {run.get('initial_score') if run.get('initial_score') is not None else '-'}")
        if reference:
            out.append("- Riferimento: " + ", ".join(f"{k} = {v}" for k, v in reference.items() if v is not None))
        out.append(f"- Verificatore: {best.get('feedback')}")
        if m:
            out += ["", "| Misura | Valore |", "|---|---|"] + [f"| {k} | {v} |" for k, v in m.items()]
        out += ["", "## Programma migliore", "", "```python", best["code"].rstrip(), "```", ""]
    else:
        out.append("Nessun programma valutato.")
    out += ["## Come leggere il risultato", "",
            "Il punteggio è calcolato da un verificatore indipendente (codice di Alfred, non del modello) che "
            "controlla tutti i vincoli. Prima di usarlo davvero: ricontrolla le misure chiave e, per pezzi che "
            "portano carico, considera che è un predimensionamento (modello 2D, materiale ideale).", ""]
    if files:
        out += ["## File", ""] + [f"- `{f}`" for f in files] + [""]
    return "\n".join(out)


def problems_text() -> str:
    return "\n".join(f"- {p.id} ({p.domain}): {p.title} — {p.summary}. Parametri: "
                     + ", ".join(f"{k}={v}" for k, v in p.params.items()) for p in registry().values())
