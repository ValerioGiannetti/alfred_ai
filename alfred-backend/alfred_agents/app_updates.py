"""Aggiornamento automatico dell'app Android dal server di Alfred (solo Android: il desktop si aggiorna a mano).

Percorso di una versione nuova:
1. merge su main → il workflow Android compila l'APK firmato con la chiave fissa e versionCode = numero della build;
2. lo carica sul server con deploy/publish_apk.sh: nel volume dei dati, in `/data/app/android/`, prima
   `alfred.apk` e per ultimo `version.json` (versionCode, versionName, sha256, size, notes);
3. `watch()` controlla `version.json` ogni minuto: se la versione è nuova la annuncia alle app collegate
   (`app.update` sul WebSocket) e manda ai telefoni una push di soli dati (`type=app.update`), che sveglia l'app
   anche chiusa;
4. l'app scarica l'APK da `/app/android/alfred.apk` (solo con il token della famiglia), controlla l'impronta
   SHA-256 e si installa da sola (da Android 12 senza tocchi, dopo il primo aggiornamento).

Le versioni già annunciate sono ricordate in `.annunciata`, così un riavvio del server non ripete la push.
Spiegazione completa in docs/AGGIORNAMENTI.md.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

log = logging.getLogger(__name__)

APK = "alfred.apk"
MANIFEST = "version.json"
ANNOUNCED = ".annunciata"


@dataclass
class Release:
    version_code: int
    version_name: str
    sha256: str
    size: int
    notes: str = ""

    def to_dict(self) -> dict:
        return {"versionCode": self.version_code, "versionName": self.version_name, "sha256": self.sha256,
                "size": self.size, "notes": self.notes, "url": "/app/android/alfred.apk"}


class AppUpdates:
    def __init__(self, folder: Path):
        self.folder = Path(folder)

    @property
    def apk(self) -> Path:
        return self.folder / APK

    def latest(self) -> Release | None:
        """L'ultima versione pubblicata, se il manifest è valido e l'APK c'è davvero (della dimensione giusta)."""
        try:
            d = json.loads((self.folder / MANIFEST).read_text(encoding="utf-8"))
            rel = Release(int(d["versionCode"]), str(d.get("versionName") or d["versionCode"]),
                          str(d["sha256"]).lower(), int(d["size"]), str(d.get("notes") or "")[:300])
        except FileNotFoundError:
            return None
        except (ValueError, KeyError, TypeError):
            log.warning("Manifest dell'aggiornamento Android non valido: %s", self.folder / MANIFEST)
            return None
        try:
            if self.apk.stat().st_size != rel.size:
                log.warning("APK dell'aggiornamento incompleto o diverso dal manifest (%s)", self.apk)
                return None
        except FileNotFoundError:
            return None
        return rel

    def announced(self) -> int:
        try:
            return int((self.folder / ANNOUNCED).read_text().strip() or 0)
        except (FileNotFoundError, ValueError):
            return 0

    def mark_announced(self, code: int) -> None:
        try:
            (self.folder / ANNOUNCED).write_text(str(code))
        except OSError:
            log.warning("Non riesco a ricordare la versione annunciata in %s", self.folder)

    async def watch(self, announce: Callable[[Release], Awaitable[None]], interval: float = 60) -> None:
        """Annuncia ogni versione nuova una volta sola (anche dopo un riavvio del server)."""
        while True:
            try:
                rel = self.latest()
                if rel is not None and rel.version_code > self.announced():
                    log.info("Nuova versione dell'app Android: %s (%d)", rel.version_name, rel.version_code)
                    await announce(rel)
                    self.mark_announced(rel.version_code)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Controllo degli aggiornamenti dell'app non riuscito")
            await asyncio.sleep(interval)
