"""Autenticazione: il token Bearer dell'app identifica l'utente (familyId/memberId).

Nel .env si salva solo l'hash SHA-256 del token, non il token:
    ALFRED_USERS=3f2a…c9=famiglia1/marco,77be…01=famiglia1/giulia

Nuovo utente:
    python -m alfred_agents.auth new famiglia1 marco
stampa il token da incollare nell'app (Impostazioni → Server) e la riga per il .env.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    family_id: str
    member_id: str

    @property
    def id(self) -> str:
        return f"{self.family_id}_{self.member_id}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Authenticator:
    def __init__(self, users_spec: str, dev_no_auth: bool = False):
        self.dev_no_auth = dev_no_auth
        self._users: dict[str, User] = {}
        for entry in filter(None, (e.strip() for e in users_spec.split(","))):
            h, _, who = entry.partition("=")
            fam, _, mem = who.partition("/")
            if len(h) != 64 or not fam or not mem:
                raise ValueError(f"Voce ALFRED_USERS non valida: {entry!r} (atteso sha256=famiglia/membro)")
            if "_" in fam:  # l'id utente è "famiglia_membro": la famiglia deve restare riconoscibile
                raise ValueError(f"familyId senza trattino basso: {fam!r} (usa per esempio {fam.replace('_', '-')!r})")
            self._users[h.lower()] = User(fam, mem)

    @property
    def configured(self) -> bool:
        return bool(self._users)

    def authenticate(self, authorization: str | None) -> User | None:
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if token:
            h = token_hash(token)
            for known, user in self._users.items():  # confronto a tempo costante
                if hmac.compare_digest(known, h):
                    return user
            return None
        return User("dev", "dev") if self.dev_no_auth else None


def _main(argv: list[str]) -> None:
    if len(argv) == 2 and argv[1] == "secret":
        from cryptography.fernet import Fernet
        print(f"ALFRED_SECRET_KEY={Fernet.generate_key().decode()}")
        print("(conservala: se cambia, gli account Google collegati vanno ricollegati)")
        return
    if len(argv) != 4 or argv[1] != "new":
        print("Uso: python -m alfred_agents.auth new <familyId> <memberId>\n"
              "     python -m alfred_agents.auth secret      (chiave per cifrare i token Google)")
        raise SystemExit(2)
    if "_" in argv[2]:
        print("Il familyId non può contenere '_' (usa per esempio '-')")
        raise SystemExit(2)
    token = secrets.token_urlsafe(32)
    print(f"Token per l'app (Impostazioni → Server → Token):\n  {token}\n")
    print(f"Aggiungi a ALFRED_USERS nel .env:\n  {token_hash(token)}={argv[2]}/{argv[3]}")


if __name__ == "__main__":
    _main(sys.argv)
