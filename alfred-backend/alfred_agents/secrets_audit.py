"""Controllo delle chiavi: quali sono configurate, da quanto non si cambiano, quali sono state esposte, se compaiono
nei log. Non mostra MAI una chiave: lavora con un'impronta (i primi 12 caratteri dell'hash SHA-256).

- All'avvio si registra l'impronta di ogni chiave presente nell'ambiente; quando la chiave cambia (rotazione) cambia
  l'impronta e l'età riparte da zero.
- Una chiave si può segnare come "esposta" (incollata in una chat, finita in un repository…): resta un problema
  finché non viene sostituita.
- Nei log dei container si cercano i valori delle chiavi attuali e le forme tipiche delle chiavi (gsk_…, AIza…,
  GOCSPX-…, ghp_…, sk-…): una chiave nei log va considerata esposta.
- Il ciclo DevOps segnala agli amministratori le chiavi esposte o più vecchie di SECRETS_ROTATE_DAYS (180).

Guida alla rotazione di ogni chiave: docs/CHIAVI.md.
"""
from __future__ import annotations

import hashlib
import os
import re
import time

# chiavi che Alfred legge dall'ambiente (i nomi, non i valori)
SECRET_NAMES = (
    "GROQ_API_KEY", "GOOGLE_CLIENT_SECRET", "ALFRED_SECRET_KEY", "QDRANT_API_KEY", "TAVILY_API_KEY",
    "GOOGLE_PLACES_API_KEY", "GOOGLE_MAPS_API_KEY", "TICKETMASTER_API_KEY", "SPOONACULAR_API_KEY", "USDA_API_KEY", "SERPAPI_API_KEY",
    "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN", "SENTINEL_TOKEN", "FINANCE_API_TOKEN", "LOCAL_LLM_KEY", "BODY_GPU_TOKEN",
    "FALLBACK_LLM_KEY",
)
LABELS = {
    "GROQ_API_KEY": "Groq", "GOOGLE_CLIENT_SECRET": "Google OAuth (client secret)",
    "ALFRED_SECRET_KEY": "chiave di cifratura dei token Google", "QDRANT_API_KEY": "Qdrant",
    "TAVILY_API_KEY": "Tavily", "GOOGLE_PLACES_API_KEY": "Google Places",
    "GOOGLE_MAPS_API_KEY": "Google Routes (esci adesso)", "TICKETMASTER_API_KEY": "Ticketmaster",
    "SPOONACULAR_API_KEY": "Spoonacular", "USDA_API_KEY": "USDA", "SERPAPI_API_KEY": "SerpAPI",
    "GEMINI_API_KEY": "Gemini", "ANTHROPIC_API_KEY": "Anthropic", "GITHUB_TOKEN": "GitHub", "SENTINEL_TOKEN": "Sentinella",
    "FINANCE_API_TOKEN": "app di finanza", "LOCAL_LLM_KEY": "endpoint dei modelli (RunPod)",
    "BODY_GPU_TOKEN": "worker GPU del corpo 3D", "FALLBACK_LLM_KEY": "modello di riserva (Cerebras)",
}
# forme tipiche delle chiavi, per trovarle nei log anche se non sono le nostre attuali
PATTERNS = {
    "Groq": re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    "Google API": re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    "Google OAuth": re.compile(r"\bGOCSPX-[0-9A-Za-z_\-]{20,}"),
    "GitHub": re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}"),
    "OpenAI/Anthropic": re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{20,}"),
    "chiave privata": re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS secret_fingerprints (
  name TEXT NOT NULL, fp TEXT NOT NULL, first_seen REAL NOT NULL, exposed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (name, fp));
"""


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def current() -> dict[str, str]:
    """{nome: valore} delle chiavi presenti (solo per uso interno: mai restituito)."""
    out = {}
    for n in SECRET_NAMES:
        v = (os.getenv(n) or "").strip()
        if len(v) >= 8:
            out[n] = v
    return out


def scan_text(text: str, secrets: dict[str, str]) -> dict[str, int]:
    """Quante volte compaiono nel testo le chiavi attuali (per nome) e le forme tipiche (per tipo)."""
    hits: dict[str, int] = {}
    for n, v in secrets.items():
        c = text.count(v)
        if c:
            hits[n] = c
    for kind, rx in PATTERNS.items():
        c = len(rx.findall(text))
        if c:
            hits[f"forma {kind}"] = c
    return hits


class SecretsAudit:
    def __init__(self, db, rotate_days: int | None = None):
        self.db = db
        self.rotate_days = rotate_days or int(os.getenv("SECRETS_ROTATE_DAYS", "180"))
        self._leaks: dict[str, dict[str, int]] = {}
        self._leaks_at = 0.0

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()
        await self.refresh()

    async def refresh(self) -> None:
        now = time.time()
        for n, v in current().items():
            await self.db.execute("INSERT OR IGNORE INTO secret_fingerprints(name, fp, first_seen) VALUES (?,?,?)",
                                  (n, fingerprint(v), now))
        await self.db.commit()

    async def mark_exposed(self, names: list[str]) -> list[str]:
        """Segna come esposte le chiavi ATTUALI con questi nomi (o etichette). Ritorna i nomi segnati."""
        await self.refresh()
        cur = current()
        wanted = {self.resolve(x) for x in names} - {None}
        done = []
        for n in wanted:
            if n in cur:
                await self.db.execute("UPDATE secret_fingerprints SET exposed=1 WHERE name=? AND fp=?",
                                      (n, fingerprint(cur[n])))
                done.append(n)
        await self.db.commit()
        return sorted(done)

    @staticmethod
    def resolve(name: str) -> str | None:
        k = (name or "").strip().upper().replace(" ", "_")
        if k in SECRET_NAMES:
            return k
        low = (name or "").strip().lower()
        for n, label in LABELS.items():
            if low and (low in label.lower() or label.lower().startswith(low) or low in n.lower()):
                return n
        return None

    async def scan_logs(self, docker, hours: int = 168, force: bool = False) -> dict[str, dict[str, int]]:
        """Chiavi nei log dei container (al massimo una volta all'ora, salvo force)."""
        if docker is None or not getattr(docker, "enabled", False):
            return {}
        if not force and time.time() - self._leaks_at < 3600:
            return self._leaks
        secrets = current()
        leaks: dict[str, dict[str, int]] = {}
        for c in await docker.containers():
            try:
                text = await docker.logs(c["id"], tail=3000, since_s=hours * 3600)
            except Exception:  # noqa: BLE001
                continue
            hits = scan_text(text, secrets)
            if hits:
                leaks[c["name"]] = hits
        self._leaks, self._leaks_at = leaks, time.time()
        return leaks

    async def report(self, docker=None, force_scan: bool = False) -> dict:
        await self.refresh()
        now = time.time()
        rows = []
        for n, v in current().items():
            c = await self.db.execute("SELECT first_seen, exposed FROM secret_fingerprints WHERE name=? AND fp=?",
                                      (n, fingerprint(v)))
            r = await c.fetchone()
            first, exposed = (r[0], bool(r[1])) if r else (now, False)
            age = int((now - first) / 86400)
            rows.append({"name": n, "label": LABELS.get(n, n), "fingerprint": fingerprint(v), "age_days": age,
                         "exposed": exposed, "due": exposed or age >= self.rotate_days})
        leaks = await self.scan_logs(docker, force=force_scan)
        leaked_names = {k for hits in leaks.values() for k in hits if k in SECRET_NAMES}
        for r in rows:
            if r["name"] in leaked_names:
                r["in_logs"] = True
                r["due"] = True
        missing_env = [n for n in SECRET_NAMES if n not in current()]
        return {"keys": rows, "leaks": leaks, "rotate_days": self.rotate_days, "not_configured": missing_env}

    async def problems(self, docker=None) -> list[str]:
        r = await self.report(docker)
        out = []
        for k in r["keys"]:
            if k["exposed"]:
                out.append(f"chiave {k['label']} esposta: va sostituita")
            elif k.get("in_logs"):
                out.append(f"chiave {k['label']} nei log: va sostituita")
            elif k["due"]:
                out.append(f"chiave {k['label']} non cambiata da {k['age_days']} giorni")
        for name, hits in r["leaks"].items():
            kinds = [h for h in hits if not h.startswith(tuple(SECRET_NAMES))]
            if kinds:
                out.append(f"forme di chiavi nei log di {name}: {', '.join(kinds)}")
        return out


def report_text(r: dict) -> str:
    if not r["keys"]:
        return "Nessuna chiave configurata nell'ambiente."
    lines = [f"Chiavi configurate (si consiglia di cambiarle ogni {r['rotate_days']} giorni; mai mostrate, solo "
             "l'impronta):"]
    for k in sorted(r["keys"], key=lambda k: (not k["due"], k["label"])):
        state = ("ESPOSTA: sostituiscila" if k["exposed"] else "NEI LOG: sostituiscila" if k.get("in_logs")
                 else "da cambiare" if k["due"] else "ok")
        lines.append(f"- {k['label']} ({k['name']}, impronta {k['fingerprint']}): {k['age_days']} giorni, {state}")
    if r["leaks"]:
        lines.append("Nei log dei container (ultimi 7 giorni):")
        for name, hits in r["leaks"].items():
            lines.append(f"- {name}: " + ", ".join(f"{LABELS.get(h, h)} ×{n}" for h, n in hits.items()))
    else:
        lines.append("Nessuna chiave trovata nei log dei container.")
    lines.append("Come cambiarle una per una: docs/CHIAVI.md. Dopo la rotazione l'età riparte da zero da sola.")
    return "\n".join(lines)
