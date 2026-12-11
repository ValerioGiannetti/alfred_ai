"""Officina: i progetti che costruisci con Alfred (un bracciale con sensori, un'app, un mobile…).

Per ogni progetto:
- obiettivo e stato (attivo, in pausa, finito);
- componenti (distinta base): quantità, prezzo, link o datasheet, stato da comprare / ordinato / preso;
- passi in ordine, da spuntare;
- note: codice (firmware, script), schemi di collegamento, appunti, fonti. Il codice lungo vive qui, non in chat:
  la chat resta pulita e il codice si ritrova e si copia dall'app.
I progetti sono per utente.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .project_files import drawing_path
from .tools import _turn

log = logging.getLogger(__name__)

STATUSES = ("active", "paused", "done")
PART_STATUSES = ("da comprare", "ordinato", "preso")
NOTE_KINDS = ("codice", "schema", "nota", "fonte")
MAX_NOTE = 30_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, title TEXT NOT NULL, goal TEXT,
  status TEXT NOT NULL DEFAULT 'active', created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS project_parts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 1,
  price REAL, url TEXT, notes TEXT, status TEXT NOT NULL DEFAULT 'da comprare');
CREATE TABLE IF NOT EXISTS project_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, idx INTEGER NOT NULL, title TEXT NOT NULL,
  detail TEXT, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS project_notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL, lang TEXT, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS project_cad (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL,
  code TEXT NOT NULL, material TEXT NOT NULL DEFAULT 'pla', info TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS project_cad_files (
  cad_id INTEGER NOT NULL, fname TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY (cad_id, fname));
CREATE TABLE IF NOT EXISTS project_pcb (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL,
  summary TEXT NOT NULL, zip BLOB NOT NULL, version INTEGER NOT NULL DEFAULT 1, updated INTEGER NOT NULL,
  UNIQUE (project_id, name));
CREATE TABLE IF NOT EXISTS project_drawings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  spec TEXT NOT NULL, svg TEXT NOT NULL, updated INTEGER NOT NULL);
"""


def _geometry(spec) -> list:
    """Le forme di un disegno senza colori e finiture: serve a capire se un "nuovo design" è davvero nuovo."""
    if isinstance(spec, dict) and spec.get("template"):   # bracciale a capsula: contano misure e scelte
        return [spec.get(k) for k in ("template", "pod", "strap", "sensors", "charging", "wrist")]
    keep = ("type", "x", "y", "w", "h", "r", "cx", "cy", "d", "rx", "ry", "points", "x1", "y1", "x2", "y2")
    views = spec.get("views") if isinstance(spec, dict) else None
    return [[{k: s.get(k) for k in keep if k in s} for s in (v.get("shapes") or []) if isinstance(s, dict)]
            for v in (views or []) if isinstance(v, dict)]


def _now() -> int:
    return int(time.time() * 1000)


class Projects:
    def __init__(self, db, files=None):
        self.last_unchanged = False
        self.db = db
        self.files = files     # ProjectFiles (project_files.py): copia di ogni progetto come cartella sul server

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        cur = await self.db.execute("PRAGMA table_info(project_notes)")
        if "filename" not in {r[1] for r in await cur.fetchall()}:   # database creati prima dei file sul server
            await self.db.execute("ALTER TABLE project_notes ADD COLUMN filename TEXT")
        await self.db.commit()

    # ------------------------------------------------------------------ cartelle sul server
    async def _sync(self, uid: str, pid: int) -> None:
        """Riscrive la cartella del progetto dopo ogni modifica. Mai bloccante: un errore va solo nel log."""
        if self.files is None:
            return
        import asyncio
        try:
            p = await self.get(uid, pid)
            if p is None:
                await asyncio.to_thread(self.files.remove, uid, pid)
            else:
                await asyncio.to_thread(self.files.write, uid, p, await self._cad_binaries(pid))
        except Exception:  # noqa: BLE001
            log.exception("Cartella del progetto %s non aggiornata", pid)

    async def export_all(self) -> int:
        """All'avvio: scrive le cartelle di tutti i progetti (anche quelli creati prima di questa funzione)."""
        if self.files is None:
            return 0
        cur = await self.db.execute("SELECT user_id, id FROM projects")
        rows = await cur.fetchall()
        for uid, pid in rows:
            await self._sync(uid, pid)
        return len(rows)

    def folder(self, uid: str, p: dict) -> str | None:
        return self.files.relpath(uid, p) if self.files is not None else None

    # ------------------------------------------------------------------ lettura
    async def _owns(self, uid: str, pid: int) -> bool:
        cur = await self.db.execute("SELECT 1 FROM projects WHERE id=? AND user_id=?", (pid, uid))
        return await cur.fetchone() is not None

    async def list(self, uid: str, include_done: bool = True) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, title, goal, status, updated FROM projects WHERE user_id=?"
            + ("" if include_done else " AND status!='done'") + " ORDER BY status='done', updated DESC", (uid,))
        return [await self._full(dict(zip(("id", "title", "goal", "status", "updated"), r)))
                for r in await cur.fetchall()]

    async def get(self, uid: str, pid: int) -> dict | None:
        cur = await self.db.execute("SELECT id, title, goal, status, updated FROM projects WHERE id=? AND user_id=?",
                                    (pid, uid))
        row = await cur.fetchone()
        return await self._full(dict(zip(("id", "title", "goal", "status", "updated"), row))) if row else None

    async def _full(self, p: dict) -> dict:
        c = await self.db.execute("SELECT id, name, qty, price, url, notes, status FROM project_parts "
                                  "WHERE project_id=? ORDER BY id", (p["id"],))
        p["parts"] = [dict(zip(("id", "name", "qty", "price", "url", "notes", "status"), r)) for r in await c.fetchall()]
        c = await self.db.execute("SELECT idx, title, detail, done FROM project_steps WHERE project_id=? ORDER BY idx",
                                  (p["id"],))
        p["steps"] = [{"idx": r[0], "title": r[1], "detail": r[2], "done": bool(r[3])} for r in await c.fetchall()]
        c = await self.db.execute("SELECT id, kind, title, body, lang, updated, filename FROM project_notes "
                                  "WHERE project_id=? ORDER BY kind, updated DESC", (p["id"],))
        p["notes"] = [dict(zip(("id", "kind", "title", "body", "lang", "updated", "filename"), r))
                      for r in await c.fetchall()]
        c = await self.db.execute("SELECT id, kind, title, spec, svg, updated FROM project_drawings "
                                  "WHERE project_id=? ORDER BY updated DESC, id DESC", (p["id"],))
        p["drawings"] = [dict(zip(("id", "kind", "title", "spec", "svg", "updated"), r)) for r in await c.fetchall()]
        c = await self.db.execute("SELECT c.id, c.name, c.title, c.material, c.info, c.version, c.updated, "
                                  "(SELECT group_concat(fname, '|') FROM project_cad_files f WHERE f.cad_id=c.id) "
                                  "FROM project_cad c WHERE c.project_id=? ORDER BY c.updated DESC", (p["id"],))
        p["cad"] = [{"id": r[0], "name": r[1], "title": r[2], "material": r[3], "info": json.loads(r[4] or "{}"),
                     "version": r[5], "updated": r[6], "files": sorted((r[7] or "").split("|")) if r[7] else []}
                    for r in await c.fetchall()]
        c = await self.db.execute("SELECT id, name, title, summary, version, updated FROM project_pcb "
                                  "WHERE project_id=? ORDER BY updated DESC", (p["id"],))
        p["pcb"] = [{"id": r[0], "name": r[1], "title": r[2], "summary": json.loads(r[3] or "{}"), "version": r[4],
                     "updated": r[5]} for r in await c.fetchall()]
        p["cost"] = round(sum((x["price"] or 0) * (x["qty"] or 1) for x in p["parts"]), 2)
        p["to_buy"] = round(sum((x["price"] or 0) * (x["qty"] or 1) for x in p["parts"] if x["status"] != "preso"), 2)
        nxt = next((s for s in p["steps"] if not s["done"]), None)
        p["next_step"] = nxt["title"] if nxt else None
        return p

    async def app_data(self, uid: str) -> dict:
        return {"projects": [{
            "id": p["id"], "title": p["title"], "goal": p["goal"], "status": p["status"], "cost": p["cost"],
            "toBuy": p["to_buy"], "nextStep": p["next_step"],
            "parts": [{k: x[k] for k in ("id", "name", "qty", "price", "url", "notes", "status")} for x in p["parts"]],
            "steps": p["steps"],
            "notes": [{"id": n["id"], "kind": n["kind"], "title": n["title"], "body": n["body"], "lang": n["lang"],
                       "updated": n["updated"], "filename": n["filename"]} for n in p["notes"]],
            "drawings": [{"id": d["id"], "kind": d["kind"], "title": d["title"], "svg": d["svg"],
                          "updated": d["updated"], "file": drawing_path(d)} for d in p["drawings"]],
            "models": [{"id": m["id"], "name": m["name"], "title": m["title"], "material": m["material"],
                        "version": m["version"], "updated": m["updated"], "files": m["files"],
                        "size": m["info"].get("ingombro_totale_mm"), "mass": m["info"].get("massa_totale_g"),
                        "parts": [{"name": x["nome"], "mass": x.get("massa_g"), "color": x.get("colore"),
                                   "size": x.get("ingombro_mm"),
                                   "orientation": (x.get("stampa") or {}).get("orientamento_consigliato")}
                                  for x in m["info"].get("pezzi", [])],
                        "warnings": m["info"].get("avvisi", []), "folder": f"cad/{m['name']}"}
                       for m in p.get("cad", [])],
            "pcbs": [{"id": b["id"], "name": b["name"], "title": b["title"], "version": b["version"],
                      "updated": b["updated"], "size": b["summary"].get("size_mm"),
                      "parts": len(b["summary"].get("parts", [])), "nets": len(b["summary"].get("nets", [])),
                      "warnings": b["summary"].get("warnings", []), "folder": f"pcb/{b['name']}"}
                     for b in p.get("pcb", [])],
            "folder": self.folder(uid, p),
        } for p in await self.list(uid)]}

    async def overview(self, uid: str) -> list[dict]:
        """Progetti attivi in breve, per il quadro della giornata."""
        out = []
        for p in await self.list(uid, include_done=False):
            if p["status"] != "active":
                continue
            done = sum(1 for s in p["steps"] if s["done"])
            waiting = sum(1 for x in p["parts"] if x["status"] == "ordinato")
            out.append({"title": p["title"], "done": done, "total": len(p["steps"]), "next": p["next_step"],
                        "ordered": waiting})
        return out

    # ------------------------------------------------------------------ scrittura
    async def _touch(self, pid: int) -> None:
        await self.db.execute("UPDATE projects SET updated=? WHERE id=?", (_now(), pid))

    async def create(self, uid: str, title: str, goal: str | None) -> int:
        now = _now()
        cur = await self.db.execute("INSERT INTO projects(user_id,title,goal,status,created,updated) VALUES(?,?,?,?,?,?)",
                                    (uid, title.strip()[:80], (goal or "").strip()[:400] or None, "active", now, now))
        await self.db.commit()
        await self._sync(uid, cur.lastrowid)
        return cur.lastrowid

    async def set_status(self, uid: str, pid: int, status: str) -> bool:
        if status not in STATUSES or not await self._owns(uid, pid):
            return False
        await self.db.execute("UPDATE projects SET status=?, updated=? WHERE id=?", (status, _now(), pid))
        await self.db.commit()
        await self._sync(uid, pid)
        return True

    async def add_parts(self, uid: str, pid: int, parts: list[dict]) -> int:
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        for x in parts[:60]:
            await self.db.execute(
                "INSERT INTO project_parts(project_id,name,qty,price,url,notes,status) VALUES(?,?,?,?,?,?,?)",
                (pid, str(x["name"]).strip()[:120], max(1, int(x.get("qty") or 1)),
                 float(x["price"]) if x.get("price") not in (None, "") else None,
                 _safe_url(x.get("url")), (x.get("notes") or None),
                 x.get("status") if x.get("status") in PART_STATUSES else "da comprare"))
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return min(len(parts), 60)

    async def update_part(self, uid: str, pid: int, part_id: int, status: str | None = None,
                          price: float | None = None, url: str | None = None, qty: int | None = None) -> bool:
        if not await self._owns(uid, pid) or (status is not None and status not in PART_STATUSES):
            return False
        cur = await self.db.execute(
            "UPDATE project_parts SET status=coalesce(?,status), price=coalesce(?,price), url=coalesce(?,url), "
            "qty=coalesce(?,qty) WHERE id=? AND project_id=?",
            (status, price, _safe_url(url), qty, part_id, pid))
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return cur.rowcount > 0

    async def add_steps(self, uid: str, pid: int, steps: list[dict], after: int | None = None) -> int:
        """Aggiunge passi in coda (o dopo il passo `after`, rinumerando i successivi)."""
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        cur = await self.db.execute("SELECT coalesce(max(idx),0) FROM project_steps WHERE project_id=?", (pid,))
        last = (await cur.fetchone())[0]
        start = last if after is None or after >= last else max(0, after)
        steps = steps[:40]
        if start < last:
            await self.db.execute("UPDATE project_steps SET idx=idx+? WHERE project_id=? AND idx>?",
                                  (len(steps), pid, start))
        for i, s in enumerate(steps, start + 1):
            await self.db.execute("INSERT INTO project_steps(project_id,idx,title,detail) VALUES(?,?,?,?)",
                                  (pid, i, str(s["title"]).strip()[:160], (s.get("detail") or None)))
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return len(steps)

    async def set_step(self, uid: str, pid: int, idx: int, done: bool) -> bool:
        if not await self._owns(uid, pid):
            return False
        cur = await self.db.execute("UPDATE project_steps SET done=? WHERE project_id=? AND idx=?", (int(done), pid, idx))
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return cur.rowcount > 0

    async def save_note(self, uid: str, pid: int, kind: str, title: str, body: str, lang: str | None = None,
                        note_id: int | None = None, filename: str | None = None) -> int:
        """Nuova nota, o sostituisce quella con `note_id`, con lo stesso file o con lo stesso titolo: una nuova
        versione del firmware prende il posto della vecchia invece di accumularsi. `filename` = percorso del file
        nella cartella del progetto sul server (es. 'firmware/main.ino'); se non è valido si ignora."""
        from .project_files import safe_relpath
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        kind = kind if kind in NOTE_KINDS else "nota"
        body = body[:MAX_NOTE]
        filename = safe_relpath(filename)
        if note_id is None and filename:
            c = await self.db.execute("SELECT id FROM project_notes WHERE project_id=? AND filename=?", (pid, filename))
            row = await c.fetchone()
            note_id = row[0] if row else None
        if note_id is None:
            c = await self.db.execute("SELECT id FROM project_notes WHERE project_id=? AND lower(title)=lower(?)",
                                      (pid, title.strip()))
            row = await c.fetchone()
            note_id = row[0] if row else None
        if note_id is not None:
            cur = await self.db.execute(
                "UPDATE project_notes SET kind=?, title=?, body=?, lang=?, updated=?, filename=coalesce(?, filename) "
                "WHERE id=? AND project_id=?",
                (kind, title.strip()[:120], body, lang, _now(), filename, note_id, pid))
            if cur.rowcount:
                await self._touch(pid)
                await self.db.commit()
                await self._sync(uid, pid)
                return note_id
        cur = await self.db.execute(
            "INSERT INTO project_notes(project_id,kind,title,body,lang,updated,filename) VALUES(?,?,?,?,?,?,?)",
            (pid, kind, title.strip()[:120], body, lang, _now(), filename))
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return cur.lastrowid

    async def save_drawing(self, uid: str, pid: int, kind: str, title: str, spec: dict,
                           drawing_id: int | None = None) -> tuple[int | None, list[str]]:
        """Disegna (drawings.render) e salva. Stesso titolo o `drawing_id` = nuova versione dello stesso disegno.
        Ritorna (id, problemi): con problemi non salva niente."""
        from .drawings import render
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        svg, problems = render(kind, spec)
        if problems:
            return None, problems
        title = (title or "Disegno").strip()[:120]
        spec_json = json.dumps(spec, ensure_ascii=False)
        if drawing_id is None:
            c = await self.db.execute("SELECT id FROM project_drawings WHERE project_id=? AND lower(title)=lower(?)",
                                      (pid, title))
            row = await c.fetchone()
            drawing_id = row[0] if row else None
        if drawing_id is None and kind == "prodotto":
            # un prodotto ha un solo design: un nuovo design (anche con un altro titolo) sostituisce il vecchio;
            # le varianti di colore stanno dentro (colorways)
            c = await self.db.execute("SELECT id FROM project_drawings WHERE project_id=? AND kind='prodotto' "
                                      "ORDER BY updated DESC LIMIT 1", (pid,))
            row = await c.fetchone()
            drawing_id = row[0] if row else None
        self.last_unchanged = False
        if drawing_id is not None:
            c = await self.db.execute("SELECT spec FROM project_drawings WHERE id=? AND project_id=?",
                                      (drawing_id, pid))
            row = await c.fetchone()
            if row:
                try:
                    self.last_unchanged = _geometry(json.loads(row[0])) == _geometry(spec)
                except ValueError:
                    pass
        did = None
        if drawing_id is not None:
            cur = await self.db.execute("UPDATE project_drawings SET kind=?, title=?, spec=?, svg=?, updated=? "
                                        "WHERE id=? AND project_id=?", (kind, title, spec_json, svg, _now(),
                                                                        drawing_id, pid))
            did = drawing_id if cur.rowcount else None
        if did is None:
            cur = await self.db.execute("INSERT INTO project_drawings(project_id,kind,title,spec,svg,updated) "
                                        "VALUES(?,?,?,?,?,?)", (pid, kind, title, spec_json, svg, _now()))
            did = cur.lastrowid
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return did, []

    # ------------------------------------------------------------------ modelli 3D
    async def save_cad(self, uid: str, pid: int, name: str, title: str, code: str, material: str, info: dict,
                       files: dict[str, bytes]) -> tuple[int, int, bool]:
        """Salva un modello 3D (stesso nome = nuova versione). Ritorna (id, versione, uguale_a_prima)."""
        if not await self._owns(uid, pid):
            raise KeyError(pid)
        c = await self.db.execute("SELECT id, version, code FROM project_cad WHERE project_id=? AND name=?",
                                  (pid, name))
        row = await c.fetchone()
        same = bool(row and " ".join(row[2].split()) == " ".join(code.split()))
        info_json = json.dumps(info, ensure_ascii=False)
        if row:
            cid, version = row[0], row[1] + 1
            # la versione precedente resta per l'ologramma "evoluzione" (prima → dopo)
            c = await self.db.execute("SELECT data FROM project_cad_files WHERE cad_id=? AND fname='modello.glb'",
                                      (cid,))
            prev = await c.fetchone()
            if prev and "modello.glb" in files and not same:
                files = {**files, "versione_precedente.glb": prev[0]}
            await self.db.execute("UPDATE project_cad SET title=?, code=?, material=?, info=?, version=?, updated=? "
                                  "WHERE id=?", (title, code, material, info_json, version, _now(), cid))
            await self.db.execute("DELETE FROM project_cad_files WHERE cad_id=?", (cid,))
        else:
            cur = await self.db.execute("INSERT INTO project_cad(project_id,name,title,code,material,info,version,"
                                        "updated) VALUES(?,?,?,?,?,?,1,?)",
                                        (pid, name, title, code, material, info_json, _now()))
            cid, version = cur.lastrowid, 1
        await self.db.executemany("INSERT INTO project_cad_files(cad_id,fname,data) VALUES(?,?,?)",
                                  [(cid, fn, data) for fn, data in files.items()])
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return cid, version, same

    async def cad(self, uid: str, cad_id: int | None = None, pid: int | None = None,
                  name: str | None = None) -> dict | None:
        q = ("SELECT c.id, c.project_id, c.name, c.title, c.code, c.material, c.info, c.version FROM project_cad c "
             "JOIN projects p ON p.id=c.project_id WHERE p.user_id=? AND ")
        if cad_id is not None:
            cur = await self.db.execute(q + "c.id=?", (uid, cad_id))
        else:
            cur = await self.db.execute(q + "c.project_id=? AND c.name=?", (uid, pid, name))
        row = await cur.fetchone()
        if not row:
            return None
        d = dict(zip(("id", "project_id", "name", "title", "code", "material", "info", "version"), row))
        d["info"] = json.loads(d["info"] or "{}")
        return d

    async def cad_file(self, uid: str, cad_id: int, fname: str) -> bytes | None:
        cur = await self.db.execute(
            "SELECT f.data FROM project_cad_files f JOIN project_cad c ON c.id=f.cad_id JOIN projects p "
            "ON p.id=c.project_id WHERE f.cad_id=? AND f.fname=? AND p.user_id=?", (cad_id, fname, uid))
        row = await cur.fetchone()
        return bytes(row[0]) if row else None

    async def _cad_binaries(self, pid: int) -> dict[str, bytes]:
        cur = await self.db.execute("SELECT c.name, f.fname, f.data FROM project_cad_files f JOIN project_cad c "
                                    "ON c.id=f.cad_id WHERE c.project_id=?", (pid,))
        out = {f"cad/{name}/{fname}": bytes(data) for name, fname, data in await cur.fetchall()}
        # circuiti stampati: lo zip si apre nella cartella pcb/<nome>/ (il progetto KiCad completo)
        import io
        import zipfile
        cur = await self.db.execute("SELECT name, zip FROM project_pcb WHERE project_id=?", (pid,))
        for name, blob in await cur.fetchall():
            with zipfile.ZipFile(io.BytesIO(bytes(blob))) as z:
                for info in z.infolist():
                    rel = info.filename.split("/", 1)[-1]
                    if not info.is_dir() and rel:
                        out[f"pcb/{name}/{rel}"] = z.read(info)
            out[f"pcb/{name}/{name}.zip"] = bytes(blob)
        return out

    async def save_pcb(self, uid: str, pid: int, name: str, title: str, summary: dict, zip_bytes: bytes
                       ) -> tuple[int, int]:
        """Salva (o aggiorna) un circuito stampato del progetto. Ritorna (id, versione)."""
        c = await self.db.execute("SELECT id, version FROM project_pcb WHERE project_id=? AND name=?", (pid, name))
        row = await c.fetchone()
        if row:
            bid, version = row[0], row[1] + 1
            await self.db.execute("UPDATE project_pcb SET title=?, summary=?, zip=?, version=?, updated=? WHERE id=?",
                                  (title, json.dumps(summary, ensure_ascii=False), zip_bytes, version, _now(), bid))
        else:
            cur = await self.db.execute("INSERT INTO project_pcb(project_id,name,title,summary,zip,version,updated) "
                                        "VALUES(?,?,?,?,?,1,?)", (pid, name, title,
                                                                  json.dumps(summary, ensure_ascii=False),
                                                                  zip_bytes, _now()))
            bid, version = cur.lastrowid, 1
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return bid, version

    async def pcb_zip(self, uid: str, pcb_id: int) -> tuple[str, bytes] | None:
        cur = await self.db.execute("SELECT b.name, b.zip FROM project_pcb b JOIN projects p ON p.id=b.project_id "
                                    "WHERE b.id=? AND p.user_id=?", (pcb_id, uid))
        row = await cur.fetchone()
        return (row[0], bytes(row[1])) if row else None

    async def drawing(self, uid: str, drawing_id: int) -> dict | None:
        cur = await self.db.execute(
            "SELECT d.id, d.project_id, d.kind, d.title, d.spec FROM project_drawings d JOIN projects p "
            "ON p.id=d.project_id WHERE d.id=? AND p.user_id=?", (drawing_id, uid))
        row = await cur.fetchone()
        return dict(zip(("id", "project_id", "kind", "title", "spec"), row)) if row else None

    async def note(self, uid: str, note_id: int) -> dict | None:
        cur = await self.db.execute(
            "SELECT n.id, n.project_id, n.kind, n.title, n.body, n.lang FROM project_notes n JOIN projects p "
            "ON p.id=n.project_id WHERE n.id=? AND p.user_id=?", (note_id, uid))
        row = await cur.fetchone()
        return dict(zip(("id", "project_id", "kind", "title", "body", "lang"), row)) if row else None

    async def delete_item(self, uid: str, pid: int, what: str, item_id: int) -> bool:
        if not await self._owns(uid, pid):
            return False
        if what == "part":
            cur = await self.db.execute("DELETE FROM project_parts WHERE id=? AND project_id=?", (item_id, pid))
        elif what == "note":
            cur = await self.db.execute("DELETE FROM project_notes WHERE id=? AND project_id=?", (item_id, pid))
        elif what == "drawing":
            cur = await self.db.execute("DELETE FROM project_drawings WHERE id=? AND project_id=?", (item_id, pid))
        elif what == "cad":
            await self.db.execute("DELETE FROM project_cad_files WHERE cad_id IN (SELECT id FROM project_cad "
                                  "WHERE id=? AND project_id=?)", (item_id, pid))
            cur = await self.db.execute("DELETE FROM project_cad WHERE id=? AND project_id=?", (item_id, pid))
        elif what == "pcb":
            cur = await self.db.execute("DELETE FROM project_pcb WHERE id=? AND project_id=?", (item_id, pid))
        elif what == "step":
            cur = await self.db.execute("DELETE FROM project_steps WHERE idx=? AND project_id=?", (item_id, pid))
            if cur.rowcount:
                await self.db.execute("UPDATE project_steps SET idx=idx-1 WHERE project_id=? AND idx>?", (pid, item_id))
        else:
            return False
        await self._touch(pid)
        await self.db.commit()
        await self._sync(uid, pid)
        return cur.rowcount > 0

    async def delete(self, uid: str, pid: int) -> bool:
        if not await self._owns(uid, pid):
            return False
        await self.db.execute("DELETE FROM project_cad_files WHERE cad_id IN (SELECT id FROM project_cad "
                              "WHERE project_id=?)", (pid,))
        for t in ("project_parts", "project_steps", "project_notes", "project_drawings", "project_cad", "project_pcb"):
            await self.db.execute(f"DELETE FROM {t} WHERE project_id=?", (pid,))
        await self.db.execute("DELETE FROM projects WHERE id=?", (pid,))
        await self.db.commit()
        await self._sync(uid, pid)          # progetto sparito: si toglie anche la cartella
        return True


def _safe_url(url: str | None) -> str | None:
    u = (url or "").strip()
    return u[:400] if u.startswith("https://") or u.startswith("http://") else None


# ---------------------------------------------------------------------------- tool
_projects: Projects | None = None
_on_deleted = None
DELETE_WORDS = re.compile(r"\b(?:elimin|cancell|rimuov|togli|butt|leva)\w*", re.I)


def configure(projects: Projects | None, on_deleted=None) -> None:
    global _projects, _on_deleted
    _projects = projects
    if on_deleted is not None:
        _on_deleted = on_deleted


def _changed() -> None:
    _turn().projects_changed = True


def _euro(v: float | None) -> str:
    return f"{v:.2f} €" if v is not None else "prezzo ?"


def project_text(p: dict, with_notes_body: bool = False) -> str:
    done = sum(1 for s in p["steps"] if s["done"])
    lines = [f"Progetto id={p['id']} · {p['title']} · stato {p['status']} · obiettivo: {p['goal'] or '-'}",
             f"Costo componenti {p['cost']:.2f} € (da comprare {p['to_buy']:.2f} €) · passi {done}/{len(p['steps'])}"]
    if p["parts"]:
        lines.append("Componenti:")
        lines += [f"  part_id={x['id']} · {x['qty']}× {x['name']} · {_euro(x['price'])} · {x['status']}"
                  + (f" · {x['url']}" if x["url"] else "") + (f" · {x['notes']}" if x["notes"] else "")
                  for x in p["parts"]]
    if p["steps"]:
        lines.append("Passi:")
        lines += [f"  {'✓' if s['done'] else '·'} {s['idx']}. {s['title']}" + (f" — {s['detail']}" if s["detail"] else "")
                  for s in p["steps"]]
    if p["notes"]:
        lines.append("Note (leggi il contenuto con project_note_read):")
        for n in p["notes"]:
            head = n["body"] if with_notes_body else " ".join(n["body"].split())[:80]
            file = f" · file {n['filename']}" if n.get("filename") else ""
            lines.append(f"  note_id={n['id']} · [{n['kind']}] {n['title']}{file} · {len(n['body'])} caratteri · {head}")
    if p.get("drawings"):
        lines.append("Disegni (modificali con project_drawing_read + project_drawing_save, stesso titolo):")
        lines += [f"  drawing_id={d['id']} · [{d['kind']}] {d['title']} · {drawing_path(d)}" for d in p["drawings"]]
    else:
        lines.append("Disegni: nessuno ancora (fai almeno quelli utili con project_drawing_save)")
    if p.get("cad"):
        lines.append("Modelli 3D (modificali con cad_read + cad_build, stesso nome):")
        for m in p["cad"]:
            i = m["info"]
            size = i.get("ingombro_totale_mm")
            lines.append(f"  cad_id={m['id']} · {m['name']} · {m['title']} · v{m['version']} · {m['material']}"
                         + (f" · {size[0]}×{size[1]}×{size[2]} mm" if size else "")
                         + f" · pezzi: {', '.join(x['nome'] for x in i.get('pezzi', []))}")
    if p.get("pcb"):
        lines.append("Circuiti stampati KiCad (per rifarli: project_pcb con lo stesso nome):")
        for b in p["pcb"]:
            s = b["summary"]
            lines.append(f"  pcb_id={b['id']} · {b['name']} · v{b['version']} · {s.get('size_mm')} mm · "
                         f"{len(s.get('parts', []))} componenti" + (f" · avvisi: {len(s['warnings'])}"
                                                                   if s.get("warnings") else ""))
    if _projects is not None and _projects.files is not None:
        lines.append(f"Cartella sul server: progetti/{_projects.files.relpath(_turn().user_id, p)}/")
    return "\n".join(lines)


@tool
async def projects_list() -> str:
    """Progetti dell'utente in breve (id, stato, avanzamento, prossimo passo)."""
    if _projects is None:
        return "Officina non disponibile."
    ps = await _projects.list(_turn().user_id)
    if not ps:
        return "Nessun progetto."
    return "\n".join(f"id={p['id']} · {p['title']} · {p['status']} · passi "
                     f"{sum(1 for s in p['steps'] if s['done'])}/{len(p['steps'])} · prossimo: {p['next_step'] or '-'}"
                     for p in ps)


@tool
async def project_show(project_id: int) -> str:
    """Tutto il progetto: componenti (con part_id e stato), passi, elenco delle note. Guardalo prima di proporre
    modifiche: non ripetere quello che c'è già."""
    if _projects is None:
        return "Officina non disponibile."
    p = await _projects.get(_turn().user_id, project_id)
    return project_text(p) if p else "Progetto non trovato."


class PartIn(BaseModel):
    name: str = Field(description="Componente preciso, es. 'Seeed XIAO ESP32-S3', 'MAX30102 breakout'")
    qty: int = 1
    price: float | None = Field(default=None, description="Prezzo unitario in euro, solo se trovato con una fonte")
    url: str | None = Field(default=None, description="Link al datasheet o a un negozio (https)")
    notes: str | None = Field(default=None, description="A cosa serve o alternative")


class StepIn(BaseModel):
    title: str = Field(description="Passo concreto, verificabile")
    detail: str | None = Field(default=None, description="Come farlo, in breve")


class CreateInput(BaseModel):
    title: str
    goal: str | None = Field(default=None, description="Cosa deve fare il progetto finito, vincoli (budget, misure…)")
    parts: list[PartIn] = Field(default_factory=list)
    steps: list[StepIn] = Field(default_factory=list, description="5-15 passi in ordine, dal prototipo al finito")


def _d(x) -> dict:
    return x.model_dump() if hasattr(x, "model_dump") else dict(x)


@tool(args_schema=CreateInput)
async def project_create(title: str, goal: str | None = None, parts: list | None = None,
                         steps: list | None = None) -> str:
    """Crea un progetto nell'Officina, con componenti e passi iniziali se già chiari."""
    if _projects is None:
        return "Officina non disponibile."
    uid = _turn().user_id
    pid = await _projects.create(uid, title, goal)
    if parts:
        await _projects.add_parts(uid, pid, [_d(x) for x in parts])
    if steps:
        await _projects.add_steps(uid, pid, [_d(s) for s in steps])
    _changed()
    folder = ""
    if _projects.files is not None:
        p = await _projects.get(uid, pid)
        folder = f" Cartella sul server: progetti/{_projects.files.relpath(uid, p)}/" if p else ""
    return f"Progetto creato (id={pid}): {len(parts or [])} componenti, {len(steps or [])} passi.{folder}"


class PartsInput(BaseModel):
    project_id: int
    parts: list[PartIn]


@tool(args_schema=PartsInput)
async def project_parts_add(project_id: int, parts: list) -> str:
    """Aggiunge componenti alla distinta base del progetto."""
    if _projects is None:
        return "Officina non disponibile."
    try:
        n = await _projects.add_parts(_turn().user_id, project_id, [_d(x) for x in parts])
    except KeyError:
        return "Progetto non trovato."
    _changed()
    return f"{n} componenti aggiunti."


class PartUpdateInput(BaseModel):
    project_id: int
    part_id: int
    status: Literal["da comprare", "ordinato", "preso"] | None = None
    price: float | None = None
    url: str | None = None
    qty: int | None = None


@tool(args_schema=PartUpdateInput)
async def project_part_update(project_id: int, part_id: int, status: str | None = None, price: float | None = None,
                              url: str | None = None, qty: int | None = None) -> str:
    """Aggiorna un componente: stato (da comprare/ordinato/preso), prezzo, link, quantità."""
    if _projects is None:
        return "Officina non disponibile."
    ok = await _projects.update_part(_turn().user_id, project_id, part_id, status, price, url, qty)
    _changed()
    return "Componente aggiornato." if ok else "Progetto o componente non trovati."


class StepsInput(BaseModel):
    project_id: int
    steps: list[StepIn]
    after: int | None = Field(default=None, description="Inserisci dopo questo passo; vuoto = in fondo")


@tool(args_schema=StepsInput)
async def project_steps_add(project_id: int, steps: list, after: int | None = None) -> str:
    """Aggiunge passi al progetto (in fondo o dopo un passo)."""
    if _projects is None:
        return "Officina non disponibile."
    try:
        n = await _projects.add_steps(_turn().user_id, project_id, [_d(s) for s in steps], after)
    except KeyError:
        return "Progetto non trovato."
    _changed()
    return f"{n} passi aggiunti."


@tool
async def project_step_done(project_id: int, step_idx: int, done: bool = True) -> str:
    """Segna un passo come fatto (o di nuovo da fare)."""
    if _projects is None:
        return "Officina non disponibile."
    ok = await _projects.set_step(_turn().user_id, project_id, step_idx, done)
    _changed()
    return "Passo aggiornato." if ok else "Progetto o passo non trovati."


class NoteInput(BaseModel):
    project_id: int
    kind: Literal["codice", "schema", "nota", "fonte"] = Field(
        description="codice = firmware/script completo; schema = collegamenti pin per pin; nota = appunti; "
                    "fonte = datasheet e documentazione con link")
    title: str = Field(description="Es. 'Firmware ESP32 v1', 'Collegamenti sensori'. Stesso titolo = nuova versione")
    body: str = Field(description="Contenuto completo (il codice intero, non un estratto)")
    lang: str | None = Field(default=None, description="Linguaggio del codice: arduino, cpp, python, kotlin…")
    filename: str | None = Field(default=None, description=(
        "Percorso del file nella cartella del progetto sul server, come in un vero progetto: "
        "'firmware/bracciale.ino', 'platformio.ini', 'src/main.cpp', 'app/sync.py'. Per il codice mettilo "
        "sempre; per schemi e appunti è facoltativo. Stesso percorso = nuova versione dello stesso file"))
    note_id: int | None = Field(default=None, description="Per sostituire una nota esistente")


@tool(args_schema=NoteInput)
async def project_note_save(project_id: int, kind: str, title: str, body: str, lang: str | None = None,
                            filename: str | None = None, note_id: int | None = None) -> str:
    """Salva codice, schemi di collegamento, appunti o fonti nel progetto: finiscono anche come file nella cartella
    del progetto sul server. Il codice lungo va qui, non in chat: in chat dici solo cosa fa e il percorso del file."""
    if _projects is None:
        return "Officina non disponibile."
    from .project_files import note_path, safe_relpath
    uid = _turn().user_id
    try:
        nid = await _projects.save_note(uid, project_id, kind, title, body, lang, note_id, filename)
    except KeyError:
        return "Progetto non trovato."
    _changed()
    cut = " (troncata a 30.000 caratteri)" if len(body) > MAX_NOTE else ""
    bad = " Il percorso indicato non era valido: ho usato quello predefinito." if filename and not safe_relpath(
        filename) else ""
    where = ""
    if _projects.files is not None and kind != "fonte":
        p = await _projects.get(uid, project_id)
        n = next((x for x in p["notes"] if x["id"] == nid), None) if p else None
        if p and n:
            where = f" File sul server: progetti/{_projects.files.relpath(uid, p, note_path(n))}"
    return f"Nota salvata (note_id={nid}){cut}.{where}{bad}"


@tool
async def project_note_read(note_id: int) -> str:
    """Contenuto completo di una nota (es. il firmware da modificare)."""
    if _projects is None:
        return "Officina non disponibile."
    n = await _projects.note(_turn().user_id, note_id)
    if not n:
        return "Nota non trovata."
    return f"[{n['kind']}] {n['title']} (progetto {n['project_id']}{', ' + n['lang'] if n['lang'] else ''})\n{n['body']}"


class DrawingInput(BaseModel):
    project_id: int
    kind: Literal["collegamenti", "blocchi", "vista", "prodotto"]
    title: str = Field(description="Stesso titolo = nuova versione")
    spec: dict | str = Field(description="JSON del disegno nel formato del tipo (formati ed esempi: "
                                         "read_reference('disegni.md'))")
    drawing_id: int | None = Field(default=None, description="Per sostituire un disegno esistente")


@tool(args_schema=DrawingInput)
async def project_drawing_save(project_id: int, kind: str, title: str, spec, drawing_id: int | None = None) -> str:
    """Disegna il progetto: tu descrivi il contenuto in JSON, il server impagina il disegno (SVG) e lo salva nel
    progetto, nell'app e nella cartella sul server (disegni/). Se il JSON ha errori te li elenca: correggi e riprova."""
    if _projects is None:
        return "Officina non disponibile."
    if isinstance(spec, str):
        import json as _json
        try:
            spec = _json.loads(spec)
        except ValueError as e:
            return f"Disegno NON salvato: spec non è JSON valido ({e}). Rimandalo come oggetto JSON."
    uid = _turn().user_id
    try:
        did, problems = await _projects.save_drawing(uid, project_id, kind, title, spec, drawing_id)
    except KeyError:
        return "Progetto non trovato."
    if problems:
        return "Disegno NON salvato, da correggere:\n- " + "\n- ".join(problems[:15])
    _changed()
    where = ""
    if _projects.files is not None:
        p = await _projects.get(uid, project_id)
        d = next((x for x in p["drawings"] if x["id"] == did), None) if p else None
        if p and d:
            where = f" File sul server: progetti/{_projects.files.relpath(uid, p, drawing_path(d))}"
    warn = ""
    if getattr(_projects, "last_unchanged", False):
        warn = ("\nATTENZIONE: forme e misure sono IDENTICHE alla versione precedente (sono cambiati solo colori o "
                "testi). Se l'utente ha chiesto un design diverso, ripensa forme e proporzioni e salva di nuovo.")
    return f"Disegno salvato (drawing_id={did}): si vede nell'app, nella scheda del progetto.{where}{warn}"


@tool
async def project_drawing_read(drawing_id: int) -> str:
    """Il JSON di un disegno già fatto, per modificarlo (poi project_drawing_save con lo stesso titolo)."""
    if _projects is None:
        return "Officina non disponibile."
    d = await _projects.drawing(_turn().user_id, drawing_id)
    if not d:
        return "Disegno non trovato."
    return f"[{d['kind']}] {d['title']} (progetto {d['project_id']})\n{d['spec']}"


@tool
async def project_status(project_id: int, status: Literal["active", "paused", "done"]) -> str:
    """Mette il progetto in pausa, lo riattiva o lo segna come finito."""
    if _projects is None:
        return "Officina non disponibile."
    ok = await _projects.set_status(_turn().user_id, project_id, status)
    _changed()
    return "Stato aggiornato." if ok else "Progetto non trovato."


class DeleteInput(BaseModel):
    project_id: int
    what: Literal["project", "part", "step", "note", "drawing", "cad", "pcb"]
    item_id: int | None = Field(default=None,
                                description="part_id, numero del passo, note_id, drawing_id, cad_id o pcb_id")


@tool(args_schema=DeleteInput)
async def project_delete(project_id: int, what: str, item_id: int | None = None) -> str:
    """Elimina un componente, un passo, una nota o il progetto intero. Solo se l'utente chiede esplicitamente di
    eliminare; per fermarlo usa project_status. Il progetto intero chiede conferma nell'app."""
    if _projects is None:
        return "Officina non disponibile."
    t = _turn()
    if not DELETE_WORDS.search(t.user_text or ""):
        t.refused_actions.append("eliminazione")
        return "NON eliminato: l'utente non ha chiesto di eliminare. Chiedi prima se vuole davvero cancellarlo."
    uid = t.user_id
    if what != "project":
        ok = item_id is not None and await _projects.delete_item(uid, project_id, what, item_id)
        t.projects_changed = True
        return "Eliminato." if ok else "Non trovato."
    p = await _projects.get(uid, project_id)
    if p is None:
        return "Progetto non trovato."
    from . import assistant_tools as at
    if at._actions is None:
        return "Eliminazione non disponibile."
    projects, notify = _projects, _on_deleted

    async def execute():
        ok = await projects.delete(uid, project_id)
        if ok and notify is not None:
            await notify(uid)
        return {"status": "done" if ok else "failed",
                "message": f"Progetto «{p['title']}» eliminato" if ok else "Progetto non trovato"}

    return await at._propose("project.delete", f"Elimina il progetto «{p['title']}»",
                       f"{len(p['parts'])} componenti, {len(p['steps'])} passi, {len(p['notes'])} note e "
                       f"{len(p['drawings'])} disegni.", execute,
                       ["Si cancellano anche codice e schemi salvati",
                        "Se vuoi solo fermarlo, chiedi di metterlo in pausa"], agent="Officina")


PROJECT_TOOLS = [projects_list, project_show, project_create, project_parts_add, project_part_update,
                 project_steps_add, project_step_done, project_note_save, project_note_read,
                 project_drawing_save, project_drawing_read, project_status,
                 project_delete]
