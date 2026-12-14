"""Google Drive, solo per la copia esterna dei backup di Alfred (backup.py).

Permesso `drive.file`: Alfred vede e tocca SOLO i file che ha creato lui (la cartella "Alfred backup" e i backup
dentro), mai il resto del Drive dell'utente. I backup arrivano qui già cifrati.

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
