"""Documenti dell'utente su Google Drive, dati APPOSTA ad Alfred: la Biblioteca personale e «Da analizzare».

Su Drive l'utente crea (o fa creare ad Alfred, con conferma) la cartella **Alfred** con dentro:
- **Biblioteca**: manuali, libri, appunti, normative… Ogni qualche ora Alfred legge i file nuovi o cambiati, li
  divide in pezzi e li indicizza (Qdrant, collection `user_library`, filtrata per utente). Gli esperti li cercano
  con `cerca_nei_miei_documenti` e citano il file con il link.
- **Da analizzare**: contratti, preventivi, lettere… Si leggono **solo su richiesta** («analizza il contratto della
  palestra») con `analizza_documento`, per intero: i documenti lunghi a sezioni, con un riassunto per sezione.

Privacy:
- Permesso `drive.readonly`, ma il codice legge SOLO dentro la cartella "Alfred": niente ricerche nel resto del
  Drive, niente scrittura (tranne creare le cartelle, con conferma).
- Personale: ognuno ha la sua cartella sul suo Drive, e la ricerca filtra sempre per utente.
- Sono file che l'utente dà ai modelli apposta. La sezione Documenti dell'app (documents.py: carta d'identità,
  passaporto…) è un'altra cosa e resta fuori dai modelli: questo modulo non la importa.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
import uuid

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .attachments import AttachmentError, extract_text
from .experts.corpus import chunks

log = logging.getLogger(__name__)

ROOT, LIBRARY, INBOX = "Alfred", "Biblioteca", "Da analizzare"
COLLECTION = "user_library"
MAX_BYTES = 30 * 1024 * 1024
MAX_CHARS = 600_000           # ~400 pagine
MAX_PAGES = 400
DIRECT_CHARS = 45_000         # fino a qui il testo va all'esperto così com'è
SECTION_CHARS = 24_000        # oltre: riassunto per sezioni
BATCH = 64
SCHEMA = """
CREATE TABLE IF NOT EXISTS drive_docs (
  user_id TEXT NOT NULL, file_id TEXT NOT NULL, name TEXT NOT NULL, path TEXT, mime TEXT, modified TEXT,
  link TEXT, chunks INTEGER DEFAULT 0, status TEXT NOT NULL, error TEXT, updated INTEGER NOT NULL,
  PRIMARY KEY (user_id, file_id));
"""

SECTION_PROMPT = """Sei l'assistente di un esperto che deve analizzare un documento per il suo cliente.
Questa è la SEZIONE {n} di {tot} del documento «{name}».{focus}
Estrai in punti, in italiano, SOLO ciò che c'è scritto (niente supposizioni), con il numero di pagina [p. N] quando
c'è:
- di cosa parla la sezione;
- parti coinvolte, date, durata, rinnovi, scadenze e termini (disdetta, recesso, preavviso);
- importi, costi, penali, interessi, cauzioni;
- obblighi e diritti di ciascuna parte;
- clausole insolite, sbilanciate o da guardare con attenzione (limitazioni di responsabilità, rinnovo tacito,
  foro competente, modifiche unilaterali, esclusive, riservatezza, cessione dei dati…).
Se la sezione non contiene nulla di questo, scrivi in una riga di cosa parla. Massimo 400 parole.

--- TESTO ---
{text}"""


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).strip()


def _point_id(uid: str, file_id: str, i: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"drive:{uid}:{file_id}#{i}"))


class DriveDocs:
    def __init__(self, db, google, client=None, embedder=None, llm=None, users=None,
                 interval_s: float = 3 * 3600, clock=time.time):
        """`google`: GoogleService (drive + auth). `client`/`embedder`: Qdrant e modello di embedding della memoria
        (senza, la Biblioteca non è cercabile ma l'analisi funziona). `llm`: modello per i riassunti per sezione.
        `users`: coroutine che dà gli id degli utenti (store.user_ids)."""
        self.db, self.google = db, google
        self.client, self.embedder, self.llm = client, embedder, llm
        self.users = users
        self.interval_s = interval_s
        self.clock = clock
        self._task: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}
        self.photo = None          # PhotoReader (photo.py): legge i PDF scansionati, collegato in rest_new

    @property
    def searchable(self) -> bool:
        return self.client is not None and self.embedder is not None

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()
        if not self.searchable:
            return
        from qdrant_client import models
        if not await self.client.collection_exists(COLLECTION):
            await self.client.create_collection(
                COLLECTION,
                vectors_config={"dense": models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE)},
                sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)})
            for key in ("user_id", "file_id"):
                await self.client.create_payload_index(COLLECTION, key, models.PayloadSchemaType.KEYWORD)

    # ---------------------------------------------------------------- accesso
    async def can_read(self, uid: str) -> bool:
        from alfred_google.oauth import DRIVE_READ_SCOPE
        return bool(self.google and self.google.enabled) and await self.google.auth.has_scope(uid, DRIVE_READ_SCOPE)

    async def folders(self, uid: str) -> dict[str, str | None]:
        drive = self.google.drive
        root = await drive.find_folder(uid, ROOT)
        if root is None:
            return {"root": None, "library": None, "inbox": None}
        return {"root": root, "library": await drive.find_folder(uid, LIBRARY, root),
                "inbox": await drive.find_folder(uid, INBOX, root)}

    async def create_folders(self, uid: str) -> dict[str, str]:
        """Crea solo ciò che manca: Alfred, Alfred/Biblioteca, Alfred/Da analizzare."""
        drive = self.google.drive
        f = await self.folders(uid)
        root = f["root"] or await drive.create_folder(uid, ROOT)
        return {"root": root, "library": f["library"] or await drive.create_folder(uid, LIBRARY, root),
                "inbox": f["inbox"] or await drive.create_folder(uid, INBOX, root)}

    async def read(self, uid: str, f: dict) -> tuple[str, str]:
        """Testo completo di un file di Drive (fino a ~400 pagine). AttachmentError/ValueError con il motivo."""
        data, mime, name = await self.google.drive.download(uid, f, MAX_BYTES)
        try:
            return extract_text(name, mime, data, None, max_chars=MAX_CHARS, max_pages=MAX_PAGES, max_bytes=MAX_BYTES)
        except AttachmentError as e:
            # PDF scansionato: le pagine le legge il modello di visione (photo.py), se attivo
            if "scansione" not in str(e) or self.photo is None:
                raise
            from .photo import PhotoError
            try:
                text, n, total = await self.photo.ocr_pdf(data)
            except (PhotoError, Exception) as ocr_err:  # noqa: BLE001 — PDF rovinato, modello giù
                raise AttachmentError(f"PDF scansionato non letto ({ocr_err})") from ocr_err
            more = f", solo le prime {n} di {total}" if total > n else ""
            return text, f"PDF scansionato, letto con il riconoscimento del testo ({n} pagine{more})"

    # ---------------------------------------------------------------- Biblioteca: indicizzazione
    async def sync_user(self, uid: str) -> dict:
        """Indicizza i file nuovi o cambiati della Biblioteca e toglie quelli spariti."""
        lock = self._locks.setdefault(uid, asyncio.Lock())
        async with lock:
            out = {"added": 0, "updated": 0, "removed": 0, "errors": 0, "files": 0}
            lib = (await self.folders(uid))["library"]
            files = await self.google.drive.files(uid, lib) if lib else []
            out["files"] = len(files)
            cur = await self.db.execute("SELECT file_id, modified, status FROM drive_docs WHERE user_id=?", (uid,))
            known = {r[0]: (r[1], r[2]) for r in await cur.fetchall()}
            seen = set()
            for f in files:
                seen.add(f["id"])
                old = known.get(f["id"])
                if old and old[0] == f.get("modifiedTime"):
                    continue                                   # già letto, non cambiato
                n, err = 0, None
                try:
                    text, _ = await self.read(uid, f)
                    n = await self._index(uid, f, text)
                except (AttachmentError, ValueError) as e:
                    err = str(e)
                except Exception as e:  # noqa: BLE001 — un file storto non ferma gli altri
                    log.exception("Biblioteca %s: %s non letto", uid, f.get("name"))
                    err = f"non letto ({type(e).__name__})"
                if err:
                    out["errors"] += 1
                else:
                    out["updated" if old else "added"] += 1
                await self.db.execute(
                    "INSERT OR REPLACE INTO drive_docs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, f["id"], f["name"], f.get("path") or "", f.get("mimeType"), f.get("modifiedTime"),
                     f.get("webViewLink"), n, "error" if err else "ok", err, int(self.clock() * 1000)))
                await self.db.commit()
            for fid in set(known) - seen:
                await self._unindex(uid, fid)
                await self.db.execute("DELETE FROM drive_docs WHERE user_id=? AND file_id=?", (uid, fid))
                out["removed"] += 1
            await self.db.commit()
            if any(out[k] for k in ("added", "updated", "removed", "errors")):
                log.info("Biblioteca di %s: %s", uid, out)
            return out

    async def _unindex(self, uid: str, file_id: str) -> None:
        if not self.searchable:
            return
        from qdrant_client import models
        await self.client.delete(COLLECTION, points_selector=models.FilterSelector(filter=models.Filter(must=[
            models.FieldCondition(key="user_id", match=models.MatchValue(value=uid)),
            models.FieldCondition(key="file_id", match=models.MatchValue(value=file_id))])))

    async def _index(self, uid: str, f: dict, text: str) -> int:
        if not self.searchable:
            return 0
        from qdrant_client import models
        await self._unindex(uid, f["id"])                     # versione vecchia, se c'era
        parts = chunks(text)
        title = (f.get("path") or "") + f["name"]
        for k in range(0, len(parts), BATCH):
            part = parts[k:k + BATCH]
            texts = [f"{title}\n{c}" for c in part]
            dense = await self.embedder.dense(texts)
            sparse = await self.embedder.sparse_docs(texts)
            await self.client.upsert(COLLECTION, [
                models.PointStruct(id=_point_id(uid, f["id"], k + i), vector={"dense": dv, "bm25": sv},
                                   payload={"user_id": uid, "file_id": f["id"], "name": title, "chunk": k + i,
                                            "text": c, "link": f.get("webViewLink")})
                for i, (c, dv, sv) in enumerate(zip(part, dense, sparse))])
        return len(parts)

    async def search(self, uid: str, query: str, k: int = 5) -> list[dict]:
        if not self.searchable or not query.strip():
            return []
        from qdrant_client import models
        flt = models.Filter(must=[models.FieldCondition(key="user_id", match=models.MatchValue(value=uid))])
        dense = (await self.embedder.dense([query]))[0]
        sparse = await self.embedder.sparse_query(query)
        res = await self.client.query_points(
            COLLECTION,
            prefetch=[models.Prefetch(query=dense, using="dense", filter=flt, limit=k * 4),
                      models.Prefetch(query=sparse, using="bm25", filter=flt, limit=k * 4)],
            query=models.FusionQuery(fusion=models.Fusion.RRF), query_filter=flt, limit=k * 3, with_payload=True)
        out, per_file = [], {}
        for p in res.points:                 # al massimo due pezzi per file: più fonti, meno ripetizioni
            fid = p.payload.get("file_id")
            if per_file.get(fid, 0) >= 2:
                continue
            per_file[fid] = per_file.get(fid, 0) + 1
            out.append(p.payload)
            if len(out) >= k:
                break
        return out

    async def status(self, uid: str) -> list[dict]:
        cur = await self.db.execute("SELECT name, path, chunks, status, error, link FROM drive_docs WHERE user_id=? "
                                    "ORDER BY path, name", (uid,))
        return [dict(zip(("name", "path", "chunks", "status", "error", "link"), r)) for r in await cur.fetchall()]

    # ---------------------------------------------------------------- analisi su richiesta
    async def find(self, uid: str, name: str) -> tuple[list[dict], str]:
        """File che corrispondono al nome: prima in «Da analizzare», poi nella Biblioteca."""
        f = await self.folders(uid)
        words = _norm(name).split()
        for where, fid in (("Da analizzare", f["inbox"]), ("Biblioteca", f["library"])):
            if not fid:
                continue
            files = await self.google.drive.files(uid, fid)
            exact = [x for x in files if x["id"] == name.strip()]
            if exact:
                return exact, where
            hits = [x for x in files if words and all(w in _norm(x.get("path", "") + x["name"]) for w in words)]
            if hits:
                return hits, where
        return [], ""

    async def analyze(self, uid: str, f: dict, focus: str | None = None) -> str:
        text, desc = await self.read(uid, f)
        head = f"Documento «{f['name']}» ({desc}, {len(text):,} caratteri)".replace(",", ".")
        if len(text) <= DIRECT_CHARS:
            return f"{head}. Testo completo:\n\n{text}"
        if self.llm is None:
            return f"{head}. Troppo lungo per leggerlo tutto qui: ecco l'inizio.\n\n{text[:DIRECT_CHARS]}"
        from langchain_core.messages import HumanMessage
        sections, rest = [], text
        while rest:                           # sezioni su un confine di paragrafo
            cut = len(rest)
            if cut > SECTION_CHARS:
                cut = rest.rfind("\n\n", 0, SECTION_CHARS) + 1
                if cut < SECTION_CHARS // 2:
                    cut = SECTION_CHARS
            sections.append(rest[:cut])
            rest = rest[cut:]
        foc = f"\nL'utente vuole sapere in particolare: {focus}." if focus else ""
        sem = asyncio.Semaphore(3)

        async def note(i: int, part: str) -> str:
            async with sem:
                msg = SECTION_PROMPT.format(n=i + 1, tot=len(sections), name=f["name"], focus=foc, text=part)
                try:
                    r = await self.llm.ainvoke([HumanMessage(content=msg)])
                    return str(r.content).strip()
                except Exception as e:  # noqa: BLE001
                    log.warning("Analisi di %s: sezione %d non riassunta (%s)", f["name"], i + 1, e)
                    return "(sezione non letta per un errore)"

        notes = await asyncio.gather(*(note(i, s) for i, s in enumerate(sections)))
        body = "\n\n".join(f"### Sezione {i + 1} di {len(sections)}\n{n}" for i, n in enumerate(notes))
        return (f"{head}: letto per intero in {len(sections)} sezioni. Appunti sezione per sezione (solo ciò che è "
                f"scritto, con le pagine):\n\n{body}")

    # ---------------------------------------------------------------- ciclo in background
    def start(self) -> None:
        if self._task is None and self.users is not None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(120)
        while True:
            await self.tick()
            await asyncio.sleep(self.interval_s)

    async def tick(self) -> int:
        n = 0
        for uid in await self.users():
            try:
                if await self.can_read(uid):
                    await self.sync_user(uid)
                    n += 1
            except Exception:  # noqa: BLE001
                log.exception("Biblioteca di %s non aggiornata", uid)
        return n


# =========================================================================== tool
_docs: DriveDocs | None = None


def configure(docs: DriveDocs | None) -> None:
    global _docs
    _docs = docs


async def _ready(read: bool = True) -> tuple[str | None, str | None]:
    """(uid, None) se si può usare Drive, altrimenti (None, messaggio per l'esperto).
    `read=False`: basta il permesso dei backup (drive.file), che serve a CREARE le cartelle."""
    from .tools import _turn
    uid = _turn().user_id
    if _docs is None or _docs.google is None or not _docs.google.enabled:
        return None, "Google Drive non è configurato sul server."
    if not read:
        from alfred_google.oauth import DRIVE_SCOPE
        if await _docs.can_read(uid) or await _docs.google.auth.has_scope(uid, DRIVE_SCOPE):
            return uid, None
        return None, ("Google non è collegato con il permesso di Drive: l'utente deve ricollegare Google dall'app "
                      "(Impostazioni → Account Google) e accettare Google Drive.")
    if not await _docs.can_read(uid):
        return None, ("Alfred non ha ancora il permesso di leggere Drive: l'utente deve ricollegare Google dall'app "
                      "(Impostazioni → Account Google) e accettare la lettura di Google Drive.")
    return uid, None


class SearchInput(BaseModel):
    domanda: str = Field(description="Cosa cercare, in parole semplici (es. 'coppia di serraggio M8', 'recesso')")
    quanti: int = Field(default=5, ge=1, le=10, description="Quanti passi restituire")


@tool(args_schema=SearchInput)
async def cerca_nei_miei_documenti(domanda: str, quanti: int = 5) -> str:
    """Cerca nella BIBLIOTECA PERSONALE dell'utente (i documenti che ha messo su Google Drive in Alfred/Biblioteca:
    manuali, libri, appunti, normative). Usala quando la domanda riguarda materiale suo o quando l'utente dice
    «nei miei documenti», «nel manuale», «negli appunti». Cita il file con [n] e il link."""
    uid, err = await _ready()
    if err:
        return err
    if not _docs.searchable:
        return "La ricerca nella Biblioteca non è disponibile (memoria Qdrant spenta sul server)."
    hits = await _docs.search(uid, domanda, quanti)
    if not hits:
        n = len(await _docs.status(uid))
        return ("Niente di pertinente nella Biblioteca dell'utente." if n else
                "La Biblioteca è vuota: i file vanno messi su Google Drive nella cartella Alfred/Biblioteca "
                "(si leggono entro qualche ora, o subito con aggiorna_biblioteca).")
    lines = [f"[{i}] {h['name']} — {h.get('link') or 'Drive'}\n{h['text'][:1100]}" for i, h in enumerate(hits, 1)]
    return ("Passi dai documenti dell'utente (Google Drive, Alfred/Biblioteca):\n\n" + "\n\n".join(lines)
            + "\n\nCita i passi che usi con [n] e il nome del file.")


@tool
async def biblioteca_drive() -> str:
    """Stato della Biblioteca personale su Google Drive: cartelle presenti, file letti, file con problemi."""
    uid, err = await _ready()
    if err:
        return err
    f = await _docs.folders(uid)
    if not f["root"] or not f["library"] or not f["inbox"]:
        return ("Su Google Drive mancano le cartelle: servono «Alfred» con dentro «Biblioteca» e «Da analizzare». "
                "Posso crearle io con crea_cartelle_drive (con la conferma dell'utente), oppure le crea lui.")
    rows = await _docs.status(uid)
    ok = [r for r in rows if r["status"] == "ok"]
    bad = [r for r in rows if r["status"] != "ok"]
    out = [f"Biblioteca: {len(ok)} file letti" + (f", {len(bad)} con problemi" if bad else "") + "."]
    out += [f"- {r['path']}{r['name']}" for r in ok[:30]]
    if len(ok) > 30:
        out.append(f"- … e altri {len(ok) - 30}")
    out += [f"- NON letto: {r['path']}{r['name']}: {r['error']}" for r in bad[:10]]
    if not _docs.searchable:
        out.append("Attenzione: la ricerca è spenta (memoria Qdrant non attiva sul server).")
    return "\n".join(out)


@tool
async def aggiorna_biblioteca() -> str:
    """Rilegge subito la Biblioteca su Google Drive (di solito succede da solo ogni qualche ora): usala quando
    l'utente dice di aver appena caricato dei file."""
    uid, err = await _ready()
    if err:
        return err
    if not (await _docs.folders(uid))["library"]:
        return "Manca la cartella Alfred/Biblioteca su Drive: proponi crea_cartelle_drive."
    r = await _docs.sync_user(uid)
    return (f"Biblioteca aggiornata: {r['files']} file, {r['added']} nuovi, {r['updated']} cambiati, "
            f"{r['removed']} tolti" + (f", {r['errors']} non leggibili (vedi biblioteca_drive)" if r["errors"] else "")
            + ".")


@tool
async def crea_cartelle_drive() -> str:
    """Propone di creare su Google Drive la cartella «Alfred» con «Biblioteca» e «Da analizzare» (solo quelle che
    mancano). Serve la conferma dell'utente. Funziona anche senza il permesso di lettura (che serve poi per leggere
    i file che l'utente ci mette)."""
    uid, err = await _ready(read=False)
    if err:
        return err
    from .assistant_tools import _propose
    can_read = await _docs.can_read(uid)

    async def execute():
        await _docs.create_folders(uid)
        msg = "Cartelle pronte su Drive: Alfred › Biblioteca e Alfred › Da analizzare"
        if not can_read:
            msg += ". Per leggere i file che ci metti, ricollega Google dall'app e accetta la lettura di Drive"
        return {"status": "done", "message": msg}

    out = await _propose("drive.folders", "Creo le cartelle su Google Drive", "Alfred › Biblioteca, Da analizzare",
                         execute, ["Alfred › Biblioteca: documenti da cui gli esperti imparano",
                                   "Alfred › Da analizzare: contratti e documenti da far analizzare",
                                   "Alfred legge solo queste cartelle, non il resto del Drive"])
    if not can_read:
        out += (" Avvisa l'utente: per LEGGERE i file nelle cartelle serve ancora ricollegare Google dall'app "
                "(Impostazioni → Account Google) accettando la lettura di Google Drive.")
    return out


@tool
async def documenti_da_analizzare() -> str:
    """Elenco dei file nella cartella Alfred/Da analizzare su Google Drive."""
    uid, err = await _ready()
    if err:
        return err
    fid = (await _docs.folders(uid))["inbox"]
    if not fid:
        return "Manca la cartella Alfred/Da analizzare su Drive: proponi crea_cartelle_drive."
    files = await _docs.google.drive.files(uid, fid)
    if not files:
        return "La cartella Alfred/Da analizzare è vuota."
    return "File da analizzare:\n" + "\n".join(f"- {x.get('path', '')}{x['name']} (modificato {str(x.get('modifiedTime'))[:10]})"
                                               for x in files[:50])


class AnalyzeInput(BaseModel):
    nome: str = Field(description="Nome (anche parziale) del file su Drive, es. 'contratto palestra'")
    focus: str | None = Field(default=None, description="Cosa interessa in particolare, es. 'come disdire', 'costi'")


@tool(args_schema=AnalyzeInput)
async def analizza_documento(nome: str, focus: str | None = None) -> str:
    """Legge PER INTERO un documento dell'utente su Google Drive (prima in Alfred/Da analizzare, poi nella
    Biblioteca): contratti, preventivi, lettere, regolamenti. Solo quando l'utente chiede di analizzare o spiegare un
    suo documento. Restituisce il testo (o gli appunti per sezione se è lungo) per scrivere l'analisi."""
    uid, err = await _ready()
    if err:
        return err
    found, where = await _docs.find(uid, nome)
    if not found:
        return (f"Nessun file «{nome}» in Alfred/Da analizzare né nella Biblioteca. Usa documenti_da_analizzare per "
                "l'elenco, o chiedi all'utente di caricarlo su Drive in Alfred/Da analizzare.")
    if len(found) > 1:
        return (f"Più file corrispondono a «{nome}» ({where}): chiedi all'utente quale.\n"
                + "\n".join(f"- {x.get('path', '')}{x['name']}" for x in found[:10]))
    f = found[0]
    try:
        return await _docs.analyze(uid, f, focus)
    except (AttachmentError, ValueError) as e:
        hint = (" Per i PDF scansionati serve una versione con testo (es. passarlo da Google Drive → Apri con "
                "Documenti Google, che fa l'OCR)." if "scansione" in str(e) else "")
        return f"Non riesco a leggere «{f['name']}»: {e}.{hint}"


LIBRARY_TOOLS = [cerca_nei_miei_documenti]
MANAGE_TOOLS = [biblioteca_drive, aggiorna_biblioteca, crea_cartelle_drive]
ANALYZE_TOOLS = [documenti_da_analizzare, analizza_documento]
