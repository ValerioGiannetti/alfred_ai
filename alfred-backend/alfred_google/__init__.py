"""Integrazione Google per Alfred: accesso OAuth per utente, Google Calendar e Gmail (REST, senza SDK)."""
from .oauth import DRIVE_SCOPE, GoogleAuth, GoogleConfig, GoogleNotConnected, SCOPES
from .calendar import Calendar
from .gmail import Gmail
from .drive import Drive


class GoogleService:
    def __init__(self, auth: GoogleAuth):
        self.auth = auth
        self.calendar = Calendar(auth)
        self.gmail = Gmail(auth)
        self.drive = Drive(auth)

    @property
    def enabled(self) -> bool:
        return self.auth.cfg.enabled


__all__ = ["DRIVE_SCOPE", "Drive", "GoogleAuth", "GoogleConfig", "GoogleNotConnected", "GoogleService", "Calendar", "Gmail", "SCOPES"]
