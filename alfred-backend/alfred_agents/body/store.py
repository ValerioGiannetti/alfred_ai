"""Scansioni del corpo: misure, analisi della foto, risultati e file (foto, avatar, tavola) sul server dell'utente.

Le foto sono dati sensibili: restano solo nel database del server di casa/VPS dell'utente, si scaricano solo con il
suo token e si cancellano con la scansione (o tutte insieme)."""
from __future__ import annotations

import json
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS body_scans (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, created INTEGER NOT NULL,
  measures TEXT NOT NULL, vision TEXT, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS body_scan_files (
  scan_id INTEGER NOT NULL, fname TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY (scan_id, fname));
CREATE INDEX IF NOT EXISTS body_scans_user ON body_scans(user_id, created);
"""


class BodyStore:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def add(self, uid: str, measures: dict, vision: dict | None, result: dict, files: dict[str, bytes]) -> int:
        cur = await self.db.execute(
            "INSERT INTO body_scans(user_id,created,measures,vision,result) VALUES(?,?,?,?,?)",
            (uid, int(time.time() * 1000), json.dumps(measures, ensure_ascii=False),
             json.dumps(vision, ensure_ascii=False) if vision else None, json.dumps(result, ensure_ascii=False)))
        sid = cur.lastrowid
        await self.db.executemany("INSERT INTO body_scan_files(scan_id,fname,data) VALUES(?,?,?)",
                                  [(sid, k, v) for k, v in files.items()])
        await self.db.commit()
        return sid

    async def list(self, uid: str, limit: int = 24) -> list[dict]:
        cur = await self.db.execute(
            "SELECT s.id, s.created, s.measures, s.vision, s.result, (SELECT group_concat(fname, '|') FROM "
            "body_scan_files f WHERE f.scan_id=s.id) FROM body_scans s WHERE s.user_id=? ORDER BY s.created DESC "
            "LIMIT ?", (uid, limit))
        out = []
        for r in await cur.fetchall():
            out.append({"id": r[0], "created": r[1], "measures": json.loads(r[2]),
                        "vision": json.loads(r[3]) if r[3] else None, "result": json.loads(r[4]),
                        "files": sorted((r[5] or "").split("|")) if r[5] else []})
        return out

    async def latest(self, uid: str) -> dict | None:
        rows = await self.list(uid, 1)
        return rows[0] if rows else None

    async def file(self, uid: str, sid: int, fname: str) -> bytes | None:
        cur = await self.db.execute(
            "SELECT f.data FROM body_scan_files f JOIN body_scans s ON s.id=f.scan_id WHERE f.scan_id=? AND "
            "f.fname=? AND s.user_id=?", (sid, fname, uid))
        row = await cur.fetchone()
        return bytes(row[0]) if row else None

    async def delete(self, uid: str, sid: int | None = None) -> int:
        q = "SELECT id FROM body_scans WHERE user_id=?" + (" AND id=?" if sid is not None else "")
        cur = await self.db.execute(q, (uid, sid) if sid is not None else (uid,))
        ids = [r[0] for r in await cur.fetchall()]
        for i in ids:
            await self.db.execute("DELETE FROM body_scan_files WHERE scan_id=?", (i,))
            await self.db.execute("DELETE FROM body_scans WHERE id=?", (i,))
        await self.db.commit()
        return len(ids)
