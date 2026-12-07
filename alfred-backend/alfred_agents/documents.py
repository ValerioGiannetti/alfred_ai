"""Documenti personali (patente, passaporto, carta d'identità…) e promemoria delle scadenze.

FUORI DAI MODELLI, per costruzione:
- questo modulo non viene importato da router, esperti, tool, briefing, memoria, apprendimento o proposte
  (lo verifica tests/test_documents.py): nessun prompt può contenere questi dati;
- i dati passano solo tra l'app e il database; numero e note sono cifrati (Fernet, ALFRED_SECRET_KEY);
- i promemoria sono notifica push + messaggio `documents.reminder` all'app: NON entrano nella cronologia
  della chat (che invece viene rimandata al modello a ogni messaggio);
- nei log solo id e soglie, mai intestatario, numero o note.

Ogni documento è di chi lo registra; con "condividi con la famiglia" lo vedono (e ricevono i promemoria)
tutti i membri, utile per i documenti dei figli.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

# tipo → (articolo + nome per le frasi, giorni di anticipo del primo promemoria, consiglio)
KINDS: dict[str, tuple[str, int, str]] = {
    "passaporto": ("Il passaporto", 180, "Per molti paesi serve una validità residua di almeno 6 mesi. "
                   "Il rinnovo si prenota in Questura (passaportonline.poliziadistato.it) e i tempi possono essere lunghi."),
    "carta d'identità": ("La carta d'identità", 90, "La CIE si prenota in Comune (prenotazionicie.interno.gov.it); "
                         "dalla prenotazione alla consegna possono passare settimane."),
    "patente": ("La patente", 90, "Per il rinnovo serve la visita medica (medico abilitato, ACI o motorizzazione): "
                "prenotala per tempo."),
    "tessera sanitaria": ("La tessera sanitaria", 30, "Di solito la nuova arriva per posta; se non arriva, "
                          "richiedila all'ASL o online all'Agenzia delle Entrate."),
    "permesso di soggiorno": ("Il permesso di soggiorno", 90, "Il rinnovo va chiesto prima della scadenza "
                              "(kit in Posta)."),
    "assicurazione auto": ("L'assicurazione auto", 30, "Confronta i preventivi prima del rinnovo."),
    "revisione auto": ("La revisione auto", 30, "Prenota in un centro revisioni o in motorizzazione."),
    "bollo auto": ("Il bollo auto", 30, "Si paga online (PagoPA) o in tabaccheria."),
    "altro": ("Il documento", 30, ""),
}
FOLLOW_UPS = (90, 30, 7, 1, 0)       # oltre al primo promemoria (giorni prima della scadenza)
SEND_FROM, SEND_TO = 9 * 60 + 30, 21 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT, family_id TEXT NOT NULL, owner TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL, holder TEXT NOT NULL, number_enc TEXT, notes_enc TEXT, issued TEXT, expires TEXT,
  reminded TEXT NOT NULL DEFAULT '[]', created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS documents_f ON documents(family_id);
"""


def thresholds(kind: str) -> list[int]:
    lead = KINDS.get(kind, KINDS["altro"])[1]
    return sorted({lead, *[d for d in FOLLOW_UPS if d <= lead]}, reverse=True)


def due_threshold(kind: str, days_left: int, reminded: list[int]) -> int | None:
    """La soglia più vicina già raggiunta e non ancora avvisata (una sola notifica anche se ne salta più d'una)."""
    reached = [t for t in thresholds(kind) if days_left <= t]
    if not reached:
        return None
    t = min(reached)
    return None if t in reminded else t


def reminder_text(kind: str, holder: str, expires: date, days_left: int) -> tuple[str, str]:
    name = KINDS.get(kind, KINDS["altro"])[0]
    if kind == "altro":
        name = "Il documento"
    when = ("è scaduto" if days_left < 0 else "scade oggi" if days_left == 0 else "scade domani" if days_left == 1
            else f"scade tra {days_left} giorni")
    title = f"{name} di {holder} {when}"
    body = f"Scadenza: {expires:%d/%m/%Y}."
    advice = KINDS.get(kind, KINDS["altro"])[2]
    return title, f"{body} {advice}".strip()


class Documents:
    def __init__(self, db, secret_key: str | None):
        self.db = db
        self._fernet = None
        if secret_key:
            from cryptography.fernet import Fernet
            self._fernet = Fernet(secret_key.encode())

    @property
    def can_store_secrets(self) -> bool:
        return self._fernet is not None

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ------------------------------------------------------------------ cifratura
    def _enc(self, s: str | None) -> str | None:
        s = (s or "").strip()
        if not s or self._fernet is None:
            return None     # senza chiave non si salvano numero e note
        return self._fernet.encrypt(s.encode()).decode()

    def _dec(self, s: str | None) -> str | None:
        if not s or self._fernet is None:
            return None
        try:
            return self._fernet.decrypt(s.encode()).decode()
        except Exception:   # chiave cambiata: il resto del documento resta leggibile
            return None

    # ------------------------------------------------------------------ lettura
    _COLS = "id, family_id, owner, shared, kind, holder, number_enc, notes_enc, issued, expires, reminded"

    def _row(self, r, uid: str, today: date) -> dict:
        d = dict(zip(self._COLS.split(", "), r))
        days = (date.fromisoformat(d["expires"]) - today).days if d["expires"] else None
        lead = thresholds(d["kind"])[0]
        return {
            "id": d["id"], "kind": d["kind"], "holder": d["holder"],
            "number": self._dec(d["number_enc"]), "notes": self._dec(d["notes_enc"]),
            "issued": d["issued"], "expires": d["expires"], "shared": bool(d["shared"]),
            "mine": d["owner"] == uid, "owner": d["owner"].split("_", 1)[-1],
            "daysLeft": days, "leadDays": lead,
            "status": "none" if days is None else "expired" if days < 0 else "soon" if days <= lead else "ok",
            "advice": KINDS.get(d["kind"], KINDS["altro"])[2],
        }

    async def visible(self, family_id: str, uid: str, today: date) -> list[dict]:
        cur = await self.db.execute(
            f"SELECT {self._COLS} FROM documents WHERE family_id=? AND (owner=? OR shared=1) "
            "ORDER BY expires IS NULL, expires", (family_id, uid))
        return [self._row(r, uid, today) for r in await cur.fetchall()]

    async def app_data(self, family_id: str, uid: str, today: date) -> dict:
        return {"documents": await self.visible(family_id, uid, today), "kinds": list(KINDS),
                "secretsEnabled": self.can_store_secrets}

    # ------------------------------------------------------------------ scrittura
    async def save(self, family_id: str, uid: str, doc: dict) -> int | None:
        """Crea (senza id) o modifica (solo chi l'ha registrato). Restituisce l'id, None se non permesso."""
        kind = str(doc.get("kind") or "altro").strip().lower()
        kind = kind if kind in KINDS else "altro"
        holder = str(doc.get("holder") or "").strip()[:80]
        if not holder:
            raise ValueError("Intestatario mancante")
        expires = doc.get("expires") or None
        issued = doc.get("issued") or None
        for v in (expires, issued):
            if v:
                date.fromisoformat(v)   # ValueError se non valida
        now = int(time.time())
        number, notes = self._enc(doc.get("number")), self._enc(doc.get("notes"))
        if doc.get("id"):
            cur = await self.db.execute("SELECT expires FROM documents WHERE id=? AND family_id=? AND owner=?",
                                        (int(doc["id"]), family_id, uid))
            row = await cur.fetchone()
            if row is None:
                return None
            reset = ", reminded='[]'" if row[0] != expires else ""   # nuova scadenza: si ricomincia con gli avvisi
            await self.db.execute(
                f"UPDATE documents SET kind=?, holder=?, number_enc=?, notes_enc=?, issued=?, expires=?, shared=?, "
                f"updated=?{reset} WHERE id=?",
                (kind, holder, number, notes, issued, expires, int(bool(doc.get("shared"))), now, int(doc["id"])))
            await self.db.commit()
            return int(doc["id"])
        cur = await self.db.execute(
            "INSERT INTO documents(family_id, owner, shared, kind, holder, number_enc, notes_enc, issued, expires, "
            "created, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (family_id, uid, int(bool(doc.get("shared"))), kind, holder, number, notes, issued, expires, now, now))
        await self.db.commit()
        return cur.lastrowid

    async def delete(self, family_id: str, uid: str, doc_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM documents WHERE id=? AND family_id=? AND owner=?",
                                    (doc_id, family_id, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def import_travel_docs(self, owner_for) -> int:
        """Una tantum: sposta qui i documenti registrati in chat con la vecchia versione (tabella travel_docs),
        così escono dal giro dei modelli. `owner_for(family_id)` → un utente della famiglia o None."""
        try:
            cur = await self.db.execute("SELECT id, household, member, kind, expires, notes FROM travel_docs")
        except Exception:
            return 0
        moved = 0
        now = int(time.time())
        for doc_id, hh, member, kind, expires, notes in await cur.fetchall():
            owner = await owner_for(hh)
            if owner is None:
                continue
            k = kind if kind in KINDS else "altro"
            await self.db.execute(
                "INSERT INTO documents(family_id, owner, shared, kind, holder, notes_enc, expires, created, updated) "
                "VALUES (?,?,1,?,?,?,?,?,?)", (hh, owner, k, member, self._enc(notes), expires, now, now))
            await self.db.execute("DELETE FROM travel_docs WHERE id=?", (doc_id,))
            moved += 1
        await self.db.commit()
        return moved

    # ------------------------------------------------------------------ promemoria
    async def due(self, today: date) -> list[dict]:
        """Documenti che hanno raggiunto una soglia di avviso non ancora mandata."""
        cur = await self.db.execute(f"SELECT {self._COLS} FROM documents WHERE expires IS NOT NULL")
        out = []
        for r in await cur.fetchall():
            d = dict(zip(self._COLS.split(", "), r))
            days = (date.fromisoformat(d["expires"]) - today).days
            t = due_threshold(d["kind"], days, json.loads(d["reminded"]))
            if t is not None and days >= -1:   # niente avvisi per documenti scaduti da tempo (es. appena registrati)
                out.append({**d, "days_left": days, "threshold": t})
        return out

    async def mark_reminded(self, doc_id: int, threshold: int) -> None:
        cur = await self.db.execute("SELECT reminded FROM documents WHERE id=?", (doc_id,))
        row = await cur.fetchone()
        if row is None:
            return
        sent = sorted({*json.loads(row[0]), threshold}, reverse=True)
        await self.db.execute("UPDATE documents SET reminded=? WHERE id=?", (json.dumps(sent), doc_id))
        await self.db.commit()


class DocumentReminders:
    """Ogni ora: per i documenti arrivati a una soglia manda notifica + avviso all'app (mai in chat).
    `deliver(uid, title, body, doc_id)` è fornito dal servizio; `recipients(family_id)` restituisce gli utenti."""

    def __init__(self, documents: Documents, deliver, recipients, timezone_of, interval_s: float = 3600):
        self.documents = documents
        self.deliver = deliver
        self.recipients = recipients
        self.timezone_of = timezone_of
        self.interval_s = interval_s
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        await asyncio.sleep(90)
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Promemoria documenti")
            await asyncio.sleep(self.interval_s)

    async def tick(self, now_utc: datetime | None = None) -> list[tuple[int, int]]:
        now_utc = now_utc or datetime.now(ZoneInfo("UTC"))
        sent = []
        for d in await self.documents.due(now_utc.date()):
            local = now_utc.astimezone(ZoneInfo(await self.timezone_of(d["owner"])))
            if not SEND_FROM <= local.hour * 60 + local.minute < SEND_TO:
                continue
            days = (date.fromisoformat(d["expires"]) - local.date()).days
            title, body = reminder_text(d["kind"], d["holder"], date.fromisoformat(d["expires"]), days)
            users = await self.recipients(d["family_id"]) if d["shared"] else [d["owner"]]
            for uid in users or [d["owner"]]:
                await self.deliver(uid, title, body, d["id"])
            await self.documents.mark_reminded(d["id"], d["threshold"])
            log.info("Promemoria documento %s (soglia %s giorni) a %d utenti", d["id"], d["threshold"], len(users))
            sent.append((d["id"], d["threshold"]))
        return sent
