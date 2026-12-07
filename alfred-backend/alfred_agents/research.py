"""Ricerche approfondite sul web: Alfred lavora qualche minuto in background e torna con un rapporto citato.

Il ciclo (DeepResearcher.run):
1. PIANO      — il modello scompone la domanda in 3-6 ricerche mirate (JSON).
2. CERCA      — Tavily, profondità "advanced", con il testo delle pagine; si tolgono i doppioni.
3. LEGGI      — per ogni gruppo di pagine il modello estrae i fatti utili con il numero della fonte [n].
4. RIFLETTI   — il modello guarda gli appunti: se manca qualcosa di importante propone 1-3 ricerche in più
                (un solo giro in più, per tenere tempi e costi sotto controllo).
5. SCRIVI     — rapporto in markdown, in italiano: sintesi in testa, sezioni, citazioni [n], elenco delle fonti.

Consegna (service.deliver_research): notifica sul telefono, card in chat che apre il rapporto, testo in cronologia
(così si possono fare domande di approfondimento). Se l'utente l'ha chiesto, il rapporto si salva anche come file
sul server: progetti/<utente>/ricerche/<data>-<titolo>.md, oppure dentro un progetto dell'Officina.

Limiti: una ricerca alla volta per utente, al massimo RESEARCH_MAX_PER_DAY al giorno; ogni fase ha un tetto di
pagine e di caratteri. Niente dati personali nelle ricerche: le query le scrive il modello dalla domanda.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Awaitable, Callable

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .tools import _turn

log = logging.getLogger(__name__)

TAVILY_SEARCH = "https://api.tavily.com/search"
MAX_QUERIES = 6
MAX_EXTRA_QUERIES = 3
RESULTS_PER_QUERY = 5
MAX_SOURCES = 14
MAX_SOURCES_DEEP = 20           # con il deep web: banche dati e siti esplorati, oltre al web
PAGE_CHARS = 6000
BATCH = 4                       # pagine lette insieme in una chiamata al modello
DEPTHS = {"rapida": (3, False), "normale": (5, True), "approfondita": (6, True)}   # (query, secondo giro)

SCHEMA = """
CREATE TABLE IF NOT EXISTS researches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, question TEXT NOT NULL, depth TEXT NOT NULL,
  status TEXT NOT NULL, phase TEXT, title TEXT, summary TEXT, report TEXT, sources TEXT, error TEXT,
  save_file INTEGER NOT NULL DEFAULT 0, project_id INTEGER, file_path TEXT,
  created INTEGER NOT NULL, finished INTEGER, deep_web INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS researches_user ON researches(user_id, created);
"""


def _now() -> int:
    return int(time.time() * 1000)


# --------------------------------------------------------------------------- archivio
class ResearchStore:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        cur = await self.db.execute("PRAGMA table_info(researches)")
        if "deep_web" not in {r[1] for r in await cur.fetchall()}:     # tabelle create prima del deep web
            await self.db.execute("ALTER TABLE researches ADD COLUMN deep_web INTEGER NOT NULL DEFAULT 0")
        # ricerche rimaste a metà per un riavvio: chiuse con un errore chiaro
        await self.db.execute("UPDATE researches SET status='failed', error='Interrotta da un riavvio del server', "
                              "finished=? WHERE status IN ('queued','running')", (_now(),))
        await self.db.commit()

    async def create(self, uid: str, question: str, depth: str, save_file: bool, project_id: int | None,
                     deep_web: bool = False) -> int:
        cur = await self.db.execute(
            "INSERT INTO researches(user_id, question, depth, status, phase, save_file, project_id, created, deep_web) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (uid, question[:1000], depth, "queued", "in coda", int(save_file),
                                           project_id, _now(), int(deep_web)))
        await self.db.commit()
        return cur.lastrowid

    async def update(self, rid: int, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        await self.db.execute(f"UPDATE researches SET {cols} WHERE id=?", (*fields.values(), rid))
        await self.db.commit()

    async def get(self, uid: str, rid: int) -> dict | None:
        cur = await self.db.execute("SELECT * FROM researches WHERE id=? AND user_id=?", (rid, uid))
        row = await cur.fetchone()
        return self._row(cur, row) if row else None

    async def list(self, uid: str, limit: int = 50) -> list[dict]:
        cur = await self.db.execute("SELECT * FROM researches WHERE user_id=? ORDER BY created DESC LIMIT ?",
                                    (uid, limit))
        return [self._row(cur, r) for r in await cur.fetchall()]

    async def running(self, uid: str) -> dict | None:
        cur = await self.db.execute("SELECT * FROM researches WHERE user_id=? AND status IN ('queued','running') "
                                    "ORDER BY created DESC LIMIT 1", (uid,))
        row = await cur.fetchone()
        return self._row(cur, row) if row else None

    async def count_today(self, uid: str, tz_start_ms: int) -> int:
        cur = await self.db.execute("SELECT count(*) FROM researches WHERE user_id=? AND created>=?",
                                    (uid, tz_start_ms))
        return (await cur.fetchone())[0]

    async def delete(self, uid: str, rid: int) -> bool:
        cur = await self.db.execute("DELETE FROM researches WHERE id=? AND user_id=? AND status NOT IN "
                                    "('queued','running')", (rid, uid))
        await self.db.commit()
        return cur.rowcount > 0

    @staticmethod
    def _row(cur, row) -> dict:
        d = {c[0]: row[i] for i, c in enumerate(cur.description)}
        d["sources"] = json.loads(d["sources"]) if d.get("sources") else []
        d["save_file"] = bool(d.get("save_file"))
        d["deep_web"] = bool(d.get("deep_web"))
        return d

    @staticmethod
    def app_item(r: dict, with_report: bool = False) -> dict:
        out = {"id": r["id"], "question": r["question"], "depth": r["depth"], "status": r["status"],
               "phase": r["phase"], "title": r["title"], "summary": r["summary"], "error": r["error"],
               "filePath": r["file_path"], "created": r["created"], "finished": r["finished"],
               "sources": len(r["sources"]), "deepWeb": r.get("deep_web", False)}
        if with_report:
            out["report"] = r["report"]
            out["sourceList"] = r["sources"]
        return out


# --------------------------------------------------------------------------- web
@dataclass
class Source:
    n: int
    url: str
    title: str
    content: str
    kind: str = "web"          # web · openalex · arxiv · pubmed · leggi · crawl


async def tavily_search(client: httpx.AsyncClient, key: str, query: str) -> list[dict]:
    r = await client.post(TAVILY_SEARCH, headers={"Authorization": f"Bearer {key}"}, json={
        "query": query[:300], "search_depth": "advanced", "max_results": RESULTS_PER_QUERY,
        "include_raw_content": True, "include_answer": False})
    r.raise_for_status()
    return r.json().get("results") or []


def clean_page(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text or "")            # immagini markdown
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:PAGE_CHARS]


def merge_results(results: list[list[dict]], already: set[str]) -> list[dict]:
    """Unisce i risultati delle ricerche alternandoli (il primo di ogni query, poi il secondo…), senza doppioni."""
    out, seen = [], set(already)
    for rank in range(RESULTS_PER_QUERY):
        for res in results:
            if rank < len(res):
                x = res[rank]
                url = (x.get("url") or "").split("#")[0]
                if url.startswith("https://") and url not in seen:
                    seen.add(url)
                    out.append(x)
    return out


# --------------------------------------------------------------------------- modello
PLAN = """Sei il ricercatore di Alfred. Oggi è {today}. Scomponi la domanda dell'utente in {n} ricerche web mirate,
complementari (aspetti diversi, non riformulazioni), in italiano o in inglese se le fonti migliori sono in inglese.
Aggiungi l'anno quando conta l'attualità. Rispondi SOLO con JSON:
{{"title": "titolo breve del rapporto", "queries": ["...", "..."]}}"""

DEEP_PLAN = """Sei il ricercatore di Alfred. Oggi è {today}. Ricerca nel "deep web": oltre al web normale puoi
interrogare banche dati specializzate ed esplorare a fondo al massimo 2 siti.
1. Scomponi la domanda in {n} ricerche mirate e complementari (aggiungi l'anno quando conta l'attualità). Per le
   banche dati scientifiche le prime due ricerche funzionano meglio in inglese e con termini tecnici.
2. Scegli le banche dati utili (anche nessuna), tra:
{databases}
3. Indica fino a 2 siti da esplorare SOLO se un sito preciso e autorevole contiene probabilmente le risposte
   (documentazione di un produttore, sito di un ente, di un comune), con l'indirizzo completo https e cosa cercare.
Rispondi SOLO con JSON:
{{"title": "...", "queries": ["..."], "databases": ["pubmed"], "sites": [{{"url": "https://...", "instructions": "..."}}]}}"""

READ = """Leggi le pagine numerate e prendi appunti utili per rispondere alla domanda: fatti, numeri con unità e
date, posizioni diverse, limiti. Ogni appunto finisce con la fonte, es. [3]. Niente fatti che non sono nelle pagine.
Se una pagina non c'entra, ignorala. Elenco puntato, al massimo 12 punti per pagina."""

REFLECT = """Ecco la domanda e gli appunti raccolti finora. Manca qualcosa di importante per rispondere bene (un
aspetto non coperto, dati vecchi, una sola fonte su un punto chiave)? Proponi al massimo {n} nuove ricerche web
mirate, oppure nessuna se basta. Rispondi SOLO con JSON: {{"queries": ["..."]}}"""

WRITE = """Scrivi il rapporto finale in italiano, in markdown, per una persona competente ma non esperta del tema.
Struttura:
# <titolo>
**In breve:** 3-5 frasi con la risposta e i numeri chiave.
## <sezioni tematiche> (3-6), con fatti citati [n] subito dopo ogni affermazione presa dagli appunti
## Punti incerti o discordanti (solo se ce ne sono)
## Fonti — NON scriverla: la aggiungo io.
Regole: usa SOLO gli appunti; ogni numero e ogni fatto ha la sua citazione [n]; se le fonti non bastano, dillo;
quando ci sono studi scientifici o testi di legge, dai loro più peso che alle pagine web e dillo (es. "uno studio
del 2024 [5]…"); un singolo studio non è una certezza;
niente consigli medici, legali o finanziari personali; 600-1500 parole. Oggi è {today}."""


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


def _text(content) -> str:
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


KIND_LABEL = {"openalex": "studio · OpenAlex", "arxiv": "preprint · arXiv", "pubmed": "studio · PubMed",
              "leggi": "fonte ufficiale", "crawl": "sito esplorato"}


def sources_md(sources: list[Source]) -> str:
    return "## Fonti\n\n" + "\n".join(
        f"{s.n}. [{s.title or s.url}]({s.url})" + (f" — {KIND_LABEL[s.kind]}" if s.kind in KIND_LABEL else "")
        for s in sources)


def summary_of(report: str) -> str:
    m = re.search(r"\*\*In breve:?\*\*:?\s*(.+?)(?:\n\n|\n#)", report or "", re.S)
    text = m.group(1) if m else re.sub(r"^#.*\n", "", report or "").strip()
    text = re.sub(r"\[\d+(?:,\s*\d+)*\]", "", " ".join(text.split()))
    return text[:400]


Progress = Callable[[str], Awaitable[None]]


@dataclass
class ResearchResult:
    title: str
    report: str
    sources: list[Source] = field(default_factory=list)


class DeepResearcher:
    def __init__(self, llm, api_key: str | None = None, http: Callable[[], httpx.AsyncClient] | None = None):
        self.llm = llm
        self.key = api_key or os.getenv("TAVILY_API_KEY", "")
        self.http = http or (lambda: httpx.AsyncClient(timeout=60))

    async def _ask(self, system: str, user: str) -> str:
        return _text((await self.llm.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])).content)

    async def _search_all(self, client, queries: list[str]) -> list[list[dict]]:
        async def one(q):
            try:
                return await tavily_search(client, self.key, q)
            except httpx.HTTPError as e:
                log.warning("Ricerca %r fallita: %s", q, e)
                return []
        return await asyncio.gather(*(one(q) for q in queries))

    async def _read(self, question: str, sources: list[Source]) -> list[str]:
        notes = []
        for i in range(0, len(sources), BATCH):
            chunk = sources[i:i + BATCH]
            pages = "\n\n".join(f"=== [{s.n}] {s.title} ({s.url})\n{s.content}" for s in chunk)
            notes.append(await self._ask(READ, f"Domanda: {question}\n\n{pages}"))
        return notes

    async def run(self, question: str, depth: str = "normale", progress: Progress | None = None,
                  today: str | None = None, deep_web: bool = False) -> ResearchResult:
        if not self.key:
            raise RuntimeError("Ricerca web non disponibile: manca TAVILY_API_KEY sul server")
        n_queries, second_round = DEPTHS.get(depth, DEPTHS["normale"])
        today = today or datetime.now().strftime("%d/%m/%Y")
        step = progress or (lambda _p: asyncio.sleep(0))
        cap = MAX_SOURCES_DEEP if deep_web else MAX_SOURCES

        await step("preparo il piano")
        if deep_web:
            from .deepweb import describe_databases
            plan = _json(await self._ask(DEEP_PLAN.format(today=today, n=n_queries, databases=describe_databases()),
                                         question))
        else:
            plan = _json(await self._ask(PLAN.format(today=today, n=n_queries), question))
        queries = [q for q in plan.get("queries") or [] if isinstance(q, str) and q.strip()][:MAX_QUERIES] or [question]
        title = (plan.get("title") or question)[:120]

        sources: list[Source] = []
        async with self.http() as client:
            deep_found: list[dict] = []
            if deep_web:
                from . import deepweb
                dbs = [d for d in plan.get("databases") or [] if d in deepweb.SEARCHERS][:3]
                sites = [s for s in plan.get("sites") or [] if isinstance(s, dict)][:2]
                if dbs:
                    await step("consulto le banche dati (" + ", ".join(dbs) + ")")
                    deep_found += merge_results(await deepweb.search_databases(client, dbs, queries), set())
                if sites:
                    await step("esploro " + ", ".join(re.sub(r"^https?://", "", s["url"]).split("/")[0]
                                                      for s in sites if s.get("url")))
                    deep_found += merge_results(await deepweb.crawl_sites(client, sites),
                                                {x["url"] for x in deep_found})
                deep_found = deep_found[:cap // 2]       # metà spazio alle fonti profonde, metà al web
            await step(f"cerco sul web ({len(queries)} ricerche)")
            web = merge_results(await self._search_all(client, queries), {x["url"] for x in deep_found})
            found = (deep_found + web)[:cap]
            sources = [Source(i + 1, x["url"], (x.get("title") or "").strip(),
                              clean_page(x.get("raw_content") or x.get("content") or ""), x.get("kind", "web"))
                       for i, x in enumerate(found)]
            if not sources:
                raise RuntimeError("Nessun risultato utile sul web per questa domanda")
            await step(f"leggo {len(sources)} fonti")
            notes = await self._read(question, sources)

            if second_round and len(sources) < cap:
                await step("controllo cosa manca")
                more = _json(await self._ask(REFLECT.format(n=MAX_EXTRA_QUERIES),
                                             f"Domanda: {question}\n\nAppunti:\n" + "\n".join(notes)))
                extra = [q for q in more.get("queries") or [] if isinstance(q, str) and q.strip()][:MAX_EXTRA_QUERIES]
                if extra:
                    await step(f"approfondisco ({len(extra)} ricerche)")
                    new = merge_results(await self._search_all(client, extra), {s.url for s in sources})
                    new = new[:cap - len(sources)]
                    start = len(sources)
                    added = [Source(start + i + 1, x["url"], (x.get("title") or "").strip(),
                                    clean_page(x.get("raw_content") or x.get("content") or ""))
                             for i, x in enumerate(new)]
                    if added:
                        sources += added
                        notes += await self._read(question, added)

        await step("scrivo il rapporto")
        report = await self._ask(WRITE.format(today=today),
                                 f"Domanda: {question}\nTitolo suggerito: {title}\n\nAppunti (con le fonti):\n"
                                 + "\n\n".join(notes))
        report = re.sub(r"\n#+\s*Fonti[\s\S]*$", "", report.strip())       # le fonti le metto io, verificate
        used = {int(n) for n in re.findall(r"\[(\d+)\]", report)}
        cited = [s for s in sources if s.n in used] or sources
        report = f"{report}\n\n{sources_md(cited)}\n"
        m = re.match(r"#\s+(.+)", report)
        return ResearchResult(m.group(1).strip() if m else title, report, cited)


# --------------------------------------------------------------------------- avvio in background
class ResearchRunner:
    """Avvia le ricerche come task asyncio, aggiorna l'archivio e chiama `deliver` alla fine."""

    def __init__(self, store: ResearchStore, researcher: DeepResearcher, deliver: Callable[[str, dict], Awaitable[None]],
                 notify_progress: Callable[[str, dict], Awaitable[None]] | None = None, max_per_day: int = 5):
        self.store, self.researcher, self.deliver = store, researcher, deliver
        self.notify_progress = notify_progress
        self.max_per_day = max_per_day
        self.tasks: dict[int, asyncio.Task] = {}

    async def start(self, uid: str, question: str, depth: str, save_file: bool, project_id: int | None,
                    day_start_ms: int, deep_web: bool = False) -> tuple[int | None, str]:
        busy = await self.store.running(uid)
        if busy:
            return None, f"C'è già una ricerca in corso («{busy['question'][:60]}»): aspetta che finisca."
        if await self.store.count_today(uid, day_start_ms) >= self.max_per_day:
            return None, f"Oggi hai già fatto {self.max_per_day} ricerche approfondite: riprova domani."
        rid = await self.store.create(uid, question, depth, save_file, project_id, deep_web)
        self.tasks[rid] = asyncio.create_task(self._run(uid, rid, question, depth, deep_web))
        return rid, "ok"

    async def _phase(self, uid: str, rid: int, phase: str) -> None:
        await self.store.update(rid, status="running", phase=phase)
        if self.notify_progress is not None:
            r = await self.store.get(uid, rid)
            if r:
                await self.notify_progress(uid, r)

    async def _run(self, uid: str, rid: int, question: str, depth: str, deep_web: bool = False) -> None:
        try:
            kw = {"deep_web": True} if deep_web else {}
            res = await self.researcher.run(question, depth, progress=lambda p: self._phase(uid, rid, p), **kw)
            await self.store.update(rid, status="done", phase="pronta", title=res.title, report=res.report,
                                    summary=summary_of(res.report),
                                    sources=json.dumps([{"n": s.n, "url": s.url, "title": s.title, "kind": s.kind}
                                                        for s in res.sources], ensure_ascii=False),
                                    finished=_now())
        except Exception as e:  # noqa: BLE001
            log.exception("Ricerca %s fallita", rid)
            await self.store.update(rid, status="failed", phase="non riuscita", error=str(e)[:300], finished=_now())
        finally:
            self.tasks.pop(rid, None)
        r = await self.store.get(uid, rid)
        if r:
            try:
                await self.deliver(uid, r)
            except Exception:  # noqa: BLE001
                log.exception("Ricerca %s: consegna fallita", rid)


# --------------------------------------------------------------------------- tool
_runner: ResearchRunner | None = None


def configure(runner: ResearchRunner | None) -> None:
    global _runner
    _runner = runner


class ResearchInput(BaseModel):
    question: str = Field(description="La domanda di ricerca completa, con il contesto utile (senza dati personali)")
    depth: str = Field(default="normale", description="rapida (3 ricerche), normale (5 + approfondimento), "
                                                       "approfondita (6 + approfondimento)")
    save_file: bool = Field(default=False, description="True se l'utente chiede di salvare il rapporto come file "
                                                       "sul server")
    project_id: int | None = Field(default=None, description="Progetto dell'Officina in cui salvare il rapporto, "
                                                              "se la ricerca è per un progetto")
    deep_web: bool = Field(default=False, description="True se l'utente chiede una ricerca nel DEEP WEB: oltre al "
                                                      "web interroga banche dati (OpenAlex, arXiv, PubMed, leggi) "
                                                      "ed esplora a fondo i siti più pertinenti")


@tool(args_schema=ResearchInput)
async def deep_research(question: str, depth: str = "normale", save_file: bool = False,
                        project_id: int | None = None, deep_web: bool = False) -> str:
    """Avvia una RICERCA APPROFONDITA sul web in background (qualche minuto): piano, decine di pagine lette, rapporto
    con le fonti. Usala solo quando l'utente chiede esplicitamente una ricerca approfondita, un'analisi o un
    rapporto su un tema; per una domanda veloce usa web_search. Il rapporto arriva con una notifica e una card in
    chat; con save_file=True finisce anche come file sul server (o nel progetto, con project_id)."""
    if _runner is None:
        return "Ricerche approfondite non disponibili su questo server."
    t = _turn()
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(t.tz))
    day_start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    depth = depth if depth in DEPTHS else "normale"
    rid, msg = await _runner.start(t.user_id, question.strip(), depth, save_file, project_id, day_start,
                                   deep_web=deep_web)
    if rid is None:
        return msg
    where = " e la salvo come file sul server" if save_file else ""
    deep = ", deep web: banche dati e siti esplorati" if deep_web else ""
    return (f"Ricerca avviata (id {rid}, {depth}{deep}). Dura qualche minuto: ti avviso quando è pronta{where}. "
            "Dillo all'utente in una frase, senza anticipare risultati.")
