"""Backup automatici di Alfred: ogni notte, cifrati, con una copia su Google Drive e una prova di ripristino.

Cosa entra nel backup (un archivio .tar.gz):
- `db/`: i database SQLite (Alfred, memoria delle conversazioni, …) copiati "a caldo" con l'API di backup di
  SQLite, quindi coerenti anche mentre Alfred lavora. Dentro ci sono anche le scansioni del corpo e i documenti;
- `qdrant/`: uno snapshot di ogni collection della memoria a lungo termine (API di Qdrant);
- `progetti/`: la cartella dei progetti (senza cestino e file temporanei);
- `data/`: i file piccoli del volume dati (esempi imparati dal router, modello del router, container ignorati…);
- `manifest.json`: elenco dei file con dimensione e impronta SHA-256 (serve alla prova di ripristino).
Restano fuori le cose che si riscaricano da sole: cache dei cibi e delle ricette, modelli di embedding, corpus degli
esperti, APK dell'app, il cestino e i backup stessi.

Cifratura (obbligatoria per la copia esterna): AES-256-GCM a blocchi da 1 MB, chiave ricavata con scrypt da
`BACKUP_KEY` (una frase lunga nel .env, da conservare ANCHE fuori dal server: senza, i backup non si aprono).
Ogni blocco porta il suo numero e un segno "ultimo": un file troncato o modificato non si decifra.
Senza `BACKUP_KEY` i backup restano solo sul server, in chiaro, e DevOps lo segnala.

Quando: ogni notte a `BACKUP_TIME` (03:30, ora di casa). Se all'avvio l'ultimo backup ha più di 30 ore se ne fa uno
dopo 10 minuti. La domenica, dopo il backup, la **prova di ripristino**: si decifra l'ultimo archivio, si confrontano
le impronte con il manifest e si controllano i database con `PRAGMA integrity_check`.

Quanti: gli ultimi 7 giorni (uno al giorno) + l'ultimo di ognuna delle 4 settimane precedenti, sul server e su Drive.

Su Google Drive: cartella "Alfred backup" nel Drive dell'amministratore (BACKUP_GOOGLE_USER, altrimenti il primo di
DEVOPS_ADMINS), con il permesso `drive.file` (Alfred vede solo i file che ha creato lui).

Problemi (backup fallito, vecchio, Drive non collegato, prova di ripristino non riuscita, chiave mancante) diventano
problemi di DevOps: push agli amministratori, una volta per problema. Ripristino: scripts/backup_restore.py.
Spiegazione completa in docs/AFFIDABILITA.md.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import shutil
import sqlite3
import struct
import tarfile
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

MAGIC = b"ALFBK1\n"
CHUNK = 1024 * 1024
KEEP_DAILY = 7
KEEP_WEEKLY = 4
DRIVE_FOLDER = "Alfred backup"
SKIP_DATA = {"fastembed", "huggingface", "corpus", "app", "backup", "progetti", "modelli", "lost+found"}
SKIP_DB_WORDS = ("cache",)
SMALL_FILE = 50 * 1024 * 1024


# ============================================================================ cifratura
def _key(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())


class EncryptWriter(io.RawIOBase):
    """File in scrittura che cifra a blocchi: MAGIC, sale, poi [lunghezza][nonce][blocco cifrato] …"""

    def __init__(self, out: BinaryIO, passphrase: str):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        self.out, self.buf, self.idx = out, bytearray(), 0
        salt = os.urandom(16)
        self.aes = AESGCM(_key(passphrase, salt))
        out.write(MAGIC + salt)

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:
        self.buf += b
        while len(self.buf) > CHUNK:
            self._emit(bytes(self.buf[:CHUNK]), last=False)
            del self.buf[:CHUNK]
        return len(b)

    def _emit(self, data: bytes, last: bool) -> None:
        nonce = os.urandom(12)
        ct = self.aes.encrypt(nonce, data, struct.pack(">QB", self.idx, 1 if last else 0))
        self.out.write(struct.pack(">I", len(ct)) + nonce + ct)
        self.idx += 1

    def close(self) -> None:
        if not self.closed:
            self._emit(bytes(self.buf), last=True)
            self.buf.clear()
            self.out.flush()
        super().close()


def decrypt(src: BinaryIO, dst: BinaryIO, passphrase: str) -> None:
    """Decifra un backup; errore se la chiave è sbagliata o il file è troncato o modificato."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if src.read(len(MAGIC)) != MAGIC:
        raise ValueError("non è un backup cifrato di Alfred")
    aes = AESGCM(_key(passphrase, src.read(16)))
    idx, last = 0, False
    while True:
        head = src.read(4)
        if not head:
            break
        if last:
            raise ValueError("dati dopo l'ultimo blocco: file modificato")
        n = struct.unpack(">I", head)[0]
        nonce, ct = src.read(12), src.read(n)
        if len(ct) != n:
            raise ValueError("backup troncato")
        for flag in (0, 1):
            try:
                dst.write(aes.decrypt(nonce, ct, struct.pack(">QB", idx, flag)))
                last = bool(flag)
                break
            except Exception:  # noqa: BLE001 - InvalidTag: si prova l'altro segno, poi errore
                if flag:
                    raise ValueError("chiave sbagliata o backup danneggiato") from None
        idx += 1
    if not last:
        raise ValueError("backup troncato (manca l'ultimo blocco)")


# ============================================================================ quali tenere
def stamp_of(name: str) -> datetime | None:
    try:
        return datetime.strptime(name.split(".")[0].removeprefix("alfred-"), "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def to_keep(names: list[str], daily: int = KEEP_DAILY, weekly: int = KEEP_WEEKLY) -> set[str]:
    """L'ultimo backup di ognuno degli ultimi `daily` giorni + l'ultimo di ognuna delle `weekly` settimane prima."""
    dated = sorted(((stamp_of(n), n) for n in names if stamp_of(n)), reverse=True)
    keep, days, weeks = set(), [], []
    for ts, n in dated:
        day = ts.date()
        if day in days:
            continue
        if len(days) < daily:
            days.append(day)
            keep.add(n)
            continue
        week = tuple(ts.isocalendar()[:2])
        if week not in weeks and len(weeks) < weekly and all(tuple(d.isocalendar()[:2]) != week for d in days):
            weeks.append(week)
            keep.add(n)
        days.append(day)
    return keep


# ============================================================================ il backup
@dataclass
class Sources:
    data_dir: Path
    databases: list[Path]
    projects_dir: Path | None
    qdrant_url: str | None
    qdrant_key: str | None


def find_databases(data_dir: Path, extra: list[str]) -> list[Path]:
    out = {Path(p) for p in extra if p and Path(p).is_file()}
    for p in data_dir.glob("*"):
        if p.is_file() and p.suffix in (".sqlite3", ".sqlite", ".db") and not any(w in p.name for w in SKIP_DB_WORDS):
            out.add(p)
    return sorted(out)


def _sqlite_copy(src: Path, dst: Path) -> None:
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as a, sqlite3.connect(dst) as b:
        a.backup(b)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


class Backup:
    def __init__(self, sources: Sources, folder: Path, passphrase: str | None = None, tz: str = "Europe/Rome",
                 at: str = "03:30", drive=None, drive_user: str | None = None, has_drive_scope=None, clock=time.time):
        self.src, self.folder = sources, Path(folder)
        self.passphrase = passphrase or None
        self.tz, self.at = ZoneInfo(tz), at
        self.drive, self.drive_user, self.has_drive_scope = drive, drive_user, has_drive_scope
        self.clock = clock
        self.qdrant_transport = None          # nei test: httpx.MockTransport al posto di Qdrant
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self.state_file = self.folder / "stato.json"
        self.state: dict[str, Any] = self._load()

    # ---------------------------------------------------------------- stato
    def _load(self) -> dict:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            log.exception("Stato dei backup non salvato")

    def files(self) -> list[Path]:
        if not self.folder.is_dir():
            return []
        return sorted((p for p in self.folder.glob("alfred-*.tar.gz*") if stamp_of(p.name) and
                       not p.name.endswith(".part")), key=lambda p: p.name)

    # ---------------------------------------------------------------- fare il backup
    async def run(self, reason: str = "notte") -> dict:
        async with self._lock:
            t0 = self.clock()
            try:
                path, info = await self._make()
            except Exception as e:  # noqa: BLE001
                log.exception("Backup non riuscito")
                self.state.update(last_error=f"{type(e).__name__}: {e}"[:300], last_error_ts=t0)
                self._history(False, 0, reason, str(e)[:120])
                self._save()
                return {"ok": False, "error": self.state["last_error"]}
            self.state.update(last_ok_ts=t0, last_file=path.name, last_size=path.stat().st_size,
                              last_seconds=round(self.clock() - t0, 1), last_error=None, encrypted=bool(self.passphrase),
                              last_counts=info)
            self._prune_local()
            drive = await self._to_drive(path)
            self._history(True, path.stat().st_size, reason, drive)
            self._save()
            log.info("Backup %s: %s, %.1f MB, %s", reason, path.name, path.stat().st_size / 1e6, drive)
            return {"ok": True, "file": path.name, "size": path.stat().st_size, "drive": drive, **info}

    def _history(self, ok: bool, size: int, reason: str, note: str) -> None:
        h = self.state.setdefault("history", [])
        h.append({"ts": int(self.clock()), "ok": ok, "size": size, "reason": reason, "note": note})
        del h[:-30]

    async def _make(self) -> tuple[Path, dict]:
        self.folder.mkdir(parents=True, exist_ok=True)
        need = int((self.state.get("last_size") or 0) * 1.3) + 200 * 1024 * 1024
        if shutil.disk_usage(self.folder).free < need:
            raise OSError(f"spazio insufficiente per il backup (servono circa {need // 2**20} MB)")
        name = datetime.now(self.tz).strftime("alfred-%Y%m%d-%H%M%S") + (".tar.gz.enc" if self.passphrase else ".tar.gz")
        final = self.folder / name
        tmpdir = Path(tempfile.mkdtemp(prefix="backup-", dir=self.folder))
        try:
            staged = await self._stage(tmpdir)
            part = final.with_name(final.name + ".part")
            counts = await asyncio.to_thread(self._write_archive, part, staged)
            part.rename(final)
            return final, counts
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    async def _stage(self, tmp: Path) -> list[tuple[Path, str]]:
        """Copie coerenti di database e memoria in una cartella temporanea: (file, nome nell'archivio)."""
        out: list[tuple[Path, str]] = []
        (tmp / "db").mkdir()
        for db in self.src.databases:
            dst = tmp / "db" / db.name
            await asyncio.to_thread(_sqlite_copy, db, dst)
            out.append((dst, f"db/{db.name}"))
        if self.src.qdrant_url:
            (tmp / "qdrant").mkdir()
            out += await self._qdrant_snapshots(tmp / "qdrant")
        return out

    async def _qdrant_snapshots(self, dest: Path) -> list[tuple[Path, str]]:
        headers = {"api-key": self.src.qdrant_key} if self.src.qdrant_key else {}
        out = []
        async with httpx.AsyncClient(base_url=self.src.qdrant_url.rstrip("/"), headers=headers, timeout=600,
                                     transport=self.qdrant_transport) as h:
            r = await h.get("/collections")
            r.raise_for_status()
            for c in r.json()["result"]["collections"]:
                name = c["name"]
                r = await h.post(f"/collections/{name}/snapshots", params={"wait": "true"})
                r.raise_for_status()
                snap = r.json()["result"]["name"]
                f = dest / f"{name}.snapshot"
                try:
                    async with h.stream("GET", f"/collections/{name}/snapshots/{snap}") as s:
                        s.raise_for_status()
                        with f.open("wb") as w:
                            async for chunk in s.aiter_bytes(CHUNK):
                                w.write(chunk)
                finally:
                    try:
                        await h.delete(f"/collections/{name}/snapshots/{snap}")
                    except httpx.HTTPError:
                        log.warning("Snapshot %s di %s non cancellato da Qdrant", snap, name)
                out.append((f, f"qdrant/{name}.snapshot"))
        return out

    def _project_files(self) -> list[tuple[Path, str]]:
        root = self.src.projects_dir
        if not root or not Path(root).is_dir():
            return []
        out = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != ".cestino" and not d.startswith(".tmp")]
            for fn in filenames:
                p = Path(dirpath) / fn
                if fn.endswith((".part", ".tmp")) or not p.is_file():
                    continue
                out.append((p, "progetti/" + str(p.relative_to(root))))
        return out

    def _data_files(self) -> list[tuple[Path, str]]:
        d = self.src.data_dir
        dbs = {p.resolve() for p in self.src.databases}
        out = []
        for p in sorted(d.glob("*")) if d.is_dir() else []:
            if p.name in SKIP_DATA or p.resolve() in dbs or not p.is_file():
                continue
            if p.suffix in (".sqlite3", ".sqlite", ".db") or p.name.endswith(("-wal", "-shm", "-journal")):
                continue
            if p.stat().st_size <= SMALL_FILE:
                out.append((p, f"data/{p.name}"))
        return out

    def _write_archive(self, part: Path, staged: list[tuple[Path, str]]) -> dict:
        manifest: dict[str, Any] = {"created": datetime.now(self.tz).isoformat(), "files": {}}
        items = staged + self._data_files() + self._project_files()
        with part.open("wb") as raw:
            sink: BinaryIO = EncryptWriter(raw, self.passphrase) if self.passphrase else raw
            with tarfile.open(fileobj=sink, mode="w|gz") as tar:
                for path, arc in items:
                    try:
                        manifest["files"][arc] = {"size": path.stat().st_size,
                                                  "sha256": _sha(path) if arc.startswith(("db/", "qdrant/")) else None}
                        tar.add(path, arcname=arc, recursive=False)
                    except FileNotFoundError:          # file sparito nel frattempo (temporaneo di un progetto)
                        manifest["files"].pop(arc, None)
                data = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
                ti = tarfile.TarInfo("manifest.json")
                ti.size, ti.mtime = len(data), int(time.time())
                tar.addfile(ti, io.BytesIO(data))
            if sink is not raw:
                sink.close()
        kinds = [a.split("/")[0] for a in manifest["files"]]
        return {k: kinds.count(k) for k in ("db", "qdrant", "progetti", "data")}

    def _prune_local(self) -> None:
        names = [p.name for p in self.files()]
        keep = to_keep(names)
        for p in self.files():
            if p.name not in keep:
                p.unlink(missing_ok=True)
        for p in self.folder.glob("backup-*"):              # cartelle temporanee rimaste da un crash
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)

    # ---------------------------------------------------------------- copia esterna
    async def _to_drive(self, path: Path) -> str:
        if self.drive is None or not self.drive_user:
            self.state["drive_error"] = "Google Drive non configurato (BACKUP_GOOGLE_USER o DEVOPS_ADMINS)"
            return "niente Drive"
        if not self.passphrase:
            self.state["drive_error"] = "manca BACKUP_KEY: senza cifratura i backup non escono dal server"
            return "niente Drive (manca la chiave)"
        try:
            if self.has_drive_scope is not None and not await self.has_drive_scope(self.drive_user):
                raise PermissionError("Google non ha il permesso Drive: ricollega Google dall'app (Impostazioni)")
            folder = self.state.get("drive_folder") or await self.drive.folder(self.drive_user, DRIVE_FOLDER)
            self.state["drive_folder"] = folder
            for attempt in (1, 2, 3):
                try:
                    await self.drive.upload(self.drive_user, path, folder)
                    break
                except httpx.HTTPError:
                    if attempt == 3:
                        raise
                    await asyncio.sleep(30 * attempt)
            remote = await self.drive.list(self.drive_user, folder)
            keep = to_keep([f["name"] for f in remote])
            for f in remote:
                if f["name"] not in keep and stamp_of(f["name"]):
                    await self.drive.delete(self.drive_user, f["id"])
            self.state.update(drive_ok_ts=self.clock(), drive_error=None, drive_count=len(keep))
            return "copiato su Drive"
        except Exception as e:  # noqa: BLE001
            log.exception("Copia del backup su Google Drive non riuscita")
            if "404" in str(e):
                self.state.pop("drive_folder", None)          # cartella cancellata a mano: la si ricrea
            self.state["drive_error"] = f"{type(e).__name__}: {e}"[:300]
            return "Drive non riuscito"

    # ---------------------------------------------------------------- prova di ripristino
    async def verify(self) -> dict:
        files = self.files()
        if not files:
            return {"ok": False, "message": "nessun backup da provare"}
        path = files[-1]
        try:
            msg = await asyncio.to_thread(self._verify_file, path)
            ok = True
        except Exception as e:  # noqa: BLE001
            log.exception("Prova di ripristino non riuscita")
            msg, ok = f"{type(e).__name__}: {e}"[:300], False
        self.state.update(verify_ts=self.clock(), verify_ok=ok, verify_msg=msg, verify_file=path.name)
        self._save()
        return {"ok": ok, "message": msg, "file": path.name}

    def _verify_file(self, path: Path) -> str:
        tmp = Path(tempfile.mkdtemp(prefix="verifica-", dir=self.folder))
        try:
            if path.name.endswith(".enc"):
                if not self.passphrase:
                    raise ValueError("backup cifrato ma BACKUP_KEY non impostata")
                plain = tmp / "archivio.tar.gz"
                with path.open("rb") as src, plain.open("wb") as dst:
                    decrypt(src, dst, self.passphrase)
            else:
                plain = path
            out = tmp / "x"
            with tarfile.open(plain, "r:gz") as tar:
                tar.extractall(out, filter="data")
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            checked = 0
            for arc, meta in manifest["files"].items():
                f = out / arc
                if not f.is_file() or f.stat().st_size != meta["size"]:
                    raise ValueError(f"{arc}: manca o ha una dimensione diversa")
                if meta.get("sha256") and _sha(f) != meta["sha256"]:
                    raise ValueError(f"{arc}: impronta diversa")
                if arc.startswith("db/"):
                    with sqlite3.connect(f) as c:
                        res = c.execute("PRAGMA integrity_check").fetchone()[0]
                    if res != "ok":
                        raise ValueError(f"{arc}: database danneggiato ({res})")
                checked += 1
            return f"{checked} file controllati, database integri"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------------------------------------------------------------- problemi per DevOps
    def problems(self) -> list[str]:
        now = self.clock()
        out = []
        if not self.passphrase:
            out.append("backup: manca BACKUP_KEY nel .env, i backup non sono cifrati e non vanno su Google Drive")
        last = self.state.get("last_ok_ts")
        if self.state.get("last_error") and (not last or self.state.get("last_error_ts", 0) > last):
            out.append(f"backup: l'ultimo non è riuscito ({self.state['last_error'][:120]})")
        elif last and now - last > 36 * 3600:
            out.append(f"backup: l'ultimo riuscito è di {int((now - last) // 3600)} ore fa")
        if self.passphrase and self.state.get("drive_error"):
            out.append(f"backup su Drive: {self.state['drive_error'][:140]}")
        if self.state.get("verify_ok") is False:
            out.append(f"backup: la prova di ripristino non è riuscita ({(self.state.get('verify_msg') or '')[:120]})")
        return out

    def summary(self) -> str:
        s = self.state
        if not s.get("last_ok_ts"):
            return "Nessun backup ancora fatto."
        when = datetime.fromtimestamp(s["last_ok_ts"], self.tz).strftime("%d/%m %H:%M")
        parts = [f"Ultimo backup: {when}, {s.get('last_size', 0) / 1e6:.1f} MB"
                 + (" cifrato" if s.get("encrypted") else " NON cifrato")]
        if s.get("last_counts"):
            c = s["last_counts"]
            parts.append(f"{c.get('db', 0)} database, {c.get('qdrant', 0)} collection della memoria, "
                         f"{c.get('progetti', 0)} file dei progetti")
        parts.append(f"sul server: {len(self.files())} backup")
        if s.get("drive_ok_ts"):
            parts.append(f"su Google Drive: {s.get('drive_count', '?')} backup, ultimo caricamento "
                         + datetime.fromtimestamp(s["drive_ok_ts"], self.tz).strftime("%d/%m %H:%M"))
        if s.get("drive_error"):
            parts.append("Drive: " + s["drive_error"][:140])
        if s.get("verify_ts"):
            parts.append(("Prova di ripristino OK" if s.get("verify_ok") else "Prova di ripristino FALLITA")
                         + " il " + datetime.fromtimestamp(s["verify_ts"], self.tz).strftime("%d/%m")
                         + f": {s.get('verify_msg')}")
        return ". ".join(parts) + "."

    def week(self) -> tuple[int, int]:
        """(backup riusciti, tentativi) negli ultimi 7 giorni."""
        since = self.clock() - 7 * 86400
        h = [x for x in self.state.get("history", []) if x["ts"] >= since]
        return sum(1 for x in h if x["ok"]), len(h)

    # ---------------------------------------------------------------- ciclo
    def next_run(self, now: datetime | None = None) -> datetime:
        now = now or datetime.now(self.tz)
        hh, mm = (int(x) for x in self.at.split(":"))
        t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        last = self.state.get("last_ok_ts") or 0
        if self.clock() - last > 30 * 3600:
            await asyncio.sleep(600)                       # recupero: server appena avviato, backup vecchio
            await self.run("recupero")
        while True:
            nxt = self.next_run()
            await asyncio.sleep(max(1.0, (nxt - datetime.now(self.tz)).total_seconds()))
            await self.run("notte")
            if datetime.now(self.tz).weekday() == 6:       # domenica: prova di ripristino
                await self.verify()


# ============================================================================ tool di DevOps
_backup: Backup | None = None
_is_admin = None


def configure(b: Backup | None, is_admin=None) -> None:
    global _backup, _is_admin
    _backup, _is_admin = b, is_admin


def _check() -> str | None:
    from .tools import _turn
    if _backup is None:
        return "I backup non sono configurati su questo server."
    if _is_admin is not None and not _is_admin(_turn().user_id):
        return "I backup sono riservati agli amministratori (DEVOPS_ADMINS)."
    return None


from langchain_core.tools import tool  # noqa: E402


@tool
async def backup_status() -> str:
    """Stato dei backup del server: ultimo backup, dimensione, quanti ce ne sono sul server e su Google Drive,
    esito dell'ultima prova di ripristino ed eventuali problemi."""
    if err := _check():
        return err
    probs = _backup.problems()
    return _backup.summary() + ("\nProblemi: " + "; ".join(probs) if probs else "")


@tool
async def backup_now(prova_ripristino: bool = False) -> str:
    """Fa subito un backup completo (database, memoria, progetti) e lo copia su Google Drive. Con
    prova_ripristino=true, dopo prova anche ad aprirlo e controllarlo. Ci vuole qualche minuto."""
    if err := _check():
        return err
    res = await _backup.run("a mano")
    if not res["ok"]:
        return f"Backup non riuscito: {res['error']}"
    out = f"Backup fatto: {res['file']}, {res['size'] / 1e6:.1f} MB, {res['drive']}."
    if prova_ripristino:
        v = await _backup.verify()
        out += f" Prova di ripristino: {'OK' if v['ok'] else 'NON riuscita'} ({v['message']})."
    return out


BACKUP_TOOLS = [backup_status, backup_now]
