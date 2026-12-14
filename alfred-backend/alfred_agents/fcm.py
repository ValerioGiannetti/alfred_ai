"""Notifiche push con Firebase Cloud Messaging (API HTTP v1), firmando il JWT dell'account di servizio da sé.

Configurazione: FIREBASE_SERVICE_ACCOUNT = percorso del JSON dell'account di servizio
(Console Firebase → Impostazioni progetto → Account di servizio → Genera nuova chiave privata).
Si inviano solo messaggi "data": li gestisce AlfredMessagingService nell'app (tipo `chat`, `reminder`…).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

log = logging.getLogger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class FcmSender:
    scope = FCM_SCOPE          # tts.py riusa l'account di servizio con l'ambito cloud-platform

    def __init__(self, service_account: dict[str, Any], http: httpx.AsyncClient | None = None):
        self.sa = service_account
        self.project_id = service_account["project_id"]
        self.http = http or httpx.AsyncClient(timeout=10)
        self._key = serialization.load_pem_private_key(service_account["private_key"].encode(), password=None)
        self._token: tuple[str, float] | None = None

    @classmethod
    def from_env(cls) -> "FcmSender | None":
        path = os.getenv("FIREBASE_SERVICE_ACCOUNT")
        if not path:
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return cls(json.load(f))
        except Exception:
            log.exception("FIREBASE_SERVICE_ACCOUNT non leggibile: notifiche push disattivate")
            return None

    def _jwt(self) -> str:
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {"iss": self.sa["client_email"], "scope": self.scope,
                  "aud": self.sa.get("token_uri", "https://oauth2.googleapis.com/token"), "iat": now, "exp": now + 3600}
        signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}".encode()
        sig = self._key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return f"{signing_input.decode()}.{_b64(sig)}"

    async def _access_token(self) -> str:
        if self._token and self._token[1] > time.time():
            return self._token[0]
        r = await self.http.post(self.sa.get("token_uri", "https://oauth2.googleapis.com/token"), data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": self._jwt()})
        r.raise_for_status()
        tok = r.json()
        self._token = (tok["access_token"], time.time() + int(tok.get("expires_in", 3600)) - 120)
        return tok["access_token"]

    async def send(self, device_token: str, data: dict[str, str], notify: bool = False) -> str:
        """Restituisce "ok", "unregistered" (token da cancellare) o "error".
        notify=True aggiunge la parte "notification": la mostra Android stesso anche se l'app è chiusa o
        il produttore del telefono (Xiaomi, Huawei, Samsung…) non la lascia partire in background.
        Ad app aperta arriva comunque a onMessageReceived. Toccandola si apre l'app su data["dest"]."""
        msg: dict = {"token": device_token, "data": {k: str(v) for k, v in data.items()},
                     "android": {"priority": "high", "ttl": "21600s"}}
        if notify and data.get("title"):
            msg["notification"] = {"title": data["title"], "body": data.get("body", "")}
            msg["android"]["notification"] = {"channel_id": "alfred_push", "color": "#F28C28",
                                              "tag": data.get("tag") or data["title"]}
        try:
            token = await self._access_token()
            r = await self.http.post(
                f"https://fcm.googleapis.com/v1/projects/{self.project_id}/messages:send",
                headers={"Authorization": f"Bearer {token}"}, json={"message": msg})
            if r.status_code == 200:
                return "ok"
            if r.status_code in (400, 404) and ("UNREGISTERED" in r.text or "not a valid FCM" in r.text):
                return "unregistered"
            log.warning("FCM %s: %s", r.status_code, r.text[:200])
            return "error"
        except Exception as e:
            log.warning("FCM non raggiungibile: %s", e)
            return "error"

    async def aclose(self) -> None:
        await self.http.aclose()


# ---------------------------------------------------------------------------- diagnosi
async def _diagnose(member: str, send: bool) -> int:
    """python -m alfred_agents.fcm famiglia1/valerio [--send]: controlla passo per passo perché la push non arriva."""
    from .config import Settings
    from .store import Store
    s = Settings()
    uid = member.replace("/", "_")
    path = os.getenv("FIREBASE_SERVICE_ACCOUNT")
    print(f"1. FIREBASE_SERVICE_ACCOUNT = {path or '(vuoto)'}")
    if not path:
        print("   ✗ Manca: Firebase console → Impostazioni progetto → Account di servizio → Genera nuova chiave privata,"
              " salvala in ./secrets/firebase.json e metti FIREBASE_SERVICE_ACCOUNT=/run/secrets/firebase.json")
        return 1
    if not os.path.exists(path):
        print(f"   ✗ Il file {path} non esiste nel container (controlla il volume ./secrets:/run/secrets)")
        return 1
    fcm = FcmSender.from_env()
    if fcm is None:
        print("   ✗ File non valido (deve essere il JSON dell'account di servizio, non google-services.json)")
        return 1
    print(f"   ✓ progetto Firebase: {fcm.project_id}")
    try:
        await fcm._access_token()
        print("   ✓ accesso a Google riuscito")
    except Exception as e:  # noqa: BLE001
        print(f"   ✗ accesso a Google fallito: {e}")
        return 1
    store = await Store(s.db_path).open()
    try:
        devices = await store.devices(uid)
        print(f"2. Telefoni registrati per {member}: {len(devices)}")
        if not devices:
            cur = await store.db.execute("SELECT user_id, count(*) FROM devices GROUP BY user_id")
            others = await cur.fetchall()
            if others:
                print("   Telefoni registrati per altri utenti: " + ", ".join(f"{u.replace('_', '/', 1)} ({n})"
                                                                         for u, n in others))
            print("   ✗ Nessuno. L'app deve essere compilata con app/google-services.json DELLO STESSO progetto "
                  f"({fcm.project_id}), aperta almeno una volta e collegata al server.")
            return 1
        for d in devices:
            print(f"   - {d.get('platform') or 'android'} · token …{d['token'][-12:]}")
        if not send:
            print("3. Per mandare una notifica di prova aggiungi --send")
            return 0
        for d in devices:
            res = await fcm.send(d["token"], {"type": "chat", "title": "Prova di Alfred", "dest": "chat",
                                              "body": "Se leggi questo, le notifiche funzionano."}, notify=True)
            print(f"3. Invio …{d['token'][-12:]}: {res}")
            if res == "unregistered":
                print("   ✗ Token non più valido (app reinstallata o progetto Firebase diverso): riapri l'app")
            elif res == "ok":
                print("   ✓ Inviata. Se non compare: permesso notifiche dell'app e risparmio energetico del telefono")
        return 0
    finally:
        await store.close()
        await fcm.aclose()


if __name__ == "__main__":
    import asyncio
    import sys
    if len(sys.argv) < 2:
        print("Uso: python -m alfred_agents.fcm famiglia/membro [--send]")
        raise SystemExit(2)
    raise SystemExit(asyncio.run(_diagnose(sys.argv[1], "--send" in sys.argv)))
