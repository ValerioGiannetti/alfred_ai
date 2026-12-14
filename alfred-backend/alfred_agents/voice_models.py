"""Modelli vocali Vosk serviti dal server: l'app li scarica UNA volta, invece di averli dentro l'APK.

Con i modelli dentro, l'APK pesava 313 MB e ogni aggiornamento automatico li riscaricava. Ora:
1. all'avvio il server controlla `DATA_DIR/voice_models/`: se manca un modello lo scarica dal sito di Vosk
   (alphacephei.com) una volta sola, in background, e ne calcola l'impronta SHA-256;
2. `GET /voice/models` (solo con il token della famiglia) dice quali modelli ci sono, con versione, dimensione e
   impronta; `GET /voice/models/<nome>.zip` li scarica;
3. l'app li scarica al primo avvio della voce (o quando cambia la versione), controlla l'impronta, li estrae e
   da lì in poi li usa dal telefono: gli aggiornamenti dell'app pesano pochi MB.

Modelli (stessi dello script dell'app `scripts/download_vosk_model.sh`):
- model-it  : vosk-model-small-it-0.22      comandi in italiano
- model-en  : vosk-model-small-en-us-0.15   la parola «Alfred»
- model-spk : vosk-model-spk-0.4            riconoscimento della tua voce
Spiegazione completa in docs/AGGIORNAMENTI.md.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import zipfile
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

MODELS = {
    "model-it": "vosk-model-small-it-0.22",
    "model-en": "vosk-model-small-en-us-0.15",
    "model-spk": "vosk-model-spk-0.4",
}
SOURCE = "https://alphacephei.com/vosk/models/{version}.zip"


class VoiceModels:
    def __init__(self, folder: Path, http: httpx.AsyncClient | None = None):
        self.folder = Path(folder)
        self.http = http
        self.index_file = self.folder / "index.json"
        self._lock = asyncio.Lock()

    def path(self, name: str) -> Path:
        return self.folder / f"{name}.zip"

    def index(self) -> dict:
        try:
            return json.loads(self.index_file.read_text())
        except (OSError, ValueError):
            return {}

    def manifest(self) -> list[dict]:
        """I modelli pronti da scaricare (solo quelli completi e verificati)."""
        idx = self.index()
        out = []
        for name, version in MODELS.items():
            e = idx.get(name)
            if e and e.get("version") == version and self.path(name).is_file() and \
                    self.path(name).stat().st_size == e["size"]:
                out.append({"name": name, "version": version, "size": e["size"], "sha256": e["sha256"],
                            "url": f"/voice/models/{name}.zip"})
        return out

    async def ensure(self) -> list[str]:
        """Scarica i modelli che mancano (o di versione diversa). Ritorna i nomi scaricati."""
        async with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            idx, done = self.index(), []
            for name, version in MODELS.items():
                e = idx.get(name)
                if e and e.get("version") == version and self.path(name).is_file():
                    continue
                try:
                    idx[name] = await self._download(name, version)
                    self.index_file.write_text(json.dumps(idx, indent=1))
                    done.append(name)
                except Exception:  # noqa: BLE001
                    log.exception("Modello vocale %s non scaricato", version)
            return done

    async def _download(self, name: str, version: str) -> dict:
        part = self.folder / f"{name}.zip.part"
        h = hashlib.sha256()
        own = self.http is None
        http = self.http or httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True)
        try:
            async with http.stream("GET", SOURCE.format(version=version)) as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    async for chunk in r.aiter_bytes(1024 * 1024):
                        f.write(chunk)
                        h.update(chunk)
        finally:
            if own:
                await http.aclose()
        try:                                             # è davvero lo zip del modello?
            with zipfile.ZipFile(part) as z:
                ok = any(n.startswith(f"{version}/") for n in z.namelist())
        except zipfile.BadZipFile:
            ok = False
        if not ok:
            part.unlink(missing_ok=True)
            raise ValueError(f"lo zip scaricato non contiene la cartella {version}")
        part.rename(self.path(name))
        size = self.path(name).stat().st_size
        log.info("Modello vocale %s pronto (%.0f MB)", version, size / 1e6)
        return {"version": version, "size": size, "sha256": h.hexdigest()}
