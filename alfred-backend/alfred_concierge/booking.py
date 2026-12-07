"""Prenotazioni con consenso esplicito.

Flusso (il server lo impone, l'app non può saltarlo):
  1. propose(): l'agent (da app, chat o voce) prepara una PROPOSTA con i dettagli e il fornitore scelto.
  2. L'app mostra la proposta e l'utente preme "Conferma" → confirm(proposal_id, owner, consent=True).
  3. Solo allora il fornitore esegue la prenotazione.
La proposta vale `proposal_ttl_s` secondi, una sola volta, solo per lo stesso utente (owner).

I fornitori sono intercambiabili: quando avrai accesso a un'API partner (es. TheFork, Booking.com Demand API)
aggiungi una classe con can_handle/quote/book e registrala prima di quelle generiche.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Protocol


@dataclass
class BookingRequest:
    date: str | None = None          # YYYY-MM-DD (ristoranti, esperienze)
    time: str | None = None          # HH:MM
    party_size: int = 2
    check_in: str | None = None      # hotel
    check_out: str | None = None
    notes: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None

    @classmethod
    def from_payload(cls, p: dict[str, Any]) -> "BookingRequest":
        return cls(
            date=p.get("date"), time=p.get("time"), party_size=int(p.get("partySize") or 2),
            check_in=p.get("checkIn"), check_out=p.get("checkOut"), notes=p.get("notes"),
            contact_name=p.get("contactName"), contact_phone=p.get("contactPhone"),
        )

    def summary_it(self, card_type: str) -> str:
        if card_type == "hotel" and self.check_in:
            return f"dal {self.check_in} al {self.check_out or '?'} · {self.party_size} ospiti"
        when = " alle ".join(x for x in [self.date, self.time] if x)
        return f"{when or 'data da definire'} · {self.party_size} persone"


@dataclass
class Quote:
    mode: str                        # "instant" | "request" | "handoff"
    summary: str                     # cosa verrà fatto, in italiano
    price_text: str | None = None
    cancellation: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class BookingResult:
    status: str                      # "confirmed" | "pending" | "handoff" | "failed" | "cancelled"
    message: str
    reference: str | None = None
    url: str | None = None


class BookingProvider(Protocol):
    name: str
    def can_handle(self, card: dict) -> bool: ...
    async def quote(self, card: dict, req: BookingRequest) -> Quote: ...
    async def book(self, card: dict, req: BookingRequest, quote: Quote) -> BookingResult: ...


class RequestQueueProvider:
    """Prenotazione "su richiesta": la registra e la passa a `on_request` (il tuo agent, un operatore,
    un'email al locale…). Lo stato resta "pending" finché non arriva la conferma del locale."""
    name = "request"

    def __init__(self, on_request: Callable[[dict, BookingRequest, str], Awaitable[None]] | None = None):
        self.on_request = on_request

    def can_handle(self, card: dict) -> bool:
        return self.on_request is not None and card.get("type") in ("restaurant", "hotel", "experience") and bool(card.get("phone"))

    async def quote(self, card, req):
        return Quote("request", f"Invio una richiesta di prenotazione a {card['title']} per {req.summary_it(card['type'])}. "
                                "Ti avviso quando il locale conferma.")

    async def book(self, card, req, quote):
        ref = "REQ-" + secrets.token_hex(4).upper()
        await self.on_request(card, req, ref)
        return BookingResult("pending", "Richiesta inviata: ti avviso appena il locale conferma.", reference=ref)


class HandoffProvider:
    """Ripiego universale: apre la pagina ufficiale (sito, biglietteria, scheda Maps) per completare lì."""
    name = "handoff"

    def can_handle(self, card: dict) -> bool:
        return bool(card.get("actionUrl") or card.get("_mapsUrl"))

    async def quote(self, card, req):
        where = "la biglietteria ufficiale" if card.get("type") == "event" else "la pagina ufficiale"
        return Quote("handoff", f"Apro {where} di {card['title']} per completare la prenotazione "
                                f"({req.summary_it(card['type'])}).")

    async def book(self, card, req, quote):
        return BookingResult("handoff", "Completa la prenotazione sulla pagina che si è aperta.",
                             url=card.get("actionUrl") or card.get("_mapsUrl"))


class ConsentError(Exception):
    """La conferma non è valida (scaduta, già usata, utente diverso, consenso assente)."""


@dataclass
class Proposal:
    id: str
    owner: str
    card: dict
    request: BookingRequest
    quote: Quote
    provider: str
    expires_at: float
    used: bool = False

    def to_payload(self) -> dict[str, Any]:
        return {
            "proposalId": self.id, "cardId": self.card.get("id"), "title": self.card.get("title"),
            "cardType": self.card.get("type"), "mode": self.quote.mode, "summary": self.quote.summary,
            "priceText": self.quote.price_text, "cancellation": self.quote.cancellation,
            "request": {k: v for k, v in asdict(self.request).items() if v is not None},
            "expiresAt": int(self.expires_at * 1000), "requiresConsent": True,
        }


class BookingManager:
    def __init__(self, providers: list[BookingProvider] | None = None, ttl_s: int = 600, clock: Callable[[], float] = time.time):
        self.providers = providers or [HandoffProvider()]
        self.ttl_s = ttl_s
        self.clock = clock
        self._proposals: dict[str, Proposal] = {}

    async def propose(self, card: dict, req: BookingRequest, owner: str) -> Proposal:
        self._gc()
        provider = next((p for p in self.providers if p.can_handle(card)), None)
        if provider is None:
            raise ValueError("Per questa proposta non c'è un modo per prenotare")
        quote = await provider.quote(card, req)
        prop = Proposal(secrets.token_urlsafe(16), owner, card, req, quote, provider.name, self.clock() + self.ttl_s)
        self._proposals[prop.id] = prop
        return prop

    async def confirm(self, proposal_id: str, owner: str, consent: bool) -> tuple[Proposal, BookingResult]:
        prop = self._proposals.get(proposal_id)
        if prop is None:
            raise ConsentError("Proposta inesistente o scaduta")
        if prop.owner != owner:
            raise ConsentError("Questa proposta appartiene a un altro utente")
        if prop.used:
            raise ConsentError("Proposta già usata")
        if self.clock() > prop.expires_at:
            self._proposals.pop(proposal_id, None)
            raise ConsentError("Proposta scaduta: chiedimi di nuovo")
        if consent is not True:
            raise ConsentError("Serve il tuo consenso esplicito per prenotare")
        prop.used = True  # prima di eseguire: una sola esecuzione anche con doppio tocco
        provider = next(p for p in self.providers if p.name == prop.provider)
        try:
            result = await provider.book(prop.card, prop.request, prop.quote)
        except Exception as e:  # il fornitore esterno può fallire
            result = BookingResult("failed", f"Prenotazione non riuscita: {e}")
        return prop, result

    def cancel(self, proposal_id: str, owner: str) -> bool:
        prop = self._proposals.get(proposal_id)
        if prop and prop.owner == owner and not prop.used:
            del self._proposals[proposal_id]
            return True
        return False

    def _gc(self) -> None:
        now = self.clock()
        for k in [k for k, p in self._proposals.items() if p.expires_at < now]:
            del self._proposals[k]
