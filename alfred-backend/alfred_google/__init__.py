"""Integrazione Google per Alfred: accesso OAuth per utente, Google Calendar e Gmail (REST, senza SDK)."""
from .oauth import GoogleAuth, GoogleConfig, GoogleNotConnected, SCOPES
from .calendar import Calendar
from .gmail import Gmail


class GoogleService:
    def __init__(self, auth: GoogleAuth):
        self.auth = auth
        self.calendar = Calendar(auth)
        self.gmail = Gmail(auth)

    @property
    def enabled(self) -> bool:
        return self.auth.cfg.enabled


__all__ = ["GoogleAuth", "GoogleConfig", "GoogleNotConnected", "GoogleService", "Calendar", "Gmail", "SCOPES"]
