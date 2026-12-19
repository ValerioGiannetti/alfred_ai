#!/usr/bin/env python3
"""Sentinella di Alfred: guarda chi entra nel server e cosa cambia, e lo dice ad Alfred.

Gira sull'HOST (non nel container di Alfred) come servizio di sistema, con i permessi per LEGGERE log e file di
sistema. Non agisce mai: niente blocchi, niente comandi da Alfred. Manda eventi; Alfred non può darle ordini.

Controlli, ogni INTERVAL secondi (predefinito 60):
- accessi SSH riusciti (utente, IP, impronta della chiave), tentativi falliti (solo contati), sudo e su;
- file critici: hash a confronto con la fotografia iniziale (chiavi SSH aggiunte → impronta, mai la chiave intera;
  file con segreti → solo «modificato»);
- utenti nuovi e account con UID 0 diversi da root;
- porte in ascolto nuove;
- una volta a settimana, se installato, rkhunter.
Al primo avvio scatta solo la fotografia (nessun allarme). Il battito parte a ogni giro: se smette, Alfred avvisa.

Solo libreria standard di Python 3.10+. Configurazione in /etc/alfred-sentinella.env:
  ALFRED_URL=https://alfred.example.org     SENTINEL_TOKEN=…     INTERVAL=60
  WATCH_EXTRA=/opt/alfred_ai/docker-compose.yml,/opt/practiko/docker-compose.yml   (file in più da sorvegliare)
Stato (fotografie, posizione nei log, coda degli eventi non consegnati) in /var/lib/alfred-sentinella/state.json.
"""
from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "1"
STATE_DIR = Path(os.getenv("SENTINEL_STATE_DIR", "/var/lib/alfred-sentinella"))
WATCH = [
    "/etc/passwd", "/etc/group", "/etc/shadow", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d/*",
    "/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d/*", "/root/.ssh/authorized_keys", "/home/*/.ssh/authorized_keys",
    "/etc/crontab", "/etc/cron.d/*", "/var/spool/cron/crontabs/*", "/etc/ld.so.preload",
    "/etc/systemd/system/*.service", "/etc/systemd/system/*.timer", "/etc/rc.local", "/etc/profile.d/*",
    "/etc/pam.d/sshd", "/etc/pam.d/sudo", "/etc/hosts",
]
SECRET_FILES = re.compile(r"(shadow|\.env|secret|token|key\.pem|id_[a-z0-9]+$)")   # mai il contenuto, solo «modificato»
MAX_QUEUE = 500

# ------------------------------------------------------------------ righe dei log di autenticazione

RX_ACCEPT = re.compile(r"Accepted (?P<method>publickey|password|keyboard-interactive/pam) for (?P<user>\S+) from "
                       r"(?P<ip>[0-9a-fA-F.:]+) port \d+(?: [^\s:]+)?(?:: (?P<keytype>\S+) (?P<fp>SHA256:\S+))?")
RX_FAIL = re.compile(r"(?:Failed (?:password|publickey) for (?:invalid user )?(?P<user>\S+)|Invalid user (?P<user2>\S+))"
                     r" from (?P<ip>[0-9a-fA-F.:]+)")
RX_SUDO = re.compile(r"^\s*(?P<user>\S+) : (?:.*?; )?TTY=(?P<tty>\S+) ; PWD=\S+ ; USER=(?P<as>\S+) ; COMMAND=(?P<cmd>.+)$")
RX_SU = re.compile(r"pam_unix\(su(?:-l)?:session\): session opened for user (?P<as>[^\s(]+)(?:\(uid=\d+\))? by (?P<user>[^\s(]*)")


def parse_auth(ident: str, msg: str) -> tuple[str, dict] | None:
    """Una riga del log → ("ssh_login"|"ssh_fail"|"sudo"|"su", dati) oppure None."""
    if ident in ("sshd", "sshd-session", "ssh"):
        m = RX_ACCEPT.search(msg)
        if m:
            return "ssh_login", {"user": m["user"], "ip": m["ip"], "method": m["method"],
                                 "key": m["fp"] or "", "keytype": m["keytype"] or ""}
        m = RX_FAIL.search(msg)
        if m:
            return "ssh_fail", {"user": m["user"] or m["user2"], "ip": m["ip"]}
    elif ident == "sudo":
        m = RX_SUDO.match(msg)
        if m:
            return "sudo", {"user": m["user"], "as": m["as"], "cmd": m["cmd"][:200], "tty": m["tty"]}
    elif ident in ("su", "su-l"):
        m = RX_SU.search(msg)
        if m:
            return "su", {"user": m["user"] or "?", "as": m["as"]}
    return None


RX_SYSLOG = re.compile(r"^\S+(?:\s+\d+\s+\S+)?\s+\S+\s+(?P<ident>[\w.\-]+)(?:\[\d+\])?:\s(?P<msg>.*)$")


def syslog_split(line: str) -> tuple[str, str] | None:
    """«Dec 19 10:00:01 host sshd[12]: msg» o «2026-12-19T10:00:01+01:00 host sshd[12]: msg» → (ident, msg)."""
    m = RX_SYSLOG.match(line)
    return (m["ident"], m["msg"]) if m else None


class AuthLog:
    """Righe nuove dal journal (journalctl, posizione salvata con il cursore) o da /var/log/auth.log."""

    def __init__(self, state: dict):
        self.state = state

    def lines(self) -> list[tuple[str, str]]:
        if shutil.which("journalctl"):
            try:
                return self._journal()
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
        return self._file("/var/log/auth.log") or self._file("/var/log/secure")

    def _journal(self) -> list[tuple[str, str]]:
        cur = self.state.get("journal_cursor")
        cmd = ["journalctl", "-o", "json", "--no-pager", "-q",
               "SYSLOG_IDENTIFIER=sshd", "+", "SYSLOG_IDENTIFIER=sshd-session", "+",
               "SYSLOG_IDENTIFIER=sudo", "+", "SYSLOG_IDENTIFIER=su"]
        cmd += ["--after-cursor", cur] if cur else ["--since", "-5min"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout
        res = []
        for raw in out.splitlines():
            e = json.loads(raw)
            self.state["journal_cursor"] = e.get("__CURSOR", cur)
            msg = e.get("MESSAGE")
            if isinstance(msg, list):       # journal con byte non UTF-8
                msg = bytes(msg).decode("utf-8", "replace")
            res.append((e.get("SYSLOG_IDENTIFIER", ""), msg or ""))
        return res

    def _file(self, path: str) -> list[tuple[str, str]]:
        try:
            st = os.stat(path)
        except OSError:
            return []
        pos = self.state.get("auth_pos", {})
        if pos.get("path") != path or pos.get("inode") != st.st_ino or pos.get("offset", 0) > st.st_size:
            offset = st.st_size if not pos else 0      # primo avvio: dalla fine; file ruotato: dall'inizio
        else:
            offset = pos["offset"]
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read(5_000_000)
            offset = f.tell()
        self.state["auth_pos"] = {"path": path, "inode": st.st_ino, "offset": offset}
        out = []
        for line in data.decode("utf-8", "replace").splitlines():
            s = syslog_split(line)
            if s:
                out.append(s)
        return out


# ------------------------------------------------------------------ file critici

def key_fingerprints(text: str) -> dict[str, str]:
    """authorized_keys → {impronta SHA256 (come ssh-keygen -l): commento}. Mai la chiave intera negli eventi."""
    out = {}
    for line in text.splitlines():
        parts = line.strip().split()
        for i, p in enumerate(parts):
            if p.startswith(("ssh-", "ecdsa-", "sk-")) and i + 1 < len(parts):
                try:
                    blob = base64.b64decode(parts[i + 1], validate=True)
                except (ValueError, base64.binascii.Error):
                    break
                fp = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
                out[fp] = " ".join(parts[i + 2:])[:80] or p
                break
    return out


def snapshot(patterns: list[str]) -> dict[str, dict]:
    files = {}
    for pat in patterns:
        for path in sorted(glob.glob(pat)) if any(c in pat for c in "*?[") else [pat]:
            try:
                data = Path(path).read_bytes()
            except (FileNotFoundError, IsADirectoryError, PermissionError):
                continue
            info = {"sha": hashlib.sha256(data).hexdigest()}
            if path.endswith("authorized_keys"):
                info["keys"] = key_fingerprints(data.decode("utf-8", "replace"))
            files[path] = info
    return files


def diff_files(old: dict, new: dict) -> list[dict]:
    events = []
    for path in sorted(set(old) | set(new)):
        o, n = old.get(path), new.get(path)
        if o and n and o["sha"] == n["sha"]:
            continue
        ev = {"kind": "file_changed", "path": path,
              "change": "aggiunto" if not o else "rimosso" if not n else "modificato"}
        if path.endswith("authorized_keys"):
            ok, nk = (o or {}).get("keys", {}), (n or {}).get("keys", {})
            ev["keys_added"] = [{"fp": fp, "comment": nk[fp]} for fp in nk if fp not in ok]
            ev["keys_removed"] = [{"fp": fp, "comment": ok[fp]} for fp in ok if fp not in nk]
        ev["secret"] = bool(SECRET_FILES.search(path))
        events.append(ev)
    return events


# ------------------------------------------------------------------ utenti e porte

def read_users(path: str = "/etc/passwd") -> dict[str, dict]:
    users = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        p = line.split(":")
        if len(p) >= 7 and p[0]:
            try:
                users[p[0]] = {"uid": int(p[2]), "shell": p[6]}
            except ValueError:
                continue
    return users


def diff_users(old: dict, new: dict) -> list[dict]:
    ev = []
    for u in sorted(set(new) - set(old)):
        ev.append({"kind": "user_added", "user": u, "uid": new[u]["uid"], "shell": new[u]["shell"]})
    for u, info in sorted(new.items()):
        if info["uid"] == 0 and u != "root" and (u not in old or old[u]["uid"] != 0):
            ev.append({"kind": "root_account", "user": u})
    return ev


def _hex_addr(h: str) -> str:
    if len(h) == 8:
        return socket.inet_ntop(socket.AF_INET, bytes.fromhex(h)[::-1])
    b = bytes.fromhex(h)
    return socket.inet_ntop(socket.AF_INET6, b"".join(b[i:i + 4][::-1] for i in range(0, 16, 4)))


def listening(proc: str = "/proc/net") -> set[str]:
    """Porte in ascolto «tcp 0.0.0.0:22» da /proc/net (tcp: stato 0A; udp: 07 non connesso, su indirizzo jolly)."""
    out = set()
    for proto, state in (("tcp", "0A"), ("tcp6", "0A"), ("udp", "07"), ("udp6", "07")):
        try:
            rows = Path(proc, proto).read_text().splitlines()[1:]
        except OSError:
            continue
        for r in rows:
            f = r.split()
            if len(f) < 4 or f[3] != state:
                continue
            addr, port = f[1].split(":")
            ip = _hex_addr(addr)
            if proto.startswith("udp") and ip not in ("0.0.0.0", "::"):
                continue
            out.add(f"{proto.rstrip('6')} {ip}:{int(port, 16)}")
    return out


# ------------------------------------------------------------------ invio ad Alfred

def post(url: str, token: str, payload: dict, timeout: float = 20) -> bool:
    req = urllib.request.Request(url.rstrip("/") + "/security/events", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                                          "User-Agent": f"alfred-sentinella/{VERSION}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"invio non riuscito: {e}", file=sys.stderr)
        return False


class Sentinel:
    def __init__(self, url: str, token: str, extra: list[str] | None = None, state_dir: Path = STATE_DIR,
                 proc: str = "/proc/net", passwd: str = "/etc/passwd"):
        self.url, self.token, self.proc, self.passwd = url, token, proc, passwd
        self.patterns = WATCH + (extra or [])
        self.state_file = state_dir / "state.json"
        state_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.state = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            self.state = {}
        self.auth = AuthLog(self.state)

    def save(self) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        os.chmod(tmp, 0o600)
        tmp.replace(self.state_file)

    def collect(self) -> tuple[list[dict], dict]:
        events: list[dict] = []
        stats = {"ssh_fail": 0, "fail_ips": {}}
        first = "files" not in self.state
        for ident, msg in self.auth.lines():
            p = parse_auth(ident, msg)
            if not p:
                continue
            kind, data = p
            if kind == "ssh_fail":
                stats["ssh_fail"] += 1
                stats["fail_ips"][data["ip"]] = stats["fail_ips"].get(data["ip"], 0) + 1
            elif not first:
                events.append({"kind": kind, **data})
        files = snapshot(self.patterns)
        users = read_users(self.passwd)
        ports = sorted(listening(self.proc))
        if first:
            events.append({"kind": "baseline", "files": len(files), "users": len(users), "ports": len(ports)})
        else:
            events += diff_files(self.state["files"], files)
            events += diff_users(self.state.get("users", {}), users)
            for p in sorted(set(ports) - set(self.state.get("ports", []))):
                events.append({"kind": "port_new", "port": p})
        self.state.update(files=files, users=users, ports=ports)
        events += self.rkhunter()
        stats["fail_ips"] = dict(sorted(stats["fail_ips"].items(), key=lambda kv: -kv[1])[:10])
        now = int(time.time())
        for e in events:
            e.setdefault("ts", now)
        return events, stats

    def rkhunter(self) -> list[dict]:
        if not shutil.which("rkhunter") or time.time() - self.state.get("rkhunter_at", 0) < 7 * 86400:
            return []
        self.state["rkhunter_at"] = time.time()
        try:
            out = subprocess.run(["rkhunter", "--check", "--sk", "--rwo", "--nocolors"], capture_output=True,
                                 text=True, timeout=1800, check=False).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        warnings = [w.strip() for w in out.splitlines() if w.strip()][:20]
        return [{"kind": "rkhunter", "warnings": warnings}] if warnings else []

    def tick(self) -> bool:
        events, stats = self.collect()
        queue = (self.state.get("queue") or []) + events
        payload = {"host": socket.gethostname(), "version": VERSION, "events": queue[-MAX_QUEUE:], "stats": stats}
        ok = post(self.url, self.token, payload)
        self.state["queue"] = [] if ok else queue[-MAX_QUEUE:]   # non consegnati: riprova al giro dopo
        self.save()
        return ok


def load_env(path: str = "/etc/alfred-sentinella.env") -> None:
    try:
        for line in Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


def main() -> int:
    load_env()
    url, token = os.getenv("ALFRED_URL", ""), os.getenv("SENTINEL_TOKEN", "")
    if not url or len(token) < 32:
        print("Mancano ALFRED_URL o SENTINEL_TOKEN (almeno 32 caratteri) in /etc/alfred-sentinella.env",
              file=sys.stderr)
        return 2
    extra = [p.strip() for p in os.getenv("WATCH_EXTRA", "").split(",") if p.strip()]
    s = Sentinel(url, token, extra)
    interval = max(30, int(os.getenv("INTERVAL", "60")))
    once = "--once" in sys.argv
    while True:
        try:
            s.tick()
        except Exception as e:  # noqa: BLE001 — la sentinella non deve fermarsi per un giro storto
            print(f"giro non riuscito: {type(e).__name__}: {e}", file=sys.stderr)
        if once:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
