"""Sicurezza del server: Alfred riceve gli eventi della Sentinella (sentinel/sentinella.py) e avvisa.

La Sentinella gira sull'host e manda eventi a POST /security/events (token SENTINEL_TOKEN). Qui:
- `Security.ingest`: salva gli eventi, decide cosa è un allarme (accesso SSH da IP o chiave sconosciuti, sudo/su,
  file critici modificati, utenti nuovi, account con poteri di root, porte nuove, avvisi di rkhunter) e cosa è
  solo registro (accessi già riconosciuti, tentativi falliti → contati per il riassunto);
- avviso agli amministratori (DEVOPS_ADMINS): push + messaggio in chat con «Sono io» / «Non sono io»;
  «Sono io» segna come conosciuti IP, chiave, utente o porta; «Non sono io» dà la lista delle cose da fare.
  Alfred non agisce da solo: bloccare o spegnere resta a te;
- battito: la Sentinella scrive a ogni giro; se tace da SILENT_S, allarme «la sentinella tace» (chi entra da
  root spesso prova a spegnerla);
- container: immagini mai viste, container privilegiati o con il socket di Docker (attraverso il proxy di DevOps);
- riassunto per il briefing del mattino e tool per l'esperto DevOps.

Niente segreti negli eventi: chiavi SSH solo come impronta, file con segreti solo «modificato».
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS security_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, host TEXT NOT NULL, kind TEXT NOT NULL,
  severity TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS security_events_ts ON security_events(ts);
CREATE TABLE IF NOT EXISTS security_known (
  kind TEXT NOT NULL, value TEXT NOT NULL, label TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL,
  PRIMARY KEY (kind, value));
CREATE TABLE IF NOT EXISTS security_days (
  day TEXT NOT NULL, host TEXT NOT NULL, ssh_fail INTEGER NOT NULL DEFAULT 0, ips TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY (day, host));
CREATE TABLE IF NOT EXISTS security_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
SILENT_S = 10 * 60             # battito mancante da 10 minuti → allarme
KEEP_DAYS = 365
KNOWN_KINDS = ("ip", "key", "sudo", "port", "image")
MAX_EVENTS = 500

CHECKLIST = {
    "ssh_login": ["Togli subito la chiave sconosciuta da `authorized_keys` (l'impronta è nell'evento) e cambia le "
                  "chiavi tue e quella di deploy (`DEPLOY_SSH_KEY` nei Secrets di GitHub).",
                  "Nel firewall del provider (Hetzner) limita la porta 22 al tuo IP o usa solo Tailscale.",
                  "Guarda cosa ha fatto: `last -i`, `journalctl _COMM=sshd --since today`, `sudo journalctl _COMM=sudo`."],
    "sudo": ["Controlla il comando nell'evento; se non è tuo, cambia la password dell'utente e togli i suoi "
             "permessi sudo (`/etc/sudoers.d`)."],
    "su": ["Un cambio di utente che non hai fatto tu: cambia le password e guarda `journalctl _COMM=su`."],
    "file_changed": ["Guarda la modifica: `sudo diff` con il backup o `sudo journalctl --since -1h`; per "
                     "`authorized_keys` togli le chiavi aggiunte che non conosci."],
    "user_added": ["Blocca l'utente sconosciuto (`sudo usermod -L nome` e `sudo chage -E0 nome`) e cerca come è stato "
                   "creato."],
    "root_account": ["Un secondo account con UID 0 è quasi sempre una backdoor: bloccalo subito (`sudo usermod -L`)."],
    "port_new": ["Trova chi ascolta: `sudo ss -tulpn | grep <porta>`; se non lo riconosci, ferma il processo e "
                 "chiudi la porta nel firewall."],
    "rkhunter": ["Leggi `/var/log/rkhunter.log`: dopo un aggiornamento del sistema molti avvisi sono falsi "
                 "(`sudo rkhunter --propupd` li rinfresca), gli altri vanno capiti uno per uno."],
    "container_new": ["Guarda il container: `docker inspect <nome>`; se non è tuo, `docker stop` e `docker rm`, "
                      "poi cerca chi l'ha avviato."],
    "silent": ["Controlla la Sentinella: `sudo systemctl status alfred-sentinella`; se è stata fermata e non da te, "
               "considera il server compromesso."],
}
GENERAL = ["Se pensi che il server sia compromesso: fai uno snapshot dal pannello del provider (serve per capire), "
           "cambia TUTTE le chiavi del .env e i Secrets di GitHub, e reinstalla da zero dal backup."]


def _local(ts: float) -> datetime:
    """Ora di casa (ALFRED_TZ), non quella del server: i giorni del riassunto sono i tuoi."""
    import os
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(ts, ZoneInfo(os.getenv("ALFRED_TZ", "Europe/Rome")))


def describe(ev: dict) -> tuple[str, str] | None:
    """Evento della Sentinella → (titolo, dettaglio breve). None = tipo sconosciuto."""
    k = ev.get("kind")
    if k == "ssh_login":
        key = f", chiave {ev.get('keytype', '')} {ev['key']}" if ev.get("key") else ""
        return f"Accesso SSH come {ev.get('user')} da {ev.get('ip')}", f"metodo {ev.get('method')}{key}"
    if k == "sudo":
        return f"sudo da {ev.get('user')} (come {ev.get('as')})", f"comando: {ev.get('cmd', '')[:160]}"
    if k == "su":
        return f"su: {ev.get('user')} è diventato {ev.get('as')}", ""
    if k == "file_changed":
        extra = ""
        if ev.get("keys_added"):
            extra = "chiavi aggiunte: " + ", ".join(f"{x['fp']} ({x.get('comment', '')})" for x in ev["keys_added"])
        elif ev.get("secret"):
            extra = "file con segreti: contenuto non mostrato"
        return f"File {ev.get('change')}: {ev.get('path')}", extra
    if k == "user_added":
        return f"Nuovo utente: {ev.get('user')} (UID {ev.get('uid')})", f"shell {ev.get('shell')}"
    if k == "root_account":
        return f"Account con poteri di root: {ev.get('user')}", "UID 0 diverso da root"
    if k == "port_new":
        return f"Nuova porta in ascolto: {ev.get('port')}", ""
    if k == "rkhunter":
        w = ev.get("warnings") or []
        return f"rkhunter: {len(w)} avvisi", "; ".join(w[:3])[:300]
    if k == "container_new":
        why = "privilegiato" if ev.get("privileged") else "con il socket di Docker" if ev.get("docker_sock") else \
            "immagine mai vista"
        return f"Container {ev.get('name')} ({ev.get('image')})", why
    if k == "baseline":
        return "Sentinella attiva", (f"fotografia di {ev.get('files')} file, {ev.get('users')} utenti, "
                                     f"{ev.get('ports')} porte")
    return None


class Security:
    def __init__(self, db, clock: Callable[[], float] = time.time):
        self.db, self.clock = db, clock
        self.admins: set[str] = set()
        self.notify: Callable[[str, str, str, dict | None], Awaitable[None]] | None = None
        self.docker = None              # devops.Docker, per i container
        self._task: asyncio.Task | None = None
        self._seen_containers: set[str] = set()

    # ---------------------------------------------------------- archivio

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.execute("DELETE FROM security_events WHERE ts < ?",
                              (int((self.clock() - KEEP_DAYS * 86400) * 1000),))
        await self.db.commit()

    async def meta(self, key: str, default: str = "") -> str:
        cur = await self.db.execute("SELECT value FROM security_meta WHERE key=?", (key,))
        r = await cur.fetchone()
        return r[0] if r else default

    async def set_meta(self, key: str, value: str) -> None:
        await self.db.execute("INSERT INTO security_meta(key, value) VALUES(?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    async def known(self, kind: str, value: str) -> bool:
        cur = await self.db.execute("SELECT 1 FROM security_known WHERE kind=? AND value=?", (kind, value))
        return await cur.fetchone() is not None

    async def add_known(self, kind: str, value: str, label: str = "") -> None:
        if kind in KNOWN_KINDS and value:
            await self.db.execute("INSERT OR IGNORE INTO security_known(kind, value, label, created) VALUES(?,?,?,?)",
                                  (kind, value, label[:80], int(self.clock() * 1000)))
            await self.db.commit()

    async def forget(self, kind: str, value: str) -> bool:
        cur = await self.db.execute("DELETE FROM security_known WHERE kind=? AND value=?", (kind, value))
        await self.db.commit()
        return cur.rowcount > 0

    async def known_list(self) -> list[dict]:
        cur = await self.db.execute("SELECT kind, value, label, created FROM security_known ORDER BY kind, created")
        return [{"kind": k, "value": v, "label": lb, "created": c} for k, v, lb, c in await cur.fetchall()]

    async def _add(self, host: str, kind: str, severity: str, title: str, detail: dict, status: str,
                   ts: int | None = None) -> int:
        cur = await self.db.execute(
            "INSERT INTO security_events(ts, host, kind, severity, title, detail, status) VALUES(?,?,?,?,?,?,?)",
            (ts or int(self.clock() * 1000), host, kind, severity, title, json.dumps(detail), status))
        return int(cur.lastrowid)

    async def get(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        cur = await self.db.execute(f"SELECT id, ts, host, kind, severity, title, detail, status FROM security_events "
                                    f"WHERE id IN ({q}) ORDER BY id", ids)
        return [self._row(r) for r in await cur.fetchall()]

    async def recent(self, hours: int = 24, alerts_only: bool = False) -> list[dict]:
        since = int((self.clock() - hours * 3600) * 1000)
        cur = await self.db.execute(
            "SELECT id, ts, host, kind, severity, title, detail, status FROM security_events WHERE ts >= ? "
            + ("AND severity='alert' " if alerts_only else "") + "ORDER BY id DESC LIMIT 100", (since,))
        return [self._row(r) for r in await cur.fetchall()]

    @staticmethod
    def _row(r) -> dict:
        return {"id": r[0], "ts": r[1], "host": r[2], "kind": r[3], "severity": r[4], "title": r[5],
                "detail": json.loads(r[6]), "status": r[7]}

    async def set_status(self, ids: list[int], status: str) -> list[dict]:
        evs = [e for e in await self.get(ids) if e["severity"] == "alert"]
        for e in evs:
            await self.db.execute("UPDATE security_events SET status=? WHERE id=?", (status, e["id"]))
        await self.db.commit()
        return evs

    # ---------------------------------------------------------- eventi della Sentinella

    async def classify(self, ev: dict) -> str:
        """'alert' o 'info'."""
        k = ev.get("kind")
        if k == "ssh_login":
            return "info" if (await self.known("ip", ev.get("ip", "")) or
                              (ev.get("key") and await self.known("key", ev["key"]))) else "alert"
        if k in ("sudo", "su"):
            return "info" if await self.known("sudo", ev.get("user", "")) else "alert"
        if k == "port_new":
            return "info" if await self.known("port", ev.get("port", "")) else "alert"
        if k == "baseline":
            return "info"
        return "alert"

    async def ingest(self, payload: dict) -> list[int]:
        """Eventi da una Sentinella. Ritorna gli id degli allarmi nuovi (già notificati)."""
        host = str(payload.get("host") or "server")[:64]
        now = self.clock()
        first_beat = not await self.meta("last_beat")
        silent_alerted = await self.meta("silent_alerted") == "1"
        await self.set_meta("last_beat", str(now))
        await self.set_meta("host", host)
        await self.set_meta("silent_alerted", "0")
        st = payload.get("stats") or {}
        if st.get("ssh_fail"):
            day = _local(now).strftime("%Y-%m-%d")
            cur = await self.db.execute("SELECT ips FROM security_days WHERE day=? AND host=?", (day, host))
            r = await cur.fetchone()
            ips = json.loads(r[0]) if r else {}
            for ip, n in (st.get("fail_ips") or {}).items():
                ips[str(ip)[:45]] = ips.get(str(ip)[:45], 0) + int(n)
            ips = dict(sorted(ips.items(), key=lambda kv: -kv[1])[:20])
            await self.db.execute(
                "INSERT INTO security_days(day, host, ssh_fail, ips) VALUES(?,?,?,?) ON CONFLICT(day, host) DO "
                "UPDATE SET ssh_fail=ssh_fail+excluded.ssh_fail, ips=excluded.ips",
                (day, host, int(st["ssh_fail"]), json.dumps(ips)))
        alerts, infos = [], []
        for ev in (payload.get("events") or [])[:MAX_EVENTS]:
            if not isinstance(ev, dict):
                continue
            d = describe(ev)
            if d is None:
                continue
            sev = await self.classify(ev)
            ts = int(ev["ts"]) * 1000 if isinstance(ev.get("ts"), int) else None
            eid = await self._add(host, ev["kind"], sev, d[0], {**ev, "note": d[1]},
                                  "new" if sev == "alert" else "info", ts)
            (alerts if sev == "alert" else infos).append(eid)
            if ev["kind"] == "baseline":
                infos.append(-eid)       # segnale: prima fotografia, da raccontare
        await self.db.commit()
        if silent_alerted:
            await self._tell("✓ Sentinella di nuovo attiva", f"Il server {host} ha ripreso a mandare il battito.")
        if any(i < 0 for i in infos) or first_beat:
            await self._tell("🛡️ Sentinella attiva", f"Sto sorvegliando {host}: accessi, file critici, utenti, porte "
                                                    "e container. Ti avviso solo se qualcosa cambia.")
        if alerts:
            await self.alert(alerts)
        return alerts

    async def alert(self, ids: list[int]) -> None:
        evs = await self.get(ids)
        if not evs:
            return
        nums = ", ".join(str(e["id"]) for e in evs)
        title = ("⚠️ Sicurezza: " + evs[0]["title"])[:80] if len(evs) == 1 else f"⚠️ Sicurezza: {len(evs)} eventi"
        lines = [f"- n° {e['id']} · {e['title']}" + (f" — {e['detail'].get('note')}" if e["detail"].get("note") else "")
                 for e in evs[:12]]
        if len(evs) > 12:
            lines.append(f"- … e altri {len(evs) - 12}")
        text = "\n".join(lines) + "\n\nSei stato tu?"
        suggestion = {"id": f"security-{evs[0]['id']}", "rule": "",
                      "accept": f"Sono stato io: eventi di sicurezza n° {nums}", "acceptLabel": "Sono io",
                      "decline": f"Non sono stato io: eventi di sicurezza n° {nums}. Cosa devo fare?",
                      "declineLabel": "Non sono io"}
        await self._tell(title, text, suggestion)

    async def _tell(self, title: str, text: str, suggestion: dict | None = None) -> None:
        if self.notify is None:
            return
        if not self.admins:
            log.warning("Sicurezza: %s — nessuno da avvisare (imposta DEVOPS_ADMINS)", title)
            return
        for uid in self.admins:
            try:
                await self.notify(uid, title, text, suggestion)
            except Exception:
                log.exception("Avviso di sicurezza non consegnato a %s", uid)

    async def mine(self, ids: list[int]) -> list[dict]:
        """«Sono io»: gli allarmi diventano «miei» e IP, chiavi, utenti sudo e porte diventano conosciuti."""
        evs = await self.set_status(ids, "mine")
        for e in evs:
            d = e["detail"]
            if e["kind"] == "ssh_login":
                if d.get("key"):
                    await self.add_known("key", d["key"], f"{d.get('user')}@{d.get('ip')}")
                else:
                    await self.add_known("ip", d.get("ip", ""), d.get("user", ""))
            elif e["kind"] in ("sudo", "su"):
                await self.add_known("sudo", d.get("user", ""))
            elif e["kind"] == "port_new":
                await self.add_known("port", d.get("port", ""))
            elif e["kind"] == "container_new" and d.get("image"):
                await self.add_known("image", d["image"].split(":")[0])
        return evs

    async def not_mine(self, ids: list[int]) -> tuple[list[dict], list[str]]:
        evs = await self.set_status(ids, "notmine")
        steps: list[str] = []
        for e in evs:
            for s in CHECKLIST.get(e["kind"], []):
                if s not in steps:
                    steps.append(s)
        return evs, steps + GENERAL

    # ---------------------------------------------------------- battito e container

    async def tick(self) -> None:
        last = float(await self.meta("last_beat") or 0)
        if last and self.clock() - last > SILENT_S and await self.meta("silent_alerted") != "1":
            await self.set_meta("silent_alerted", "1")
            host = await self.meta("host", "server")
            mins = int((self.clock() - last) // 60)
            eid = await self._add(host, "silent", "alert", f"La sentinella tace da {mins} minuti",
                                  {"note": "nessun battito"}, "new")
            await self.db.commit()
            await self.alert([eid])
        if self.docker is not None and getattr(self.docker, "enabled", False):
            await self.check_containers()

    async def check_containers(self) -> None:
        try:
            cs = await self.docker.containers()
        except Exception as e:  # noqa: BLE001
            log.info("Sicurezza: Docker non leggibile (%s)", type(e).__name__)
            return
        first = await self.meta("images_baseline") != "1"
        alerts = []
        for c in cs:
            if c["id"] in self._seen_containers:
                continue
            self._seen_containers.add(c["id"])
            image = (c.get("image") or "").split("@")[0]
            repo = image.split(":")[0]
            if first:
                await self.add_known("image", repo, "fotografia iniziale")
                continue
            privileged = sock = False
            try:
                hc = (await self.docker.inspect(c["id"])).get("HostConfig") or {}
                privileged = bool(hc.get("Privileged"))
                sock = any("docker.sock" in str(b) for b in hc.get("Binds") or [])
            except Exception as e:  # noqa: BLE001
                log.info("Sicurezza: inspect di %s non riuscito (%s)", c.get("name"), type(e).__name__)
            known = await self.known("image", repo)
            if known and not privileged and not sock:
                continue
            if known and sock and "socket-proxy" in repo:   # il proxy di DevOps usa il socket per mestiere
                continue
            ev = {"kind": "container_new", "name": c.get("name"), "image": image, "privileged": privileged,
                  "docker_sock": sock}
            title, note = describe(ev)
            alerts.append(await self._add(await self.meta("host", "server"), "container_new", "alert", title,
                                          {**ev, "note": note}, "new"))
        if first:
            await self.set_meta("images_baseline", "1")
        await self.db.commit()
        if alerts:
            await self.alert(alerts)

    def start(self, interval_s: float = 60) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(interval_s))

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self, interval_s: float) -> None:
        while True:
            await asyncio.sleep(interval_s)
            try:
                await self.tick()
            except Exception:
                log.exception("Sicurezza: giro non riuscito")

    # ---------------------------------------------------------- riassunti

    async def summary(self, hours: int = 24) -> dict:
        evs = await self.recent(hours)
        day = _local(self.clock()).strftime("%Y-%m-%d")
        cur = await self.db.execute("SELECT COALESCE(SUM(ssh_fail), 0) FROM security_days WHERE day=?", (day,))
        fails = (await cur.fetchone())[0]
        last = float(await self.meta("last_beat") or 0)
        return {"alerts": [e for e in evs if e["severity"] == "alert"],
                "open": [e for e in evs if e["status"] == "new"],
                "logins": [e for e in evs if e["kind"] == "ssh_login"],
                "ssh_fail_today": int(fails),
                "sentinel": "mai collegata" if not last else
                            ("attiva" if self.clock() - last <= SILENT_S else f"zitta da {int((self.clock() - last) // 60)} min")}

    async def briefing(self, user_id: str) -> str | None:
        if user_id not in self.admins:
            return None
        s = await self.summary(24)
        if s["sentinel"] == "mai collegata":
            return None
        parts = [f"sentinella {s['sentinel']}", f"{len(s['logins'])} accessi SSH"]
        if s["open"]:
            parts.append(f"{len(s['open'])} allarmi senza risposta: " + "; ".join(e["title"] for e in s["open"][:3]))
        else:
            parts.append("nessun allarme aperto")
        parts.append(f"{s['ssh_fail_today']} tentativi respinti oggi")
        return "Sicurezza del server: " + ", ".join(parts)


# ------------------------------------------------------------------ endpoint POST /security/events

async def handle_events(security: Security | None, expected: str, authorization: str | None,
                        raw: bytes) -> tuple[int, dict]:
    """(stato HTTP, risposta). Senza token configurato (≥ 32 caratteri) l'endpoint non esiste (404); il token si
    confronta a tempo costante; corpo massimo 2 MB."""
    import hmac
    if len(expected) < 32 or security is None:
        return 404, {}
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), expected.encode()):
        return 401, {}
    if len(raw) > 2_000_000:
        return 413, {}
    try:
        body = json.loads(raw)
    except ValueError:
        return 400, {}
    if not isinstance(body, dict) or not isinstance(body.get("events", []), list):
        return 400, {}
    alerts = await security.ingest(body)
    return 200, {"ok": True, "alerts": len(alerts)}


# ------------------------------------------------------------------ tool per l'esperto DevOps

_sec: Security | None = None


def configure(sec: Security | None) -> None:
    global _sec
    _sec = sec


def _check() -> str | None:
    from .tools import _turn
    if _sec is None:
        return "La Sentinella non è configurata (SENTINEL_TOKEN nel .env e servizio sul server)."
    if _sec.admins and _turn().user_id not in _sec.admins:
        return "La sicurezza del server è riservata agli amministratori."
    return None


def _when(ms: int) -> str:
    return _local(ms / 1000).strftime("%d/%m %H:%M")


@tool
async def sicurezza_stato(ore: int = 24) -> str:
    """Sicurezza del server: allarmi, accessi SSH, tentativi respinti e stato della Sentinella nelle ultime ore
    («qualcuno è entrato nel server?», «com'è la sicurezza?», «chi ha fatto accesso?»)."""
    if (e := _check()):
        return e
    s = await _sec.summary(max(1, min(ore, 24 * 30)))
    out = [f"Sentinella: {s['sentinel']}. Tentativi SSH respinti oggi: {s['ssh_fail_today']}."]
    if s["alerts"]:
        out.append("Allarmi:")
        out += [f"- n° {e['id']} {_when(e['ts'])} · {e['title']} · "
                + {"new": "SENZA RISPOSTA", "mine": "eri tu", "notmine": "NON eri tu"}.get(e["status"], e["status"])
                for e in s["alerts"][:20]]
    else:
        out.append("Nessun allarme.")
    ok = [e for e in s["logins"] if e["severity"] == "info"]
    if ok:
        out.append(f"Accessi riconosciuti: {len(ok)} (ultimo {_when(ok[0]['ts'])}, {ok[0]['title']}).")
    return "\n".join(out)


class _Ids(BaseModel):
    numeri: list[int] = Field(description="numeri degli eventi di sicurezza")


@tool(args_schema=_Ids)
async def sicurezza_sono_io(numeri: list[int]) -> str:
    """«Sono stato io»: gli eventi indicati erano tuoi. IP, chiavi SSH, utenti sudo, porte e immagini diventano
    conosciuti e non daranno più allarme."""
    if (e := _check()):
        return e
    evs = await _sec.mine(numeri)
    if not evs:
        return "Nessun allarme con quei numeri."
    return "Segnati come tuoi: " + "; ".join(f"n° {x['id']} {x['title']}" for x in evs) + \
        ". La prossima volta non ti disturbo per gli stessi accessi."


@tool(args_schema=_Ids)
async def sicurezza_non_sono_io(numeri: list[int]) -> str:
    """«Non sono stato io»: gli eventi indicati NON erano tuoi. Restituisce la lista delle cose da fare subito;
    Alfred non blocca e non spegne niente da solo."""
    if (e := _check()):
        return e
    evs, steps = await _sec.not_mine(numeri)
    if not evs:
        return "Nessun allarme con quei numeri."
    return ("Possibile intrusione: " + "; ".join(f"n° {x['id']} {x['title']}" for x in evs) +
            "\nCose da fare, in ordine (spiegale con calma, una alla volta se serve):\n" +
            "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))


@tool
async def sicurezza_conosciuti() -> str:
    """Cosa la Sentinella considera conosciuto: IP, chiavi SSH, utenti sudo, porte, immagini Docker."""
    if (e := _check()):
        return e
    ks = await _sec.known_list()
    if not ks:
        return "Niente di conosciuto per ora."
    return "\n".join(f"- {k['kind']}: {k['value']}" + (f" ({k['label']})" if k["label"] else "") for k in ks)


class _Forget(BaseModel):
    tipo: str = Field(description="ip, key, sudo, port o image")
    valore: str = Field(description="il valore esatto, come in sicurezza_conosciuti")


@tool(args_schema=_Forget)
async def sicurezza_dimentica(tipo: str, valore: str) -> str:
    """Toglie qualcosa dai conosciuti (es. una chiave persa o un IP che non usi più): tornerà a dare allarme."""
    if (e := _check()):
        return e
    ok = await _sec.forget(tipo, valore)
    return f"Tolto: {tipo} {valore}." if ok else "Non era tra i conosciuti."


SECURITY_TOOLS = [sicurezza_stato, sicurezza_sono_io, sicurezza_non_sono_io, sicurezza_conosciuti, sicurezza_dimentica]
