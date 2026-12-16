"""Comandi al telefono: sveglie, timer e «Non disturbare» (anche in automatico durante gli impegni).

Canale `device.command` (server → app Android), con la risposta `device.result` (app → server):
- se l'app è collegata, il comando va sul WebSocket e si aspetta la risposta (al massimo `timeout_s`): così Alfred
  dice «fatto» solo se il telefono l'ha fatto davvero;
- se non risponde o non è collegata, il comando parte come **notifica dati Firebase**, che sveglia l'app anche
  chiusa; il telefono esegue e manda l'esito a `POST /device/event`. Alfred dice che è stato inviato.

Comandi: `alarm.set`, `timer.set`, `alarm.list`, `alarm.cancel`, `dnd.set`, `dnd.plan`.
Sveglie e timer li fa suonare l'app di Alfred (non l'app Orologio: da background Android non lascia aprirla).

Conferma: niente card quando è l'utente a chiederlo nel messaggio (azioni solo sul suo telefono, annullabili
subito). Se nascono da una regola, da un obiettivo o dall'iniziativa di Alfred passano dalla card (`_propose`).

«Silenzioso durante gli impegni» (impostazione dell'app, `dnd_meetings`): ogni 15 minuti, e quando l'app si
collega, il server manda al telefono le finestre degli impegni di oggi e domani (non quelli di tutto il giorno né
quelli segnati «libero» in Google Calendar). Il telefono programma da solo accensione e spegnimento, anche senza
rete. Le accensioni automatiche non toccano un silenzioso già messo dall'utente e gli spegnimenti automatici
tolgono solo quello acceso da Alfred; «togli il non disturbare» detto dall'utente lo spegne comunque.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from . import protocol as P

log = logging.getLogger(__name__)

WEEKDAYS = {"lun": 1, "mar": 2, "mer": 3, "gio": 4, "ven": 5, "sab": 6, "dom": 7}


class DeviceControl:
    def __init__(self, hub, store, fcm=None, google=None, default_tz: str = "Europe/Rome",
                 timeout_s: float = 8.0, interval_s: float = 900, now=None):
        self.hub, self.store, self.fcm, self.google = hub, store, fcm, google
        self.default_tz = default_tz
        self.timeout_s = timeout_s
        self.interval_s = interval_s
        self._waiting: dict[str, tuple[str, asyncio.Future]] = {}
        self._task: asyncio.Task | None = None
        self._now = now or (lambda z: datetime.now(z))      # nei test: un orologio fisso

    # ---------------------------------------------------------------- invio
    def _phones(self, uid: str) -> list:
        return [c for c in self.hub.conns.get(uid, ()) if c.open and not str(c.device).startswith("desktop")]

    async def send(self, uid: str, cmd: str, args: dict, timeout_s: float | None = None) -> dict:
        """Esito: {"status": done|failed|queued|offline, "message", "data"}."""
        req = uuid.uuid4().hex
        phones = self._phones(uid)
        if phones:
            fut = asyncio.get_running_loop().create_future()
            self._waiting[req] = (uid, fut)
            try:
                sent = False
                for c in phones:
                    sent |= await c.send(P.envelope(P.DEVICE_COMMAND, {"reqId": req, "cmd": cmd, "args": args}))
                if sent:
                    try:
                        p = await asyncio.wait_for(fut, timeout_s or self.timeout_s)
                        return {"status": "done" if p.get("ok") else "failed", "message": p.get("message") or "",
                                "data": p.get("data")}
                    except asyncio.TimeoutError:
                        log.info("Telefono di %s: nessuna risposta a %s, provo con Firebase", uid, cmd)
            finally:
                self._waiting.pop(req, None)
        # app chiusa o muta: notifica dati Firebase (sveglia l'app)
        if self.fcm is not None:
            ok = False
            for d in await self.store.devices(uid):
                if (d.get("platform") or "android") != "android":
                    continue
                res = await self.fcm.send(d["token"], {"type": "device.command", "reqId": req, "cmd": cmd,
                                                       "args": json.dumps(args, ensure_ascii=False)})
                ok |= res == "ok"
                if res == "unregistered":
                    await self.store.remove_device(d["token"])
            if ok:
                return {"status": "queued", "message": ""}
        return {"status": "offline", "message": ""}

    def resolve(self, uid: str, payload: dict) -> bool:
        """Risposta del telefono: vale solo per una richiesta aperta dello STESSO utente."""
        item = self._waiting.get(str(payload.get("reqId") or ""))
        if item is None or item[0] != uid or item[1].done():
            if not payload.get("ok"):
                log.info("Telefono di %s: comando non riuscito (%s)", uid, payload.get("message"))
            return False
        item[1].set_result(payload)
        return True

    # ---------------------------------------------------------------- silenzioso durante gli impegni
    async def _tz(self, uid: str) -> str:
        return await self.store.timezone(uid, self.default_tz)

    async def dnd_windows(self, uid: str, now: datetime | None = None) -> list[dict]:
        """Impegni di oggi e domani come finestre {start, end (ms), title}: niente eventi di tutto il giorno né
        quelli «liberi», niente già finiti."""
        if self.google is None or not getattr(self.google, "enabled", False):
            return []
        tz = await self._tz(uid)
        z = ZoneInfo(tz)
        now = now or self._now(z)
        start = datetime.combine(now.date(), dtime.min, z)
        events = await self.google.calendar.list_events(uid, start, start + timedelta(days=2), tz, max_results=50)
        out = []
        for e in events:
            if e.get("all_day") or e.get("free") or not e.get("start") or not e.get("end"):
                continue
            s = datetime.strptime(e["start"], "%Y-%m-%d %H:%M").replace(tzinfo=z)
            en = datetime.strptime(e["end"], "%Y-%m-%d %H:%M").replace(tzinfo=z)
            if en <= now or en <= s:
                continue
            out.append({"start": int(s.timestamp() * 1000), "end": int(en.timestamp() * 1000),
                        "title": str(e.get("title") or "")[:60]})
        return out

    async def push_dnd_plan(self, uid: str, force: bool = False) -> str | None:
        """Manda al telefono le finestre se sono cambiate (o se force). Ritorna lo stato dell'invio."""
        st = await self.store.settings(uid)
        windows = await self.dnd_windows(uid) if st.get("dnd_meetings") else []
        digest = hashlib.sha1(json.dumps(windows, sort_keys=True).encode()).hexdigest()[:16]
        if not force and st.get("dnd_plan_hash") == digest:
            return None
        res = await self.send(uid, "dnd.plan", {"windows": windows})
        if res["status"] in ("done", "queued"):
            await self.store.update_settings(uid, {"dnd_plan_hash": digest})
        return res["status"]

    async def on_settings(self, uid: str, payload: dict) -> None:
        if "dndMeetings" in payload:
            await self.store.update_settings(uid, {"dnd_meetings": bool(payload["dndMeetings"])})
            await self.push_dnd_plan(uid, force=True)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(90)
        while True:
            await self.tick()
            await asyncio.sleep(self.interval_s)

    async def tick(self) -> int:
        n = 0
        for uid, st in (await self.store.all_settings()).items():
            if not st.get("dnd_meetings"):
                continue
            try:
                if await self.push_dnd_plan(uid):
                    n += 1
            except Exception:  # noqa: BLE001 — Google non collegato, rete…: riprova al prossimo giro
                log.exception("Silenzioso negli impegni: piano di %s non aggiornato", uid)
        return n


# =========================================================================== tool
_dc: DeviceControl | None = None


def configure(dc: DeviceControl | None) -> None:
    global _dc
    _dc = dc


def _interactive(t) -> bool:
    """Chiesto dall'utente in questo messaggio (niente regola, obiettivo o iniziativa di Alfred)."""
    return not getattr(t, "from_trigger", False) and getattr(t, "goal", None) is None and bool(t.user_text)


def _say(res: dict, done: str, what: str) -> str:
    st = res["status"]
    if st == "done":
        return f"FATTO sul telefono: {done}. " + (res.get("message") or "")
    if st == "queued":
        return (f"L'app sul telefono non era collegata: ho mandato il comando ({what}) con una notifica, viene "
                "eseguito appena il telefono la riceve. Dillo all'utente così, senza dire che è già fatto.")
    if st == "failed":
        return f"Il telefono non è riuscito: {res.get('message') or 'errore'}. Dillo all'utente."
    return ("Il telefono non è raggiungibile (app non collegata e notifiche Firebase non disponibili): chiedi "
            "all'utente di aprire l'app di Alfred sul telefono e riprovare.")


async def _run(kind: str, title: str, cmd: str, args: dict, done: str,
               habit: tuple[str, str, str] | None = None) -> str:
    """`habit` = (chiave, istruzione, descrizione) da annotare per le abitudini (routine_miner.py)."""
    from .tools import _turn
    if _dc is None:
        return "I comandi al telefono non sono attivi su questo server."
    t = _turn()
    if _interactive(t):
        res = await _dc.send(t.user_id, cmd, args)
        if habit and res["status"] in ("done", "queued"):
            from . import routine_miner as rm
            if rm._rm is not None:
                await rm._rm.record(t.user_id, kind.split(".")[-1], *habit)
        return _say(res, done, title)
    from .assistant_tools import _propose
    uid = t.user_id

    async def execute():
        res = await _dc.send(uid, cmd, args)
        ok = res["status"] in ("done", "queued")
        return {"status": "done" if ok else "failed",
                "message": done if res["status"] == "done" else (
                    "inviato al telefono" if ok else (res.get("message") or "telefono non raggiungibile"))}

    return await _propose(kind, title, done, execute, [done, "Sul tuo telefono, si annulla quando vuoi"])


def _days(giorni: list[str] | None) -> list[int]:
    out = []
    for g in giorni or []:
        k = str(g).strip().lower()[:3]
        if k in WEEKDAYS and WEEKDAYS[k] not in out:
            out.append(WEEKDAYS[k])
    return sorted(out)


class AlarmInput(BaseModel):
    ora: str = Field(description="Ora della sveglia, HH:MM (24 ore)")
    data: str | None = Field(default=None, description="Giorno yyyy-MM-dd per una sveglia singola; vuoto = la "
                                                       "prossima volta che arriva quell'ora")
    giorni: list[str] | None = Field(default=None, description="Per una sveglia che si ripete: giorni della "
                                                               "settimana tra lun, mar, mer, gio, ven, sab, dom")
    etichetta: str | None = Field(default=None, description="Nome breve, es. 'palestra'")


@tool(args_schema=AlarmInput)
async def imposta_sveglia(ora: str, data: str | None = None, giorni: list[str] | None = None,
                          etichetta: str | None = None) -> str:
    """Imposta una SVEGLIA sul telefono dell'utente (suona anche con l'app chiusa), singola o che si ripete in
    certi giorni. Solo quando l'utente lo chiede."""
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", ora or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return "Ora non valida: serve HH:MM."
    hhmm = f"{int(m.group(1)):02d}:{m.group(2)}"
    if data and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data):
        return "Data non valida: serve yyyy-MM-dd."
    days = _days(giorni)
    label = (etichetta or "").strip()[:40]
    when = (f"alle {hhmm} " + ("ogni " + ", ".join(k for k, v in WEEKDAYS.items() if v in days) if days else
                               (f"del {data}" if data else "(la prossima volta)")))
    args = {"id": uuid.uuid4().hex[:10], "time": hhmm, "date": data if not days else None, "days": days,
            "label": label}
    habit = None if days else (hhmm, f"metti la sveglia alle {hhmm}", f"mi chiedi la sveglia alle {hhmm}")
    return await _run("device.alarm", f"Sveglia {when}", "alarm.set", args, f"sveglia {when}"
                      + (f" «{label}»" if label else ""), habit)


class TimerInput(BaseModel):
    minuti: float = Field(gt=0, le=24 * 60, description="Durata in minuti (anche decimali: 0.5 = 30 secondi)")
    etichetta: str | None = Field(default=None, description="Nome breve, es. 'pasta'")


@tool(args_schema=TimerInput)
async def imposta_timer(minuti: float, etichetta: str | None = None) -> str:
    """Fa partire un TIMER sul telefono dell'utente (suona alla fine, anche con l'app chiusa)."""
    secs = int(round(minuti * 60))
    label = (etichetta or "").strip()[:40]
    human = f"{secs // 60} min" + (f" {secs % 60} s" if secs % 60 else "") if secs >= 60 else f"{secs} s"
    args = {"id": uuid.uuid4().hex[:10], "seconds": secs, "label": label}
    return await _run("device.timer", f"Timer {human}", "timer.set", args,
                      f"timer di {human}" + (f" «{label}»" if label else ""),
                      (f"{secs}:{label.lower()}", f"fai partire un timer di {human}" + (f" «{label}»" if label else ""),
                       f"fai partire un timer di {human}" + (f" «{label}»" if label else "")))


@tool
async def sveglie_attive() -> str:
    """Elenco delle sveglie e dei timer attivi sul telefono dell'utente."""
    from .tools import _turn
    if _dc is None:
        return "I comandi al telefono non sono attivi su questo server."
    res = await _dc.send(_turn().user_id, "alarm.list", {})
    if res["status"] != "done":
        return "Per vedere le sveglie serve l'app di Alfred aperta sul telefono: " + _say(res, "", "elenco")
    items = (res.get("data") or {}).get("items") or []
    if not items:
        return "Nessuna sveglia o timer attivo sul telefono."
    return "Sul telefono:\n" + "\n".join(f"- [{i.get('id')}] {i.get('text')}" for i in items)


class CancelInput(BaseModel):
    quale: str = Field(description="Id (da sveglie_attive), oppure etichetta o ora (es. '07:00', 'palestra'), "
                                   "oppure 'tutte' o 'timer'")


@tool(args_schema=CancelInput)
async def annulla_sveglia(quale: str) -> str:
    """Toglie una sveglia o un timer dal telefono dell'utente (o tutte/tutti)."""
    return await _run("device.alarm", f"Tolgo: {quale}", "alarm.cancel", {"match": quale.strip()[:40]},
                      f"tolto «{quale}»")


class DndInput(BaseModel):
    attivo: bool = Field(description="true = accendi «Non disturbare», false = spegnilo")
    minuti: int | None = Field(default=None, ge=1, le=24 * 60, description="Per quanto tempo (solo se attivo)")


@tool(args_schema=DndInput)
async def non_disturbare(attivo: bool, minuti: int | None = None) -> str:
    """Accende o spegne «Non disturbare» sul telefono dell'utente (con una durata, se data). Solo quando l'utente lo
    chiede: le accensioni automatiche degli impegni le gestisce il telefono da solo."""
    what = (f"Non disturbare per {minuti} minuti" if minuti else "Non disturbare acceso") if attivo else \
        "Non disturbare spento"
    return await _run("device.dnd", what, "dnd.set", {"on": attivo, "minutes": minuti if attivo else None},
                      what.lower(), (f"{'on' if attivo else 'off'}:{minuti or ''}",
                                     ("accendi non disturbare" + (f" per {minuti} minuti" if minuti else "")) if attivo
                                     else "spegni non disturbare",
                                     ("accendi «non disturbare»" + (f" per {minuti} minuti" if minuti else "")) if attivo
                                     else "spegni «non disturbare»"))


DEVICE_TOOLS = [imposta_sveglia, imposta_timer, sveglie_attive, annulla_sveglia, non_disturbare]
