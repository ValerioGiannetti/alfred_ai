"""Google Drive: copia esterna dei backup (backup.py) e documenti dati apposta ad Alfred (drive_docs.py).

- Backup, permesso `drive.file`: Alfred scrive SOLO nella cartella "Alfred backup" che ha creato lui. I backup
  arrivano qui già cifrati.
- Documenti, permesso `drive.readonly`: Alfred LEGGE solo dentro la cartella "Alfred" (Biblioteca e Da analizzare),
  dove l'utente mette apposta i file per gli esperti. Non scrive, non cancella e non guarda il resto del Drive.

Caricamento "resumable" in una sola richiesta in streaming: il file non passa mai tutto in memoria.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import AsyncIterator

from .oauth import GoogleAuth

FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"


async def _chunks(path: Path, size: int = 4 * 1024 * 1024) -> AsyncIterator[bytes]:
    with path.open("rb") as f:
        while chunk := f.read(size):
            yield chunk


class Drive:
    def __init__(self, auth: GoogleAuth):
        self.auth = auth

    async def folder(self, uid: str, name: str) -> str:
        """Id della cartella `name` creata da Alfred (la crea se non c'è)."""
        q = f"name = '{name}' and mimeType = '{FOLDER_MIME}' and trashed = false"
        r = await self.auth.request(uid, "GET", FILES, params={"q": q, "fields": "files(id,name)", "spaces": "drive"})
        files = r.json().get("files") or []
        if files:
            return files[0]["id"]
        r = await self.auth.request(uid, "POST", FILES, json={"name": name, "mimeType": FOLDER_MIME},
                                    params={"fields": "id"})
        return r.json()["id"]

    async def upload(self, uid: str, path: Path, folder_id: str, mime: str = "application/octet-stream") -> dict:
        path = Path(path)
        size = os.path.getsize(path)
        r = await self.auth.request(
            uid, "POST", UPLOAD, params={"uploadType": "resumable", "fields": "id,name,size"},
            json={"name": path.name, "parents": [folder_id]},
            headers={"X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(size)})
        session = r.headers["Location"]
        r = await self.auth.request(uid, "PUT", session, content=_chunks(path),
                                    headers={"Content-Length": str(size), "Content-Type": mime}, timeout=3600)
        return r.json()

    async def list(self, uid: str, folder_id: str) -> list[dict]:
        out, token = [], None
        while True:
            params = {"q": f"'{folder_id}' in parents and trashed = false", "pageSize": 200,
                      "fields": "nextPageToken,files(id,name,size,createdTime)", "orderBy": "createdTime"}
            if token:
                params["pageToken"] = token
            r = await self.auth.request(uid, "GET", FILES, params=params)
            d = r.json()
            out += d.get("files") or []
            token = d.get("nextPageToken")
            if not token:
                return out

    async def delete(self, uid: str, file_id: str) -> None:
        await self.auth.request(uid, "DELETE", f"{FILES}/{file_id}")


    # ------------------------------------------------------------------ lettura (drive_docs.py)
    # Tipi di Google (Documenti, Fogli, Presentazioni): si esportano come testo; gli altri si scaricano.
    EXPORT = {"application/vnd.google-apps.document": ("text/plain", ".txt"),
              "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
              "application/vnd.google-apps.presentation": ("text/plain", ".txt")}
    FIELDS = "id,name,mimeType,modifiedTime,size,webViewLink,md5Checksum"

    async def find_folder(self, uid: str, name: str, parent: str | None = None) -> str | None:
        """Id della cartella `name` (dentro `parent`, o in "Il mio Drive"), senza crearla."""
        safe = name.replace("\\", "\\\\").replace("'", "\\'")
        q = f"name = '{safe}' and mimeType = '{FOLDER_MIME}' and trashed = false and '{parent or 'root'}' in parents"
        r = await self.auth.request(uid, "GET", FILES, params={"q": q, "fields": "files(id,name)", "spaces": "drive"})
        files = r.json().get("files") or []
        return files[0]["id"] if files else None

    async def create_folder(self, uid: str, name: str, parent: str | None = None) -> str:
        body = {"name": name, "mimeType": FOLDER_MIME, **({"parents": [parent]} if parent else {})}
        r = await self.auth.request(uid, "POST", FILES, json=body, params={"fields": "id"})
        return r.json()["id"]

    async def files(self, uid: str, folder_id: str, depth: int = 2) -> list[dict]:
        """File (non cartelle) dentro `folder_id`, anche nelle sottocartelle fino a `depth` livelli.
        Ogni file ha `path`: le sottocartelle in cui si trova ("Contratti/Casa")."""
        out, todo = [], [(folder_id, "", 0)]
        while todo:
            fid, path, level = todo.pop(0)
            token = None
            while True:
                params = {"q": f"'{fid}' in parents and trashed = false", "pageSize": 200,
                          "fields": f"nextPageToken,files({self.FIELDS})", "orderBy": "name"}
                if token:
                    params["pageToken"] = token
                d = (await self.auth.request(uid, "GET", FILES, params=params)).json()
                for f in d.get("files") or []:
                    if f.get("mimeType") == FOLDER_MIME:
                        if level < depth:
                            todo.append((f["id"], f"{path}{f['name']}/", level + 1))
                    else:
                        out.append({**f, "path": path})
                token = d.get("nextPageToken")
                if not token:
                    break
        return out

    async def download(self, uid: str, f: dict, max_bytes: int) -> tuple[bytes, str, str]:
        """(contenuto, mime, nome per riconoscere il formato). I tipi di Google si esportano come testo."""
        mime = f.get("mimeType") or ""
        if mime in self.EXPORT:
            out_mime, ext = self.EXPORT[mime]
            r = await self.auth.request(uid, "GET", f"{FILES}/{f['id']}/export", params={"mimeType": out_mime},
                                        timeout=120)
            return r.content[:max_bytes], out_mime, f["name"] + ext
        if mime.startswith("application/vnd.google-apps"):
            raise ValueError("tipo di Google non leggibile (moduli, disegni, mappe…)")
        if int(f.get("size") or 0) > max_bytes:
            raise ValueError(f"file troppo grande (oltre {max_bytes // (1024 * 1024)} MB)")
        r = await self.auth.request(uid, "GET", f"{FILES}/{f['id']}", params={"alt": "media"}, timeout=300)
        return r.content, mime, f["name"]
