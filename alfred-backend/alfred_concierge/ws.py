"""Integrazione WebSocket del concierge.

  concierge.request         {type?, city?, query?}                  → concierge.cards
  concierge.book            {cardId, date?, time?, partySize, …}    → concierge.booking.proposal
  concierge.book.confirm    {proposalId, consent: true}             → concierge.booking.result
  concierge.book.cancel     {proposalId}                            → concierge.booking.result (cancelled)

`owner` identifica l'utente/connessione (es. l'id utente autenticato dal token): una proposta può
essere confermata solo dallo stesso owner che l'ha ricevuta.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from .booking import BookingManager, BookingRequest, ConsentError
from .service import ConciergeService

log = logging.getLogger(__name__)


def _env(type_: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_, "id": str(uuid.uuid4()), "ts": int(time.time() * 1000), "payload": payload}


def _err(message: str, code: str) -> dict[str, Any]:
    return _env("error", {"message": message, "code": code, "domain": "concierge"})


class ConciergeHandler:
    def __init__(self, service: ConciergeService, bookings: BookingManager):
        self.service = service
        self.bookings = bookings

    async def handle(self, msg: dict[str, Any], owner: str) -> dict[str, Any] | None:
        t, p = msg.get("type"), msg.get("payload") or {}
        try:
            if t == "concierge.request":
                center = None
                try:
                    if p.get("lat") is not None and p.get("lng") is not None:
                        lat, lng = float(p["lat"]), float(p["lng"])
                        if -90 <= lat <= 90 and -180 <= lng <= 180:
                            center = (lat, lng)
                except (TypeError, ValueError):
                    center = None
                res = await self.service.search(p.get("type"), p.get("city"), p.get("query"), center=center)
                return _env("concierge.cards", res)
            if t == "concierge.book":
                return await self._book(p, owner)
            if t == "concierge.book.confirm":
                prop, result = await self.bookings.confirm(p.get("proposalId", ""), owner, p.get("consent") is True)
                log.info("Prenotazione %s (%s): %s", prop.card.get("title"), prop.provider, result.status)
                return _env("concierge.booking.result", {"proposalId": prop.id, "cardId": prop.card.get("id"),
                                                         **{k: v for k, v in result.__dict__.items() if v is not None}})
            if t == "concierge.book.cancel":
                ok = self.bookings.cancel(p.get("proposalId", ""), owner)
                return _env("concierge.booking.result", {"proposalId": p.get("proposalId"),
                                                         "status": "cancelled" if ok else "failed",
                                                         "message": "Proposta annullata" if ok else "Niente da annullare"})
        except ConsentError as e:
            return _err(str(e), "consent")
        except ValueError as e:
            return _err(str(e), "bad_request")
        except Exception:
            log.exception("Errore concierge")
            return _err("Il concierge non è disponibile in questo momento", "internal")
        return None

    async def _book(self, p: dict, owner: str) -> dict:
        card = self.service.card(p.get("cardId", ""))
        if card is None:
            raise ValueError("Proposta non più disponibile: aggiorna il concierge e riprova")
        req = BookingRequest.from_payload(p)
        if card.get("type") == "hotel" and not (req.check_in and req.check_out):
            raise ValueError("Per un hotel servono le date di arrivo e partenza")
        if card.get("type") in ("restaurant", "experience") and not req.date:
            raise ValueError("Indica il giorno della prenotazione")
        prop = await self.bookings.propose(card, req, owner)
        return _env("concierge.booking.proposal", prop.to_payload())

    async def propose_from_agent(self, card_id: str, request: dict, owner: str) -> dict:
        """Per il tuo agent di chat/voce: prepara la proposta da inviare all'app.
        L'esecuzione richiede comunque la conferma con un tocco nell'app."""
        return await self._book({"cardId": card_id, **request}, owner)
