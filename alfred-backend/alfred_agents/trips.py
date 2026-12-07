"""Viaggi: viaggi della famiglia con itinerario, lista bagagli/da fare e documenti con scadenza.

Tutto condiviso per `household` (= familyId): se tu aggiungi una tappa, la vede anche chi parte con te.
Niente LLM qui: dati e regole (lista bagagli dalla durata, dal tipo di viaggio e dal meteo; controllo documenti).
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, title TEXT NOT NULL, destination TEXT NOT NULL,
  start_date TEXT NOT NULL, end_date TEXT NOT NULL, travelers TEXT NOT NULL DEFAULT '[]', style TEXT NOT NULL DEFAULT '[]',
  abroad INTEGER NOT NULL DEFAULT 0, transport TEXT, lodging TEXT, notes TEXT,
  status TEXT NOT NULL DEFAULT 'planned', created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS trips_h ON trips(household);
CREATE TABLE IF NOT EXISTS trip_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, trip_id INTEGER NOT NULL, day TEXT NOT NULL, time TEXT, title TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'attività', place TEXT, notes TEXT, booking_ref TEXT);
CREATE INDEX IF NOT EXISTS trip_items_t ON trip_items(trip_id);
CREATE TABLE IF NOT EXISTS trip_checklist (
  id INTEGER PRIMARY KEY AUTOINCREMENT, trip_id INTEGER NOT NULL, text TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'Bagaglio', checked INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS trip_checklist_t ON trip_checklist(trip_id);
CREATE TABLE IF NOT EXISTS travel_docs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, member TEXT NOT NULL, kind TEXT NOT NULL,
  expires TEXT, notes TEXT);
CREATE INDEX IF NOT EXISTS travel_docs_h ON travel_docs(household);
"""

ITEM_KINDS = ("trasporto", "alloggio", "attività", "cibo", "altro")
STYLES = ("città", "mare", "montagna", "neve", "lavoro", "campeggio", "bambini", "relax")
CHECK_CATEGORIES = ("Documenti", "Prima di partire", "Bagaglio", "Bagaglio a mano")
DOC_KINDS = ("carta d'identità", "passaporto", "patente", "tessera sanitaria", "visto", "assicurazione", "altro")
DOC_IT = {"id": "carta d'identità", "passport": "passaporto"}


def _now() -> int:
    return int(time.time() * 1000)


def nights(start: str, end: str) -> int:
    return max(0, (date.fromisoformat(end) - date.fromisoformat(start)).days)


# ---------------------------------------------------------------------------- lista bagagli
def packing_template(n_nights: int, style: list[str], abroad: bool = False, tmin: int | None = None,
                     tmax: int | None = None, rain: bool = False, flight: bool = False) -> list[tuple[str, str]]:
    """[(categoria, voce)] in base a durata, tipo di viaggio e meteo previsto. Regole semplici e spiegabili."""
    style = set(style)
    days = n_nights + 1
    changes = min(days, 7)                      # oltre la settimana si lava
    out: list[tuple[str, str]] = []
    add = lambda cat, *items: out.extend((cat, i) for i in items)  # noqa: E731

    add("Documenti", "Carta d'identità", "Tessera sanitaria", "Bancomat/carta di credito", "Biglietti e prenotazioni")
    if abroad:
        add("Documenti", "Passaporto (controlla la scadenza)", "Assicurazione sanitaria di viaggio")
    if "neve" in style or "montagna" in style or "campeggio" in style or not flight:
        add("Documenti", "Patente")

    add("Prima di partire", "Check-in online", "Spegnere caldaia/luci e chiudere l'acqua", "Svuotare il frigo",
        "Scaricare mappe offline")
    if abroad:
        add("Prima di partire", "Verificare roaming/eSIM", "Avvisare la banca del viaggio all'estero")
    if "bambini" in style:
        add("Prima di partire", "Giochi e snack per il viaggio")

    add("Bagaglio", f"Intimo ×{changes}", f"Calze ×{changes}", f"Magliette ×{max(2, changes - 1)}",
        "Pigiama", "Spazzolino e dentifricio", "Deodorante", "Farmaci personali", "Caricabatterie")
    if n_nights >= 3:
        add("Bagaglio", "Shampoo/bagnoschiuma da viaggio")
    cold = tmin is not None and tmin <= 8
    hot = tmax is not None and tmax >= 25
    if cold or "neve" in style or "montagna" in style:
        add("Bagaglio", "Giacca pesante", "Maglione/pile", "Cappello e guanti")
    elif not hot:
        add("Bagaglio", "Felpa o giacca leggera")
    if hot or "mare" in style:
        add("Bagaglio", "Crema solare", "Occhiali da sole", "Pantaloncini")
    if "mare" in style:
        add("Bagaglio", "Costume ×2", "Telo mare", "Ciabatte")
    if "montagna" in style:
        add("Bagaglio", "Scarpe da trekking", "Zaino da giornata", "Borraccia")
    if "neve" in style:
        add("Bagaglio", "Tuta/pantaloni da sci", "Maschera e casco", "Calze tecniche")
    if "città" in style or not style:
        add("Bagaglio", "Scarpe comode per camminare")
    if "lavoro" in style:
        add("Bagaglio", "Portatile e caricatore", "Abito/camicia", "Badge")
    if "campeggio" in style:
        add("Bagaglio", "Tenda", "Sacco a pelo", "Torcia frontale", "Kit di pronto soccorso")
    if "bambini" in style:
        add("Bagaglio", "Cambi extra per i bambini", "Farmaci dei bambini (antipiretico)")
    if rain:
        add("Bagaglio", "Ombrello o k-way")
    if abroad:
        add("Bagaglio", "Adattatore per le prese")
    add("Bagaglio a mano", "Powerbank", "Cuffie")
    if flight:
        add("Bagaglio a mano", "Liquidi in contenitori da 100 ml nella bustina")
    return out


def doc_problems(docs: list[dict], trip: dict) -> list[str]:
    """Documenti scaduti o in scadenza prima del rientro (+6 mesi per il passaporto all'estero)."""
    end = date.fromisoformat(trip["end_date"])
    out = []
    for d in docs:
        if not d.get("expires"):
            continue
        exp = date.fromisoformat(d["expires"])
        margin = timedelta(days=183) if trip.get("abroad") and d["kind"] == "passaporto" else timedelta(0)
        if exp < end + margin:
            why = "scade prima del rientro" if exp < end else "scade entro 6 mesi dal rientro (molti paesi lo rifiutano)"
            out.append(f"{d['kind']} di {d['member']} {why} ({exp:%d/%m/%Y})")
    return out


# ---------------------------------------------------------------------------- dati
class Trips:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        cur = await self.db.execute("PRAGMA table_info(trip_items)")
        if "link" not in {r[1] for r in await cur.fetchall()}:   # aggiunta dopo la prima versione
            await self.db.execute("ALTER TABLE trip_items ADD COLUMN link TEXT")
        await self.db.commit()

    @staticmethod
    def _trip_row(r) -> dict:
        keys = ("id", "title", "destination", "start_date", "end_date", "travelers", "style", "abroad", "transport",
                "lodging", "notes", "status")
        t = dict(zip(keys, r))
        t["travelers"] = json.loads(t["travelers"] or "[]")
        t["style"] = json.loads(t["style"] or "[]")
        t["abroad"] = bool(t["abroad"])
        t["nights"] = nights(t["start_date"], t["end_date"])
        return t

    async def list_trips(self, hh: str, include_past: bool = False, today: date | None = None) -> list[dict]:
        today = today or date.today()
        q = ("SELECT id,title,destination,start_date,end_date,travelers,style,abroad,transport,lodging,notes,status "
             "FROM trips WHERE household=? AND status!='cancelled'")
        args: list[Any] = [hh]
        if not include_past:
            q += " AND end_date>=?"
            args.append(today.isoformat())
        cur = await self.db.execute(q + " ORDER BY start_date", args)
        return [self._trip_row(r) for r in await cur.fetchall()]

    async def get(self, hh: str, trip_id: int, full: bool = True) -> dict | None:
        cur = await self.db.execute(
            "SELECT id,title,destination,start_date,end_date,travelers,style,abroad,transport,lodging,notes,status "
            "FROM trips WHERE household=? AND id=?", (hh, trip_id))
        r = await cur.fetchone()
        if not r:
            return None
        t = self._trip_row(r)
        if full:
            cur = await self.db.execute("SELECT id,day,time,title,kind,place,notes,booking_ref,link FROM trip_items "
                                        "WHERE trip_id=? ORDER BY day, time IS NULL, time", (trip_id,))
            k = ("id", "day", "time", "title", "kind", "place", "notes", "booking_ref", "link")
            t["items"] = [dict(zip(k, x)) for x in await cur.fetchall()]
            cur = await self.db.execute("SELECT id,text,category,checked FROM trip_checklist WHERE trip_id=? ORDER BY id",
                                        (trip_id,))
            order = {c: i for i, c in enumerate(CHECK_CATEGORIES)}
            t["checklist"] = sorted(({"id": x[0], "text": x[1], "category": x[2], "checked": bool(x[3])}
                                     for x in await cur.fetchall()), key=lambda c: order.get(c["category"], 9))
        return t

    async def all_full(self, hh: str, today: date | None = None) -> list[dict]:
        return [await self.get(hh, t["id"]) for t in await self.list_trips(hh, today=today)]

    async def create(self, hh: str, title: str, destination: str, start_date: str, end_date: str, *,
                     travelers: list[str] | None = None, style: list[str] | None = None, abroad: bool = False,
                     transport: str | None = None, lodging: str | None = None, notes: str | None = None) -> int:
        s, e = date.fromisoformat(start_date), date.fromisoformat(end_date)
        if e < s:
            raise ValueError("la data di ritorno è prima della partenza")
        cur = await self.db.execute(
            "INSERT INTO trips(household,title,destination,start_date,end_date,travelers,style,abroad,transport,lodging,"
            "notes,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (hh, title.strip()[:100], destination.strip()[:100], s.isoformat(), e.isoformat(),
             json.dumps(travelers or [], ensure_ascii=False),
             json.dumps([x for x in (style or []) if x in STYLES], ensure_ascii=False), int(abroad), transport, lodging,
             notes, _now(), _now()))
        await self.db.commit()
        return cur.lastrowid

    async def update(self, hh: str, trip_id: int, **fields) -> bool:
        allowed = {"title", "destination", "start_date", "end_date", "travelers", "style", "abroad", "transport",
                   "lodging", "notes", "status"}
        sets, args = [], []
        for k, v in fields.items():
            if k not in allowed or v is None:
                continue
            if k in ("start_date", "end_date"):
                v = date.fromisoformat(v).isoformat()
            if k in ("travelers", "style"):
                v = json.dumps(v, ensure_ascii=False)
            if k == "abroad":
                v = int(bool(v))
            if k == "status" and v not in ("planned", "done", "cancelled"):
                continue
            sets.append(f"{k}=?")
            args.append(v)
        if not sets:
            return False
        cur = await self.db.execute(f"UPDATE trips SET {', '.join(sets)}, updated=? WHERE household=? AND id=?",
                                    (*args, _now(), hh, trip_id))
        await self.db.commit()
        t = await self.get(hh, trip_id, full=False)
        if t and t["end_date"] < t["start_date"]:
            await self.update(hh, trip_id, end_date=t["start_date"])
        return cur.rowcount > 0

    async def delete(self, hh: str, trip_id: int) -> bool:
        if not await self.get(hh, trip_id, full=False):
            return False
        for table in ("trip_items", "trip_checklist"):
            await self.db.execute(f"DELETE FROM {table} WHERE trip_id=?", (trip_id,))
        await self.db.execute("DELETE FROM trips WHERE id=?", (trip_id,))
        await self.db.commit()
        return True

    # ---- itinerario
    async def add_items(self, hh: str, trip_id: int, items: list[dict], replace_days: bool = False,
                        allow_outside: bool = False) -> int:
        t = await self.get(hh, trip_id, full=False)
        if not t:
            raise KeyError(trip_id)
        lo, hi = t["start_date"], t["end_date"]
        valid = []
        for it in items:
            day = date.fromisoformat(it["day"]).isoformat()
            if not allow_outside and not (lo <= day <= hi):
                raise ValueError(f"{day} è fuori dalle date del viaggio ({lo} → {hi})")
            valid.append({**it, "day": day})
        if replace_days:
            for d in {v["day"] for v in valid}:
                await self.db.execute("DELETE FROM trip_items WHERE trip_id=? AND day=?", (trip_id, d))
        for it in valid:
            kind = it.get("kind") if it.get("kind") in ITEM_KINDS else "attività"
            await self.db.execute(
                "INSERT INTO trip_items(trip_id,day,time,title,kind,place,notes,booking_ref,link) VALUES(?,?,?,?,?,?,?,?,?)",
                (trip_id, it["day"], it.get("time"), str(it["title"])[:120], kind, it.get("place"), it.get("notes"),
                 it.get("booking_ref"), it.get("link") if str(it.get("link") or "").startswith("https://") else None))
        await self.db.commit()
        return len(valid)

    async def remove_item(self, hh: str, trip_id: int, item_id: int) -> bool:
        if not await self.get(hh, trip_id, full=False):
            return False
        cur = await self.db.execute("DELETE FROM trip_items WHERE trip_id=? AND id=?", (trip_id, item_id))
        await self.db.commit()
        return cur.rowcount > 0

    # ---- lista bagagli / da fare
    async def checklist_add(self, hh: str, trip_id: int, entries: list[tuple[str, str]]) -> int:
        if not await self.get(hh, trip_id, full=False):
            raise KeyError(trip_id)
        cur = await self.db.execute("SELECT lower(text) FROM trip_checklist WHERE trip_id=?", (trip_id,))
        have = {r[0] for r in await cur.fetchall()}
        n = 0
        for cat, text in entries:
            text = " ".join(str(text).split())[:120]
            if not text or text.lower() in have:
                continue
            have.add(text.lower())
            await self.db.execute("INSERT INTO trip_checklist(trip_id,text,category) VALUES(?,?,?)",
                                  (trip_id, text, cat if cat in CHECK_CATEGORIES else "Bagaglio"))
            n += 1
        await self.db.commit()
        return n

    async def checklist_set(self, hh: str, trip_id: int, item_id: int, checked: bool) -> bool:
        if not await self.get(hh, trip_id, full=False):
            return False
        cur = await self.db.execute("UPDATE trip_checklist SET checked=? WHERE trip_id=? AND id=?",
                                    (int(checked), trip_id, item_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def checklist_remove(self, hh: str, trip_id: int, item_id: int) -> bool:
        if not await self.get(hh, trip_id, full=False):
            return False
        cur = await self.db.execute("DELETE FROM trip_checklist WHERE trip_id=? AND id=?", (trip_id, item_id))
        await self.db.commit()
        return cur.rowcount > 0

    # ---- documenti
    async def docs(self, hh: str) -> list[dict]:
        cur = await self.db.execute("SELECT id,member,kind,expires,notes FROM travel_docs WHERE household=? "
                                    "ORDER BY expires IS NULL, expires", (hh,))
        return [dict(zip(("id", "member", "kind", "expires", "notes"), r)) for r in await cur.fetchall()]

    async def doc_set(self, hh: str, member: str, kind: str, expires: str | None, notes: str | None = None) -> int:
        kind = DOC_IT.get(kind, kind) if DOC_IT.get(kind, kind) in DOC_KINDS else "altro"
        if expires:
            expires = date.fromisoformat(expires).isoformat()
        member = member.strip()[:40] or "io"
        cur = await self.db.execute("SELECT id FROM travel_docs WHERE household=? AND lower(member)=lower(?) AND kind=?",
                                    (hh, member, kind))
        row = await cur.fetchone()
        if row and kind != "altro":
            await self.db.execute("UPDATE travel_docs SET expires=?, notes=coalesce(?,notes) WHERE id=?",
                                  (expires, notes, row[0]))
            await self.db.commit()
            return row[0]
        cur = await self.db.execute("INSERT INTO travel_docs(household,member,kind,expires,notes) VALUES(?,?,?,?,?)",
                                    (hh, member, kind, expires, notes))
        await self.db.commit()
        return cur.lastrowid

    async def doc_remove(self, hh: str, doc_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM travel_docs WHERE household=? AND id=?", (hh, doc_id))
        await self.db.commit()
        return cur.rowcount > 0

    # ---- briefing
    async def upcoming(self, hh: str, today: date, within_days: int = 14) -> list[dict]:
        """Viaggi in corso o che partono entro `within_days`, con giorni mancanti e cose ancora da fare."""
        out = []
        for t in await self.list_trips(hh, today=today):
            start = date.fromisoformat(t["start_date"])
            left = (start - today).days
            if left > within_days:
                continue
            full = await self.get(hh, t["id"])
            todo = [c for c in full["checklist"] if not c["checked"]]
            today_items = [i for i in full["items"] if i["day"] == today.isoformat()]
            out.append({**t, "days_left": left, "todo": len(todo), "today_items": today_items,
                        "doc_problems": doc_problems(await self.docs(hh), t)})
        return out
