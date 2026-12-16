"""Azioni che richiedono il consenso esplicito dell'utente (evento in calendario, email da inviare…).

Stesso schema delle prenotazioni del concierge:
  1. un agent PROPONE l'azione → l'app riceve `action.proposal` e mostra il riepilogo;
  2. l'utente tocca "Conferma" → l'app manda `action.confirm {proposalId, consent: true}`;
  3. il server esegue e risponde `action.result`.
Le proposte scadono (10 min), valgono una sola volta e solo per l'utente che le ha ricevute.
L'LLM non può mai eseguire direttamente: il codice che esegue sta qui, dietro la conferma.
"""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

Executor = Callable[[], Awaitable[dict[str, Any]]]   # → {"status","message","url"?}
Canceller = Callable[[], Awaitable[None]]


@dataclass
class PendingAction:
    id: str
    owner: str
    kind: str            # calendar.create | calendar.update | calendar.delete | email.send
    title: str
    summary: str
    details: list[str]
    execute: Executor
    on_cancel: Canceller | None
    expires_at: float
    agent: str | None = None
    done: bool = False
    # riferimento a ciò che la card decide (es. "lesson:12"): serve a non ricrearla due volte e a toglierla
    # quando la stessa cosa viene decisa altrove (Impostazioni)
    ref: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {"proposalId": self.id, "kind": self.kind, "title": self.title, "summary": self.summary,
                "details": self.details, "agent": self.agent, "expiresAt": int(self.expires_at * 1000),
                "requiresConsent": True}


class ConsentError(Exception):
    pass


@dataclass
class ActionManager:
    ttl_s: float = 600
    clock: Callable[[], float] = time.time
    _pending: dict[str, PendingAction] = field(default_factory=dict)

    def propose(self, owner: str, kind: str, title: str, summary: str, execute: Executor, *,
                details: list[str] | None = None, on_cancel: Canceller | None = None,
                agent: str | None = None, ttl_s: float | None = None, ref: str | None = None) -> PendingAction:
        self._gc()
        act = PendingAction(id="act_" + secrets.token_urlsafe(12), owner=owner, kind=kind, title=title,
                            summary=summary, details=details or [], execute=execute, on_cancel=on_cancel,
                            expires_at=self.clock() + (ttl_s or self.ttl_s), agent=agent, ref=ref)
        self._pending[act.id] = act
        return act

    def _take(self, action_id: str, owner: str) -> PendingAction:
        act = self._pending.get(action_id)
        if act is None or act.done:
            raise ConsentError("Proposta non trovata o già usata")
        if act.owner != owner:
            raise ConsentError("Questa proposta appartiene a un altro utente")
        if self.clock() > act.expires_at:
            self._pending.pop(action_id, None)
            raise ConsentError("Proposta scaduta: chiedi di nuovo ad Alfred")
        return act

    async def confirm(self, action_id: str, owner: str, consent: bool) -> tuple[PendingAction, dict[str, Any]]:
        if consent is not True:
            raise ConsentError("Serve il consenso esplicito")
        act = self._take(action_id, owner)
        act.done = True  # una sola esecuzione anche con conferme doppie
        self._pending.pop(action_id, None)
        try:
            result = await act.execute()
        except Exception as e:
            log.exception("Azione %s fallita", act.kind)
            result = {"status": "failed", "message": f"Non è andata a buon fine: {type(e).__name__}"}
        return act, result

    async def cancel(self, action_id: str, owner: str) -> PendingAction:
        act = self._take(action_id, owner)
        act.done = True
        self._pending.pop(action_id, None)
        if act.on_cancel:
            try:
                await act.on_cancel()
            except Exception:
                log.exception("Annullamento %s: pulizia fallita", act.kind)
        return act

    def open_for(self, owner: str) -> list[PendingAction]:
        """Card ancora da decidere e non scadute di un utente: si rimandano quando l'app si collega (riaperta da
        una notifica, o dopo che Android l'ha chiusa e la card in memoria è andata persa)."""
        self._gc()
        return sorted((a for a in self._pending.values() if a.owner == owner and not a.done),
                      key=lambda a: a.expires_at)

    def drop_ref(self, owner: str, ref: str) -> list[str]:
        """Toglie le card aperte di quel riferimento (deciso altrove). Ritorna gli id tolti."""
        gone = [k for k, a in self._pending.items() if a.owner == owner and a.ref == ref]
        for k in gone:
            self._pending.pop(k, None)
        return gone

    def _gc(self) -> None:
        now = self.clock()
        for k in [k for k, a in self._pending.items() if now > a.expires_at]:
            self._pending.pop(k, None)
