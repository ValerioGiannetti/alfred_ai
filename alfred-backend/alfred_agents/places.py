"""Luoghi: Alfred sa quando arrivi o esci da un posto che hai definito tu (casa, lavoro, supermercato…).

Come funziona:
- **Definire un luogo.** «Questa è casa mia», «segna questo posto come lavoro», «la palestra è in via Roma 10».
  `segna_luogo` prende la posizione dal telefono (comando `location.now`) oppure dall'indirizzo (OpenStreetMap,
  Nominatim), salva il luogo e manda l'elenco al telefono (`places.set`).
- **Sul telefono** il servizio luoghi di Android (geofencing di Google Play) segue fino a 100 luoghi, consumando
  pochissima batteria. Un arrivo conta dopo 2 minuti di permanenza. Il telefono avvisa il server con
  `place.event {placeId, transition: enter|exit}`, sul WebSocket o con `POST /device/event` ad app chiusa.
- **Sul server** `event()` aggiorna «dove sei adesso» e:
  - fa partire le regole «quando arrivo a… / quando esco da…» (eventi `place.enter` / `place.exit`, triggers.py);
  - manda gli avvisi già pronti, che si spengono luogo per luogo con `avvisi_luogo`:
    - supermercato: entri e la lista della spesa non è vuota → la lista;
    - lavoro: esci e in agenda c'è qualcosa nelle prossime 4 ore → il prossimo impegno.
  - Il quadro della giornata dice dove sei: a casa, al lavoro, fuori.

Privacy: **nessuno storico degli spostamenti**. Il server conserva solo i luoghi che hai definito e l'ultimo
(«sei a casa dalle 18:05»). Niente percorsi né coordinate del telefono, tranne quelle usate una volta per segnare
un luogo. «Togli tutti i luoghi» cancella tutto, anche sul telefono.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

KINDS = {"casa": "casa", "lavoro": "lavoro", "supermercato": "supermercato", "palestra": "palestra",
         "scuola": "scuola", "altro": "altro"}
MAX_PLACES = 50
ALERT_EVERY_S = 3 * 3600          # un avviso dello stesso luogo al massimo ogni 3 ore
NOMINATIM = "https://nominatim.openstreetmap.org/search"
SCHEMA = """
CREATE TABLE IF NOT EXISTS places (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
  lat REAL NOT NULL, lng REAL NOT NULL, radius INTEGER NOT NULL, alerts INTEGER NOT NULL DEFAULT 1,
  last_alert INTEGER, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS place_state (
  user_id TEXT PRIMARY KEY, place_id INTEGER, since INTEGER NOT NULL);
"""


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return re.sub(r"\s+", " ", "".join(c for c in s if not unicodedata.combining(c)).lower()).strip()


def _now() -> int:
    return int(time.time() * 1000)


class Places:
    def __init__(self, db, svc=None, http: httpx.AsyncClient | None = None, contact: str = ""):
        """`svc`: AlfredService (push, spesa, agenda, regole, comandi al telefono). Senza, solo i dati."""
        self.db, self.svc = db, svc
        self.http = http
        self.contact = contact
        self._last_exit: dict[str, tuple[str, int]] = {}   # uid → (luogo, quando): solo in memoria

    async def recent_transition(self, uid: str, minutes: int) -> tuple[str, str] | None:
        """(nome del luogo, "enter"/"exit") se sei arrivato o uscito da un luogo da meno di `minutes` minuti.
        Serve alle abitudini (routine_miner.py); l'uscita si ricorda solo in memoria, per poco."""
        limit = _now() - minutes * 60_000
        cur = await self.current(uid)
        if cur is not None and cur["since"] >= limit:
            return cur["place"]["name"], "enter"
        last = self._last_exit.get(uid)
        if cur is None and last and last[1] >= limit:
            return last[0], "exit"
        return None

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ---------------------------------------------------------------- dati
    async def list(self, uid: str) -> list[dict]:
        cur = await self.db.execute("SELECT id, name, kind, lat, lng, radius, alerts, last_alert FROM places "
                                    "WHERE user_id=? ORDER BY id", (uid,))
        keys = ("id", "name", "kind", "lat", "lng", "radius", "alerts", "last_alert")
        return [dict(zip(keys, r)) | {"alerts": bool(r[6])} for r in await cur.fetchall()]

    async def get(self, uid: str, place_id: int) -> dict | None:
        return next((p for p in await self.list(uid) if p["id"] == place_id), None)

    async def find(self, uid: str, name: str) -> list[dict]:
        n = _norm(name)
        places = await self.list(uid)
        exact = [p for p in places if _norm(p["name"]) == n or p["kind"] == n]
        return exact or [p for p in places if n and n in _norm(p["name"])]

    async def add(self, uid: str, name: str, kind: str, lat: float, lng: float, radius: int) -> dict:
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError("coordinate non valide")
        same = [p for p in await self.list(uid) if _norm(p["name"]) == _norm(name)]
        if same:                               # stesso nome: si aggiorna la posizione
            await self.db.execute("UPDATE places SET kind=?, lat=?, lng=?, radius=? WHERE id=?",
                                  (kind, lat, lng, radius, same[0]["id"]))
            pid = same[0]["id"]
        else:
            if len(await self.list(uid)) >= MAX_PLACES:
                raise ValueError(f"massimo {MAX_PLACES} luoghi")
            cur = await self.db.execute(
                "INSERT INTO places(user_id,name,kind,lat,lng,radius,created) VALUES(?,?,?,?,?,?,?)",
                (uid, name, kind, lat, lng, radius, _now()))
            pid = cur.lastrowid
        await self.db.commit()
        return await self.get(uid, pid)

    async def remove(self, uid: str, ids: list[int]) -> None:
        for pid in ids:
            await self.db.execute("DELETE FROM places WHERE user_id=? AND id=?", (uid, pid))
        await self.db.execute("DELETE FROM place_state WHERE user_id=? AND place_id NOT IN "
                              "(SELECT id FROM places WHERE user_id=?)", (uid, uid))
        await self.db.commit()

    async def set_alerts(self, uid: str, place_id: int, on: bool) -> None:
        await self.db.execute("UPDATE places SET alerts=? WHERE user_id=? AND id=?", (int(on), uid, place_id))
        await self.db.commit()

    async def current(self, uid: str) -> dict | None:
        """Dove sei adesso: {place, since} oppure None (fuori dai luoghi noti)."""
        cur = await self.db.execute("SELECT place_id, since FROM place_state WHERE user_id=?", (uid,))
        row = await cur.fetchone()
        if not row or row[0] is None:
            return None
        p = await self.get(uid, row[0])
        return {"place": p, "since": row[1]} if p else None

    # ---------------------------------------------------------------- telefono
    async def sync_phone(self, uid: str) -> str:
        """Manda al telefono l'elenco aggiornato da seguire. Ritorna lo stato dell'invio."""
        dc = getattr(self.svc, "device_control", None) if self.svc else None
        if dc is None:
            return "offline"
        fences = [{"id": str(p["id"]), "name": p["name"], "lat": p["lat"], "lng": p["lng"], "radius": p["radius"]}
                  for p in await self.list(uid)]
        return (await dc.send(uid, "places.set", {"places": fences}))["status"]

    async def phone_position(self, uid: str) -> tuple[float, float, float] | str:
        """(lat, lng, precisione in metri) dal telefono, oppure il motivo per cui non si può."""
        dc = getattr(self.svc, "device_control", None) if self.svc else None
        if dc is None:
            return "comandi al telefono non attivi"
        res = await dc.send(uid, "location.now", {}, timeout_s=15)
        if res["status"] != "done":
            return (res.get("message") or "il telefono non ha risposto: serve l'app di Alfred aperta sul telefono")
        d = res.get("data") or {}
        try:
            return float(d["lat"]), float(d["lng"]), float(d.get("accuracy") or 0)
        except (KeyError, TypeError, ValueError):
            return "posizione non disponibile"

    async def geocode(self, address: str) -> tuple[float, float, str] | None:
        """Indirizzo → (lat, lng, nome completo) con OpenStreetMap (Nominatim: 1 richiesta, solo su richiesta)."""
        http = self.http or httpx.AsyncClient(timeout=10)
        try:
            r = await http.get(NOMINATIM, params={"q": address, "format": "jsonv2", "limit": 1,
                                                  "accept-language": "it"},
                               headers={"User-Agent": f"Alfred-famiglia/1.0 ({self.contact or 'uso privato'})"})
            r.raise_for_status()
            hits = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Geocodifica di %r non riuscita: %s", address, e)
            return None
        finally:
            if self.http is None:
                await http.aclose()
        if not hits:
            return None
        h = hits[0]
        return float(h["lat"]), float(h["lon"]), str(h.get("display_name") or address)

    # ---------------------------------------------------------------- eventi dal telefono
    async def event(self, uid: str, payload: dict) -> dict | None:
        """Arrivo o uscita da un luogo. Aggiorna dove sei, poi regole e avvisi."""
        try:
            pid = int(payload.get("placeId"))
        except (TypeError, ValueError):
            return None
        transition = payload.get("transition")
        p = await self.get(uid, pid)
        if p is None or transition not in ("enter", "exit"):
            return None
        now = _now()
        if transition == "enter":
            await self.db.execute("INSERT OR REPLACE INTO place_state(user_id,place_id,since) VALUES(?,?,?)",
                                  (uid, pid, now))
        else:   # esci: sei «fuori», a meno che nel frattempo non sia già arrivato un altro luogo
            await self.db.execute("UPDATE place_state SET place_id=NULL, since=? WHERE user_id=? AND place_id=?",
                                  (now, uid, pid))
            self._last_exit[uid] = (p["name"], now)
        await self.db.commit()
        log.info("Luogo %s: %s «%s»", uid, "arrivo a" if transition == "enter" else "uscita da", p["name"])
        if self.svc is None:
            return p
        if getattr(self.svc, "overview", None) is not None:
            self.svc.overview.invalidate(uid)
        trig = getattr(self.svc, "triggers", None)
        if trig is not None:
            await trig.emit(uid, f"place.{transition}", {"place": p["name"], "kind": p["kind"], "place_id": pid,
                                                        "ts": now})
        try:
            await self._builtin(uid, p, transition)
        except Exception:  # noqa: BLE001 — un avviso mancato non deve bloccare l'evento
            log.exception("Avviso del luogo %s non inviato", p["name"])
        return p

    async def _builtin(self, uid: str, p: dict, transition: str) -> None:
        if not p["alerts"] or (p["last_alert"] and _now() - p["last_alert"] < ALERT_EVERY_S * 1000):
            return
        text = None
        if p["kind"] == "supermercato" and transition == "enter":
            household = getattr(self.svc, "household", None)
            if household is not None:
                fam = uid.split("_")[0]
                items = [i for i in await household.shopping(fam) if not i["checked"]]
                if items:
                    names = ", ".join(i["name"] + (f" ({i['label']})" if i.get("label") else "") for i in items[:12])
                    more = f" e altri {len(items) - 12}" if len(items) > 12 else ""
                    text = f"Sei vicino a {p['name']}: in lista ci sono {names}{more}."
        elif p["kind"] == "lavoro" and transition == "exit":
            nxt = await self._next_event(uid, hours=4)
            if nxt:
                text = f"Uscito dal lavoro. Prossimo impegno: {nxt['title']} alle {nxt['start'][11:16]}."
        if not text:
            return
        await self.db.execute("UPDATE places SET last_alert=? WHERE id=?", (_now(), p["id"]))
        await self.db.commit()
        from . import protocol as P
        pushed = await self.svc.push(uid, "Alfred", text, tag="place")
        await self.svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, {"text": text, "agent": "Alfred", "pushed": pushed,
                                                                    "notify": True}))

    async def _next_event(self, uid: str, hours: int) -> dict | None:
        google = getattr(self.svc, "google", None)
        if google is None or not getattr(google, "enabled", False):
            return None
        tz = await self.svc.store.timezone(uid, getattr(self.svc.settings, "timezone", "Europe/Rome"))
        now = datetime.now(ZoneInfo(tz))
        try:
            events = await google.calendar.list_events(uid, now, now + timedelta(hours=hours), tz, max_results=5)
        except Exception:  # noqa: BLE001 — Google non collegato
            return None
        return next((e for e in events if not e.get("all_day") and e.get("start", "") >= now.strftime("%Y-%m-%d %H:%M")),
                    None)

    async def overview(self, uid: str) -> dict | None:
        c = await self.current(uid)
        if c is None:
            return None
        return {"name": c["place"]["name"], "kind": c["place"]["kind"], "since": c["since"]}


# =========================================================================== tool
_places: Places | None = None


def configure(p: Places | None) -> None:
    global _places
    _places = p


class MarkInput(BaseModel):
    nome: str = Field(description="Nome del luogo, es. 'casa', 'ufficio', 'Esselunga di via Rossi', 'palestra'")
    tipo: str = Field(default="altro", description="casa, lavoro, supermercato, palestra, scuola oppure altro")
    indirizzo: str | None = Field(default=None, description="Indirizzo, se l'utente lo dice. Vuoto = la posizione "
                                                            "attuale del telefono")
    raggio: int = Field(default=150, ge=80, le=2000, description="Raggio in metri (150 va bene quasi sempre)")


@tool(args_schema=MarkInput)
async def segna_luogo(nome: str, tipo: str = "altro", indirizzo: str | None = None, raggio: int = 150) -> str:
    """Salva un luogo dell'utente (casa, lavoro, supermercato, palestra…) per sapere quando ci arriva o esce:
    dall'indirizzo, oppure dalla posizione attuale del telefono ("questa è casa mia", "segna questo posto")."""
    from .tools import _turn
    if _places is None:
        return "I luoghi non sono attivi su questo server."
    uid = _turn().user_id
    kind = KINDS.get(_norm(tipo), "altro")
    name = re.sub(r"\s+", " ", nome).strip()[:60]
    if not name:
        return "Serve un nome per il luogo."
    if indirizzo:
        geo = await _places.geocode(indirizzo)
        if geo is None:
            return f"Non trovo l'indirizzo «{indirizzo}»: chiedi all'utente di scriverlo meglio (via, numero, città)."
        lat, lng, where = geo
        source = f"indirizzo trovato: {where}"
    else:
        pos = await _places.phone_position(uid)
        if isinstance(pos, str):
            return (f"Non ho la posizione del telefono ({pos}). Chiedi all'utente l'indirizzo, oppure di riprovare "
                    "con l'app di Alfred aperta e la posizione precisa permessa.")
        lat, lng, acc = pos
        if acc > 200:
            return (f"La posizione del telefono è troppo imprecisa ({int(acc)} m): chiedi all'utente l'indirizzo o "
                    "di riprovare all'aperto con la posizione precisa.")
        source = f"posizione attuale del telefono (precisione {int(acc)} m)"
    try:
        p = await _places.add(uid, name, kind, lat, lng, raggio)
    except ValueError as e:
        return f"Luogo non salvato: {e}."
    sync = await _places.sync_phone(uid)
    note = {"done": "Il telefono lo segue già.",
            "queued": "Il telefono lo riceve appena si collega.",
            "failed": "Il telefono non ha potuto seguirlo: probabilmente manca il permesso della posizione «Consenti "
                      "sempre» (Impostazioni dell'app → Luoghi)."}.get(sync, "Il telefono lo riceverà quando apri "
                                                                    "l'app di Alfred.")
    extra = {"supermercato": " Quando ci arrivi ti mando la lista della spesa, se non è vuota.",
             "lavoro": " Quando esci ti ricordo il prossimo impegno in agenda, se ce n'è uno a breve."}.get(kind, "")
    return f"FATTO: luogo «{p['name']}» ({kind}, raggio {raggio} m) salvato dalla {source}. {note}{extra}"


@tool
async def luoghi() -> str:
    """Elenco dei luoghi dell'utente e dove si trova adesso."""
    from .tools import _turn
    if _places is None:
        return "I luoghi non sono attivi su questo server."
    uid = _turn().user_id
    ps = await _places.list(uid)
    if not ps:
        return "Nessun luogo salvato. Si aggiungono con «questa è casa mia» o «la palestra è in via…»."
    cur = await _places.current(uid)
    lines = [f"- {p['name']} ({p['kind']}, {p['radius']} m)" + ("" if p["alerts"] else " — avvisi spenti")
             for p in ps]
    where = "Adesso: fuori dai luoghi salvati." if cur is None else (
        f"Adesso: {cur['place']['name']} dalle "
        f"{datetime.fromtimestamp(cur['since'] / 1000).strftime('%H:%M')}.")
    return "Luoghi:\n" + "\n".join(lines) + "\n" + where


class RemoveInput(BaseModel):
    nome: str = Field(description="Nome del luogo da togliere, oppure 'tutti'")


@tool(args_schema=RemoveInput)
async def togli_luogo(nome: str) -> str:
    """Toglie un luogo (o tutti), anche dal telefono."""
    from .tools import _turn
    if _places is None:
        return "I luoghi non sono attivi su questo server."
    uid = _turn().user_id
    found = await _places.list(uid) if _norm(nome) in ("tutti", "tutto", "tutte") else await _places.find(uid, nome)
    if not found:
        return f"Nessun luogo «{nome}»."
    if len(found) > 1 and _norm(nome) not in ("tutti", "tutto", "tutte"):
        return "Più luoghi corrispondono: " + ", ".join(p["name"] for p in found) + ". Chiedi quale."
    await _places.remove(uid, [p["id"] for p in found])
    await _places.sync_phone(uid)
    return "FATTO: tolti " + ", ".join(f"«{p['name']}»" for p in found) + " (anche dal telefono)."


class AlertsInput(BaseModel):
    nome: str = Field(description="Nome del luogo")
    attivi: bool = Field(description="true = avvisi già pronti accesi, false = spenti")


@tool(args_schema=AlertsInput)
async def avvisi_luogo(nome: str, attivi: bool) -> str:
    """Accende o spegne gli avvisi già pronti di un luogo (lista della spesa al supermercato, prossimo impegno
    uscendo dal lavoro). Le regole «quando arrivo a…» create dall'utente non cambiano."""
    from .tools import _turn
    if _places is None:
        return "I luoghi non sono attivi su questo server."
    uid = _turn().user_id
    found = await _places.find(uid, nome)
    if len(found) != 1:
        return f"Nessun luogo «{nome}»." if not found else "Più luoghi corrispondono: chiedi quale."
    await _places.set_alerts(uid, found[0]["id"], attivi)
    return f"FATTO: avvisi di «{found[0]['name']}» {'accesi' if attivi else 'spenti'}."


PLACE_TOOLS = [segna_luogo, luoghi, togli_luogo, avvisi_luogo]
