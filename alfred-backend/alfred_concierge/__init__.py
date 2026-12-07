"""Concierge di Alfred: hotel, ristoranti, eventi ed esperienze in qualunque città, con prenotazione su consenso."""
from .booking import (BookingManager, BookingRequest, BookingResult, ConsentError, HandoffProvider, Quote,
                      RequestQueueProvider)
from .config import ConciergeConfig
from .service import ConciergeService
from .web_events import make_extractor
from .ws import ConciergeHandler

__all__ = ["BookingManager", "BookingRequest", "BookingResult", "ConciergeConfig", "ConciergeHandler",
           "ConciergeService", "ConsentError", "HandoffProvider", "Quote", "RequestQueueProvider", "make_extractor"]
