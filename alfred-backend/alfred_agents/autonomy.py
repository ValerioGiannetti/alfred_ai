"""Autonomia di Alfred: autorizzazioni permanenti, registro di tutte le azioni, annullamento.

Finora ogni azione che esce da Alfred (evento in calendario, email, riavvio di un container…) passava da una card
di conferma. Con un'**autorizzazione** l'utente dice una volta "questa categoria di azioni puoi farla da solo",
con dei limiti:
- un tipo di azione dall'elenco `KINDS` (le azioni irreversibili o pericolose NON si possono autorizzare);
- un ambito obbligatorio per i tipi delicati: destinatari ammessi per le email, container ammessi per i riavvii;
- un massimo di azioni nelle 24 ore, una scadenza facoltativa;
- `from_triggers`: se vale anche per le azioni nate dalle regole automatiche (triggers.py). Di default NO: una
  regola che reagisce a un'email esterna non deve poter agire da sola, salvo scelta esplicita.

Concedere un'autorizzazione è a sua volta un'azione con conferma (card): il modello non può darsela da solo.
Revocarla invece è immediato.

Ogni azione eseguita, da solo o dopo una conferma, finisce nel **registro** (`autonomy_log`) con chi l'ha decisa
(autorizzazione n°, conferma, regola) e, quando si può, i dati per **annullarla** (es. l'id dell'evento creato).
Gli annullamenti sono funzioni registrate per tipo (`register_undo`), così valgono anche dopo un riavvio.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

DAY_MS = 86_400_000

# tipi di azione che si possono autorizzare; "scope" = ambito obbligatorio
KINDS: dict[str, dict[str, Any]] = {
    "calendar.create": {"label": "creare eventi nel tuo calendario", "scope": None, "undo": True},
    "calendar.update": {"label": "spostare o modificare eventi del tuo calendario", "scope": None, "undo": False},
    "email.send": {"label": "inviare email", "scope": "recipients", "undo": False},
    "email.unsubscribe": {"label": "disiscriverti dalle newsletter", "scope": None, "undo": False},
    "server.restart": {"label": "riavviare container del server", "scope": "containers", "undo": False},
    # iniziativa (proactive.py): le proposte che toccano solo i TUOI programmi (spostare l'allenamento per un
    # imprevisto, una versione corta per una giornata piena). Le azioni verso l'esterno restano card.
    "proactive.act": {"label": "fare da solo le proposte che toccano solo i tuoi programmi (es. spostare "
                               "l'allenamento quando c'è un imprevisto)", "scope": None, "undo": False},
}
# mai autorizzabili: cancellano, pagano, danno permessi
NEVER = ("calendar.delete", "project.delete", "study.delete", "plan.delete", "booking", "autonomy.grant",
         "trigger.create", "skill.lesson", "files.delete")

SCHEMA = """
CREATE TABLE IF NOT EXISTS autonomy_rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, kind TEXT NOT NULL, scope TEXT NOT NULL,
  max_per_day INTEGER NOT NULL DEFAULT 5, expires INTEGER, enabled INTEGER NOT NULL DEFAULT 1,
  created INTEGER NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS autonomy_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL,
  title TEXT NOT NULL, summary TEXT, source TEXT NOT NULL, rule_id INTEGER, status TEXT NOT NULL,
  message TEXT, undo TEXT, undone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS autonomy_log_user ON autonomy_log(user_id, ts);
"""

UndoFn = Callable[[str, dict], Awaitable[str]]
_UNDO: dict[str, UndoFn] = {}


def register_undo(kind: str, fn: UndoFn) -> None:
    """Annullamento per un tipo di dati di undo (es. 'calendar.event' → cancella l'evento creato)."""
    _UNDO[kind] = fn


def _now() -> int:
    return int(time.time() * 1000)


def _norm_list(v) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[,;]", v)
    return sorted({str(x).strip().lower() for x in (v or []) if str(x).strip()})


def scope_ok(kind: str, scope: dict, facts: dict) -> bool:
    """L'azione rientra nell'ambito dell'autorizzazione?"""
    need = KINDS.get(kind, {}).get("scope")
    if need == "recipients":
        allowed = _norm_list(scope.get("recipients"))
        got = _norm_list(facts.get("recipients"))
        if not allowed or not got:
            return False
        for r in got:   # indirizzo esatto, oppure @dominio
            if r not in allowed and not any(a.startswith("@") and r.endswith(a) for a in allowed):
                return False
    if need == "containers":
        allowed = _norm_list(scope.get("containers"))
        name = str(facts.get("container") or "").lower()
        if not allowed or not name or not any(a == name or a in name for a in allowed):
            return False
    words = _norm_list(scope.get("title_contains"))
    if words and not any(w in str(facts.get("title") or "").lower() for w in words):
        return False
    return True


@dataclass
class Rule:
    id: int
    user_id: str
    kind: str
    scope: dict
    max_per_day: int
    expires: int | None
    enabled: bool
    created: int
    note: str | None

    def describe(self) -> str:
        k = KINDS.get(self.kind, {}).get("label", self.kind)
        bits = [k]
        if self.scope.get("recipients"):
            bits.append("solo a " + ", ".join(_norm_list(self.scope["recipients"])))
        if self.scope.get("containers"):
            bits.append("solo " + ", ".join(_norm_list(self.scope["containers"])))
        if self.scope.get("title_contains"):
            bits.append("se il titolo contiene " + "/".join(_norm_list(self.scope["title_contains"])))
        bits.append(f"max {self.max_per_day} al giorno")
        bits.append("anche dalle regole automatiche" if self.scope.get("from_triggers") else
                    "solo su tua richiesta in chat")
        if self.expires:
            bits.append("fino al " + time.strftime("%d/%m/%Y", time.localtime(self.expires / 1000)))
        return ", ".join(bits)


class Autonomy:
    def __init__(self, db):
        self.db = db
        self.notify: Callable[[str, dict], Awaitable[None]] | None = None   # avviso all'app (impostato all'avvio)

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ---------------------------------------------------------------- autorizzazioni
    async def grant(self, uid: str, kind: str, scope: dict, max_per_day: int = 5, days: int | None = None,
                    note: str | None = None) -> int:
        if kind not in KINDS or kind.startswith(NEVER):
            raise ValueError(f"'{kind}' non si può autorizzare")
        if KINDS[kind]["scope"] and not scope_ok(kind, scope, _sample(kind, scope)):
            raise ValueError("serve l'ambito: " + ("i destinatari ammessi" if KINDS[kind]["scope"] == "recipients"
                                                    else "i container ammessi"))
        expires = _now() + days * DAY_MS if days else None
        cur = await self.db.execute(
            "INSERT INTO autonomy_rules(user_id,kind,scope,max_per_day,expires,enabled,created,note) "
            "VALUES(?,?,?,?,?,1,?,?)", (uid, kind, json.dumps(scope, ensure_ascii=False),
                                        max(1, min(int(max_per_day), 50)), expires, _now(), note))
        await self.db.commit()
        return cur.lastrowid

    async def rules(self, uid: str) -> list[Rule]:
        cur = await self.db.execute("SELECT id,user_id,kind,scope,max_per_day,expires,enabled,created,note "
                                    "FROM autonomy_rules WHERE user_id=? ORDER BY id", (uid,))
        return [Rule(r[0], r[1], r[2], json.loads(r[3] or "{}"), r[4], r[5], bool(r[6]), r[7], r[8])
                for r in await cur.fetchall()]

    async def set_enabled(self, uid: str, rule_id: int, enabled: bool) -> bool:
        cur = await self.db.execute("UPDATE autonomy_rules SET enabled=? WHERE id=? AND user_id=?",
                                    (int(enabled), rule_id, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def revoke(self, uid: str, rule_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM autonomy_rules WHERE id=? AND user_id=?", (rule_id, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def check(self, uid: str, kind: str, facts: dict, from_trigger: bool = False) -> Rule | None:
        """L'autorizzazione che permette quest'azione adesso, oppure None (serve la conferma)."""
        if kind not in KINDS:
            return None
        now = _now()
        for r in await self.rules(uid):
            if not r.enabled or r.kind != kind or (r.expires and r.expires < now):
                continue
            if from_trigger and not r.scope.get("from_triggers"):
                continue
            if not scope_ok(kind, r.scope, facts):
                continue
            c = await self.db.execute("SELECT count(*) FROM autonomy_log WHERE user_id=? AND rule_id=? AND ts>? "
                                      "AND source='auto'", (uid, r.id, now - DAY_MS))
            if (await c.fetchone())[0] >= r.max_per_day:
                log.info("Autorizzazione %s di %s: limite di %d al giorno raggiunto", r.id, uid, r.max_per_day)
                continue
            return r
        return None

    # ---------------------------------------------------------------- registro
    async def record(self, uid: str, kind: str, title: str, summary: str, source: str, result: dict,
                     rule_id: int | None = None) -> int:
        undo = result.get("undo") if isinstance(result, dict) else None
        cur = await self.db.execute(
            "INSERT INTO autonomy_log(user_id,ts,kind,title,summary,source,rule_id,status,message,undo) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (uid, _now(), kind, title[:200], (summary or "")[:300], source, rule_id,
             str(result.get("status") or "done"), str(result.get("message") or "")[:300],
             json.dumps(undo, ensure_ascii=False) if undo else None))
        await self.db.commit()
        return cur.lastrowid

    async def history(self, uid: str, days: int = 30, limit: int = 100) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id,ts,kind,title,summary,source,rule_id,status,message,undo,undone FROM autonomy_log "
            "WHERE user_id=? AND ts>? ORDER BY id DESC LIMIT ?", (uid, _now() - days * DAY_MS, limit))
        out = []
        for r in await cur.fetchall():
            undo = json.loads(r[9]) if r[9] else None
            out.append({"id": r[0], "ts": r[1], "kind": r[2], "title": r[3], "summary": r[4], "source": r[5],
                        "ruleId": r[6], "status": r[7], "message": r[8],
                        "canUndo": bool(undo) and not r[10] and undo.get("type") in _UNDO, "undone": bool(r[10])})
        return out

    async def undo(self, uid: str, log_id: int) -> str:
        cur = await self.db.execute("SELECT undo, undone, title FROM autonomy_log WHERE id=? AND user_id=?",
                                    (log_id, uid))
        row = await cur.fetchone()
        if row is None:
            return "Azione non trovata nel registro."
        if row[1]:
            return "Questa azione è già stata annullata."
        if not row[0]:
            return f"«{row[2]}» non si può annullare in automatico."
        data = json.loads(row[0])
        fn = _UNDO.get(data.get("type", ""))
        if fn is None:
            return f"«{row[2]}» non si può annullare in automatico."
        msg = await fn(uid, data)
        await self.db.execute("UPDATE autonomy_log SET undone=1 WHERE id=?", (log_id,))
        await self.db.commit()
        return msg

    async def data(self, uid: str) -> dict:
        """Per l'app: autorizzazioni e registro."""
        rules = [{"id": r.id, "kind": r.kind, "label": KINDS.get(r.kind, {}).get("label", r.kind),
                  "description": r.describe(), "enabled": r.enabled, "maxPerDay": r.max_per_day,
                  "expires": r.expires, "fromTriggers": bool(r.scope.get("from_triggers"))}
                 for r in await self.rules(uid)]
        return {"rules": rules, "log": await self.history(uid)}


def _sample(kind: str, scope: dict) -> dict:
    """Fatti di prova che rientrano nell'ambito (per controllare che l'ambito ci sia)."""
    if KINDS[kind]["scope"] == "recipients":
        rec = _norm_list(scope.get("recipients"))
        return {"recipients": [r if not r.startswith("@") else "x" + r for r in rec[:1]]}
    if KINDS[kind]["scope"] == "containers":
        return {"container": (_norm_list(scope.get("containers")) or [""])[0]}
    return {}


# ============================================================================ tool per Alfred

from langchain_core.tools import tool  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

_autonomy: Autonomy | None = None


def configure(a: Autonomy | None) -> None:
    global _autonomy
    _autonomy = a


GRANT_WORDS = re.compile(r"\b(?:puoi|potrai|autorizz\w*|permess\w*|da sol[oa]|senza (?:chiedere|conferma)|"
                         r"in automatico|automaticamente|fallo tu|fai tu)\b", re.I)


class GrantInput(BaseModel):
    kind: str = Field(description="tipo di azione: " + ", ".join(f"{k} ({v['label']})" for k, v in KINDS.items()))
    recipients: list[str] | None = Field(default=None, description="per email.send: indirizzi o @dominio ammessi")
    containers: list[str] | None = Field(default=None, description="per server.restart: container ammessi")
    title_contains: list[str] | None = Field(default=None, description="facoltativo: solo se il titolo contiene")
    max_per_day: int = Field(default=5, ge=1, le=50)
    days: int | None = Field(default=None, ge=1, le=365, description="durata; vuoto = finché non la revochi")
    from_triggers: bool = Field(default=False, description="vale anche per le regole automatiche (quando… "
                                                           "allora…)? Solo se l'utente lo dice")


@tool(args_schema=GrantInput)
async def autonomy_grant(kind: str, recipients: list[str] | None = None, containers: list[str] | None = None,
                         title_contains: list[str] | None = None, max_per_day: int = 5, days: int | None = None,
                         from_triggers: bool = False) -> str:
    """Propone un'AUTORIZZAZIONE PERMANENTE: d'ora in poi Alfred fa da solo questo tipo di azione, entro i limiti.
    Solo se l'utente lo chiede esplicitamente ("puoi farlo da solo", "senza chiedermi"). L'utente la conferma
    con un tocco. Cancellazioni, pagamenti e prenotazioni non si possono autorizzare."""
    from . import assistant_tools as at
    from .tools import _turn
    t = _turn()
    if _autonomy is None:
        return "Autonomia non disponibile."
    if not GRANT_WORDS.search(t.user_text or ""):
        return ("NON proposta: l'utente non ha chiesto di far agire Alfred da solo. Chiedigli se vuole "
                "un'autorizzazione permanente e con quali limiti.")
    if kind not in KINDS:
        return (f"'{kind}' non si può autorizzare. Autorizzabili: " + ", ".join(KINDS) +
                ". Cancellazioni, pagamenti e prenotazioni chiedono sempre conferma.")
    scope = {k: v for k, v in (("recipients", recipients), ("containers", containers),
                               ("title_contains", title_contains)) if v}
    if from_triggers:
        scope["from_triggers"] = True
    if KINDS[kind]["scope"] and not scope_ok(kind, scope, _sample(kind, scope)):
        return ("Serve l'ambito: " + ("a quali indirizzi (o @dominio) può scrivere da solo?"
                                      if KINDS[kind]["scope"] == "recipients" else "quali container può riavviare?"))
    preview = Rule(0, t.user_id, kind, scope, max_per_day, None, True, 0, None).describe()
    uid = t.user_id
    a = _autonomy

    async def execute():
        rid = await a.grant(uid, kind, scope, max_per_day, days)
        return {"status": "done", "message": f"Autorizzazione n° {rid} attiva: {preview}"}

    details = [preview] + ([f"Durata: {days} giorni"] if days else ["Durata: finché non la revochi"]) + \
              ["Ogni azione finisce nel registro (Impostazioni → Autonomia), da lì puoi annullare o revocare."]
    return await at._propose("autonomy.grant", f"Autorizza Alfred a {KINDS[kind]['label']}", preview, execute,
                             details, agent="Alfred")


@tool
async def autonomy_status() -> str:
    """Le autorizzazioni permanenti dell'utente (cosa Alfred può fare da solo) e le ultime azioni del registro."""
    from .tools import _turn
    if _autonomy is None:
        return "Autonomia non disponibile."
    uid = _turn().user_id
    rules = await _autonomy.rules(uid)
    lines = ["Autorizzazioni:"] + ([f"- n° {r.id} {'(sospesa) ' if not r.enabled else ''}{r.describe()}"
                                   for r in rules] or ["- nessuna: ogni azione chiede conferma"])
    hist = await _autonomy.history(uid, 7, 15)
    if hist:
        lines.append("Registro (7 giorni):")
        src = {"auto": "da solo", "confermata": "con conferma", "regola": "da una regola"}
        for h in hist:
            lines.append(f"- #{h['id']} {time.strftime('%d/%m %H:%M', time.localtime(h['ts'] / 1000))} "
                         f"{h['title']} ({src.get(h['source'], h['source'])}, {h['status']})"
                         + (" · annullabile" if h["canUndo"] else "") + (" · annullata" if h["undone"] else ""))
    return "\n".join(lines)


class RevokeInput(BaseModel):
    rule_id: int


@tool(args_schema=RevokeInput)
async def autonomy_revoke(rule_id: int) -> str:
    """Revoca subito un'autorizzazione permanente (da quel momento l'azione torna a chiedere conferma)."""
    from .tools import _turn
    if _autonomy is None:
        return "Autonomia non disponibile."
    ok = await _autonomy.revoke(_turn().user_id, rule_id)
    return f"Autorizzazione n° {rule_id} revocata." if ok else "Autorizzazione non trovata."


class UndoInput(BaseModel):
    log_id: int = Field(description="numero dell'azione nel registro (#)")


@tool(args_schema=UndoInput)
async def autonomy_undo(log_id: int) -> str:
    """Annulla un'azione del registro, se si può (es. toglie l'evento creato in calendario)."""
    from .tools import _turn
    if _autonomy is None:
        return "Autonomia non disponibile."
    return await _autonomy.undo(_turn().user_id, log_id)


AUTONOMY_TOOLS = [autonomy_grant, autonomy_status, autonomy_revoke, autonomy_undo]
