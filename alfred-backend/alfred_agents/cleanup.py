"""Pulizia del server: doppioni, file vecchi o rimasti orfani, con un cestino da cui si può recuperare.

Cosa cerca (solo nella cartella dei progetti, PROJECTS_DIR, e in Qdrant):
- `temp`: cartelle `.tmp-<id>` rimaste da una scrittura interrotta (più vecchie di un'ora);
- `orphan`: cartelle `<utente>/<id>-<nome>` di progetti che nel database non esistono più;
- `old`: file in `ricerche/` e `scoperte/` più vecchi di CLEANUP_OLD_DAYS (default 180);
- `duplicate`: file con lo stesso contenuto (stessa dimensione, poi SHA-256) fuori dalle cartelle dei progetti,
  che sono una copia del database; del gruppo resta il più vecchio;
- `collection`: la vecchia collection della memoria in Qdrant dopo un cambio di modello (memory.py).

Il database, i documenti personali e le cartelle dei progetti vivi non si toccano mai.

Niente sparisce subito: `trash()` sposta in `PROJECTS_DIR/.cestino/<lotto>/` con un `manifest.json`; `restore()`
rimette tutto al suo posto; `purge()` elimina davvero i lotti più vecchi di CLEANUP_TRASH_DAYS (default 30).
Per la collection di Qdrant il "cestino" è un'eliminazione programmata: si cancella solo alla scadenza del lotto.
Spostare nel cestino passa sempre da una card di conferma (kind "files.delete", mai autorizzabile).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

log = logging.getLogger(__name__)

TRASH = ".cestino"
DAY = 86_400
PROJECT_DIR = re.compile(r"^(\d+)-")
KIND_LABEL = {"temp": "temporanei", "orphan": "progetti eliminati", "old": "vecchi",
              "duplicate": "doppioni", "collection": "memoria vecchia"}


@dataclass
class Candidate:
    id: str
    kind: str
    path: str               # relativo alla cartella dei progetti (o "qdrant:<collection>")
    size: int
    mtime: float
    reason: str
    group: str | None = None

    @property
    def label(self) -> str:
        return KIND_LABEL.get(self.kind, self.kind)


@dataclass
class Report:
    ts: float
    candidates: list[Candidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def total(self, kinds: set[str] | None = None) -> int:
        return sum(c.size for c in self.candidates if not kinds or c.kind in kinds)

    def summary(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for c in self.candidates:
            d = out.setdefault(c.kind, {"count": 0, "bytes": 0})
            d["count"] += 1
            d["bytes"] += c.size
        return out


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return f"{n:.1f} GB"


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cid(kind: str, path: str) -> str:
    return hashlib.sha1(f"{kind}:{path}".encode()).hexdigest()[:12]


class Cleanup:
    def __init__(self, root: str | Path | None, project_ids: Callable[[], Awaitable[dict[str, set[int]]]],
                 memory=None, memory_base: str | None = None, old_days: int | None = None,
                 trash_days: int | None = None, clock=time.time):
        self.root = Path(root) if root else None
        self.project_ids = project_ids        # {cartella utente: {id dei progetti vivi}}
        self.memory = memory
        self.memory_base = memory_base        # nome configurato della collection (QDRANT_COLLECTION)
        self.old_days = old_days if old_days is not None else int(os.getenv("CLEANUP_OLD_DAYS", "180"))
        self.trash_days = trash_days if trash_days is not None else int(os.getenv("CLEANUP_TRASH_DAYS", "30"))
        self.clock = clock
        self.last: Report | None = None
        self.notify: Callable[[str], Awaitable[None]] | None = None    # avviso agli admin (impostato all'avvio)
        self._task: asyncio.Task | None = None

    # ---------------------------------------------------------------- analisi
    async def scan(self) -> Report:
        ids = await self.project_ids()
        rep = await asyncio.to_thread(self._scan_files, ids)
        await self._scan_qdrant(rep)
        self.last = rep
        return rep

    def _scan_files(self, ids: dict[str, set[int]]) -> Report:
        now = self.clock()
        rep = Report(ts=now)
        if self.root is None or not self.root.is_dir():
            return rep
        loose: list[Path] = []
        for udir in sorted(p for p in self.root.iterdir() if p.is_dir() and p.name != TRASH):
            live = ids.get(udir.name, set())
            for entry in sorted(udir.iterdir()):
                rel = str(entry.relative_to(self.root))
                try:
                    st = entry.stat()
                    if entry.is_dir() and entry.name.startswith(".tmp-"):
                        if now - st.st_mtime > 3600:
                            rep.candidates.append(Candidate(_cid("temp", rel), "temp", rel, _size(entry), st.st_mtime,
                                                            "resto di una scrittura interrotta"))
                    elif entry.is_dir() and (m := PROJECT_DIR.match(entry.name)):
                        if int(m.group(1)) not in live:
                            rep.candidates.append(Candidate(_cid("orphan", rel), "orphan", rel, _size(entry),
                                                            st.st_mtime, "il progetto non esiste più"))
                    elif entry.is_dir():                       # ricerche/, scoperte/, cartelle dell'utente
                        for f in entry.rglob("*"):
                            if f.is_file():
                                loose.append(f)
                    elif entry.is_file():
                        loose.append(entry)
                except OSError as e:
                    rep.errors.append(f"{rel}: {e.strerror}")
        # vecchi
        old_roots = {"ricerche", "scoperte"}
        for f in loose:
            rel = f.relative_to(self.root)
            st = f.stat()
            if len(rel.parts) > 1 and rel.parts[1] in old_roots and now - st.st_mtime > self.old_days * DAY:
                rep.candidates.append(Candidate(_cid("old", str(rel)), "old", str(rel), st.st_size, st.st_mtime,
                                                f"non toccato da più di {self.old_days} giorni"))
        # doppioni: prima per dimensione, poi per contenuto; resta il più vecchio
        by_size: dict[int, list[Path]] = {}
        for f in loose:
            by_size.setdefault(f.stat().st_size, []).append(f)
        taken = {c.path for c in rep.candidates}
        for size, files in by_size.items():
            if len(files) < 2 or size == 0:
                continue
            by_hash: dict[str, list[Path]] = {}
            for f in files:
                try:
                    by_hash.setdefault(_sha(f), []).append(f)
                except OSError as e:
                    rep.errors.append(f"{f.name}: {e.strerror}")
            for digest, same in by_hash.items():
                if len(same) < 2:
                    continue
                same.sort(key=lambda p: (p.stat().st_mtime, str(p)))
                keep = same[0].relative_to(self.root)
                for dup in same[1:]:
                    rel = str(dup.relative_to(self.root))
                    if rel in taken:
                        continue
                    rep.candidates.append(Candidate(_cid("duplicate", rel), "duplicate", rel, size,
                                                    dup.stat().st_mtime, f"uguale a {keep}", group=digest[:12]))
        return rep

    async def _scan_qdrant(self, rep: Report) -> None:
        mem = self.memory
        base = self.memory_base
        if not getattr(mem, "enabled", False) or not base or mem.collection == base:
            return
        try:
            if await mem.client.collection_exists(base):
                n = (await mem.client.count(base)).count
                rep.candidates.append(Candidate(_cid("collection", base), "collection", f"qdrant:{base}",
                                                n * 4096, self.clock(),   # stima: vettori + payload
                                                f"{n} ricordi già ricopiati in {mem.collection}"))
        except Exception as e:  # noqa: BLE001
            rep.errors.append(f"qdrant: {type(e).__name__}")

    # ---------------------------------------------------------------- cestino
    @property
    def trash_dir(self) -> Path | None:
        return self.root / TRASH if self.root else None

    def select(self, ids: list[str] | None = None, kinds: list[str] | None = None) -> list[Candidate]:
        if self.last is None:
            return []
        return [c for c in self.last.candidates
                if (not ids or c.id in ids) and (not kinds or c.kind in kinds)]

    async def trash(self, items: list[Candidate]) -> dict:
        """Sposta nel cestino (un lotto). Ritorna {batch, moved, bytes, errors}."""
        if not items or self.trash_dir is None:
            return {"batch": None, "moved": 0, "bytes": 0, "errors": []}
        batch = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        dest = self.trash_dir / batch
        moved, errors, entries = 0, [], []
        for c in items:
            try:
                if c.kind == "collection":
                    entries.append({**asdict(c), "scheduled": True})
                    moved += 1
                    continue
                src = self.root / c.path
                if not src.exists():
                    continue
                target = dest / c.path
                target.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(shutil.move, str(src), str(target))
                entries.append(asdict(c))
                moved += 1
            except OSError as e:
                errors.append(f"{c.path}: {e.strerror}")
        if entries:
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "manifest.json").write_text(json.dumps(
                {"created": self.clock(), "expires": self.clock() + self.trash_days * DAY, "items": entries},
                ensure_ascii=False, indent=1), encoding="utf-8")
        if self.last is not None:
            done = {e["id"] for e in entries}
            self.last.candidates = [c for c in self.last.candidates if c.id not in done]
        return {"batch": batch if entries else None, "moved": moved,
                "bytes": sum(e["size"] for e in entries), "errors": errors}

    def batches(self) -> list[dict]:
        out = []
        if self.trash_dir is None or not self.trash_dir.is_dir():
            return out
        for d in sorted(self.trash_dir.iterdir()):
            mf = d / "manifest.json"
            if d.is_dir() and mf.is_file():
                m = json.loads(mf.read_text(encoding="utf-8"))
                out.append({"batch": d.name, "created": m["created"], "expires": m["expires"],
                            "count": len(m["items"]), "bytes": sum(i["size"] for i in m["items"])})
        return out

    async def restore(self, batch: str) -> dict:
        """Rimette al suo posto un lotto del cestino (se il posto è libero)."""
        if self.trash_dir is None or not re.fullmatch(r"\d{8}-\d{6}", batch or ""):
            return {"restored": 0, "skipped": []}
        d = self.trash_dir / batch
        mf = d / "manifest.json"
        if not mf.is_file():
            return {"restored": 0, "skipped": []}
        m = json.loads(mf.read_text(encoding="utf-8"))
        restored, skipped = 0, []
        for it in m["items"]:
            if it.get("scheduled"):
                restored += 1           # la collection non è mai stata cancellata: basta togliere la scadenza
                continue
            src, dst = d / it["path"], self.root / it["path"]
            if not src.exists() or dst.exists():
                skipped.append(it["path"])
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, str(src), str(dst))
            restored += 1
        await asyncio.to_thread(shutil.rmtree, d, True)
        return {"restored": restored, "skipped": skipped}

    async def purge(self) -> dict:
        """Elimina davvero i lotti scaduti (e le collection programmate)."""
        gone, freed = 0, 0
        for b in self.batches():
            if b["expires"] > self.clock():
                continue
            d = self.trash_dir / b["batch"]
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
            for it in m["items"]:
                if it.get("scheduled") and it["path"].startswith("qdrant:") and self.memory is not None:
                    name = it["path"].split(":", 1)[1]
                    try:
                        if name != self.memory.collection and await self.memory.client.collection_exists(name):
                            await self.memory.client.delete_collection(name)
                    except Exception:  # noqa: BLE001
                        log.exception("Pulizia: collection %s non eliminata", name)
                        continue
            await asyncio.to_thread(shutil.rmtree, d, True)
            gone += 1
            freed += b["bytes"]
        if gone:
            log.info("Pulizia: eliminati %d lotti scaduti dal cestino (%s)", gone, human(freed))
        return {"batches": gone, "bytes": freed}

    # ---------------------------------------------------------------- ciclo
    def start(self, monthly_threshold: int = 200 * 1024 * 1024) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(monthly_threshold))

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def _loop(self, threshold: int) -> None:
        last_scan = 0.0
        while True:
            try:
                await self.purge()
                if self.clock() - last_scan > 30 * DAY:      # una volta al mese: avvisa solo se vale la pena
                    last_scan = self.clock()
                    rep = await self.scan()
                    if self.notify and rep.total() >= threshold:
                        await self.notify(report_text(rep, short=True))
            except Exception:  # noqa: BLE001
                log.exception("Pulizia: controllo non riuscito")
            await asyncio.sleep(6 * 3600)


def report_text(rep: Report, short: bool = False) -> str:
    if not rep.candidates:
        return "Server in ordine: niente doppioni, file orfani o vecchi da togliere."
    s = rep.summary()
    head = f"Posso liberare {human(rep.total())} sul server: " + ", ".join(
        f"{v['count']} {KIND_LABEL.get(k, k)} ({human(v['bytes'])})" for k, v in s.items()) + "."
    if short:
        return head + " Chieda «pulizia del server» per vedere l'elenco e confermare."
    lines = [head, ""]
    for c in sorted(rep.candidates, key=lambda c: (c.kind, -c.size))[:40]:
        lines.append(f"- [{c.id}] {c.label}: {c.path} · {human(c.size)} · {c.reason}")
    if len(rep.candidates) > 40:
        lines.append(f"… e altri {len(rep.candidates) - 40}.")
    if rep.errors:
        lines.append("Non letti: " + "; ".join(rep.errors[:5]))
    return "\n".join(lines)


# ============================================================================ tool per Alfred (DevOps)

from langchain_core.tools import tool  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

_cleanup: Cleanup | None = None
_admin: Callable[[str], bool] = lambda uid: False


def configure(c: Cleanup | None, is_admin: Callable[[str], bool] | None = None) -> None:
    global _cleanup, _admin
    _cleanup = c
    if is_admin is not None:
        _admin = is_admin


def _check() -> str | None:
    from .tools import _turn
    if _cleanup is None:
        return "Pulizia del server non disponibile (manca PROJECTS_DIR)."
    if not _admin(_turn().user_id):
        return "La pulizia del server è riservata agli amministratori."
    return None


@tool
async def cleanup_scan() -> str:
    """Cerca sul server doppioni, file vecchi, progetti eliminati rimasti su disco, temporanei e la memoria
    vecchia di Qdrant. Non cancella nulla: mostra cosa si può liberare, con un codice per ogni voce."""
    if (err := _check()):
        return err
    return report_text(await _cleanup.scan())


class TrashInput(BaseModel):
    ids: list[str] | None = Field(default=None, description="codici delle voci (tra [ ]) da togliere")
    kinds: list[str] | None = Field(default=None, description="oppure intere categorie: temp, orphan, old, "
                                                              "duplicate, collection")


@tool(args_schema=TrashInput)
async def cleanup_trash(ids: list[str] | None = None, kinds: list[str] | None = None) -> str:
    """Propone di spostare nel CESTINO le voci scelte dell'ultima analisi (card di conferma). Restano
    recuperabili per 30 giorni, poi spariscono."""
    from . import assistant_tools as at
    if (err := _check()):
        return err
    if _cleanup.last is None:
        return "Prima fai l'analisi con cleanup_scan."
    if not ids and not kinds:
        return "Dimmi quali voci (codici) o quali categorie togliere."
    items = _cleanup.select(ids, kinds)
    if not items:
        return "Nessuna voce corrisponde: rifai l'analisi o controlla i codici."
    c = _cleanup
    size = sum(i.size for i in items)

    async def execute():
        res = await c.trash(items)
        return {"status": "done" if res["moved"] else "failed",
                "message": f"{res['moved']} voci nel cestino ({human(res['bytes'])}), recuperabili per "
                           f"{c.trash_days} giorni (lotto {res['batch']})" +
                           (f"; non spostate: {'; '.join(res['errors'][:3])}" if res["errors"] else "")}

    details = [f"{i.label}: {i.path} · {human(i.size)}" for i in items[:12]]
    if len(items) > 12:
        details.append(f"… e altre {len(items) - 12} voci")
    details.append(f"Restano nel cestino {c.trash_days} giorni: si possono recuperare.")
    return await at._propose("files.delete", f"Sposta nel cestino {len(items)} voci ({human(size)})",
                             f"Pulizia del server: {human(size)}", execute, details, agent="DevOps")


@tool
async def cleanup_bin() -> str:
    """Cosa c'è nel cestino del server: lotti, quando scadono, quanto spazio occupano."""
    if (err := _check()):
        return err
    bs = _cleanup.batches()
    if not bs:
        return "Il cestino del server è vuoto."
    return "\n".join(f"- lotto {b['batch']}: {b['count']} voci, {human(b['bytes'])}, eliminato il "
                     f"{time.strftime('%d/%m/%Y', time.localtime(b['expires']))}" for b in bs)


class RestoreInput(BaseModel):
    batch: str = Field(description="lotto del cestino, es. 20261211-230500")


@tool(args_schema=RestoreInput)
async def cleanup_restore(batch: str) -> str:
    """Rimette al loro posto tutte le voci di un lotto del cestino."""
    if (err := _check()):
        return err
    res = await _cleanup.restore(batch)
    if not res["restored"] and not res["skipped"]:
        return "Lotto non trovato."
    return (f"Recuperate {res['restored']} voci." +
            (f" Non rimesse (al loro posto c'è già un file): {', '.join(res['skipped'][:5])}" if res["skipped"] else ""))


CLEANUP_TOOLS = [cleanup_scan, cleanup_trash, cleanup_bin, cleanup_restore]
