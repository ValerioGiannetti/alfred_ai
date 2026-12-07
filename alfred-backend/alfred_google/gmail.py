"""Gmail v1: ricerca, lettura, bozze e invio di bozze."""
from __future__ import annotations

import asyncio
import base64
import html
import re
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_BODY = 6000


def _b64d(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _headers(payload: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in payload.get("headers", [])}


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def extract_body(payload: dict) -> str:
    """Testo del messaggio: preferisce text/plain, altrimenti converte l'HTML."""
    plain, rich = [], []

    def walk(p: dict) -> None:
        mime = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(_b64d(data))
        elif data and mime == "text/html":
            rich.append(_b64d(data))
        for part in p.get("parts") or []:
            if not (part.get("filename")):  # salta gli allegati
                walk(part)
    walk(payload)
    text = "\n".join(plain).strip() or html_to_text("\n".join(rich))
    return text[:MAX_BODY] + ("\n[…testo troncato]" if len(text) > MAX_BODY else "")


def list_attachments(payload: dict) -> list[dict[str, Any]]:
    """Allegati di un messaggio: indice, nome, tipo, dimensione, id per scaricarli (in ordine di apparizione)."""
    out: list[dict[str, Any]] = []

    def walk(p: dict) -> None:
        body = p.get("body") or {}
        if p.get("filename") and (body.get("attachmentId") or body.get("data")):
            out.append({"index": len(out) + 1, "filename": p["filename"], "mime": p.get("mimeType", ""),
                        "size": body.get("size", 0), "attachment_id": body.get("attachmentId"),
                        "inline_data": body.get("data")})
        for part in p.get("parts") or []:
            walk(part)
    walk(payload)
    return out


def compact_message(msg: dict) -> dict[str, Any]:
    h = _headers(msg.get("payload") or {})
    labels = msg.get("labelIds") or []
    name, addr = parseaddr(h.get("from", ""))
    return {"id": msg.get("id"), "thread_id": msg.get("threadId"), "from": f"{name} <{addr}>" if name else addr,
            "subject": h.get("subject", "(senza oggetto)"), "date": h.get("date", ""),
            "snippet": html.unescape(msg.get("snippet", ""))[:240], "unread": "UNREAD" in labels,
            "important": "IMPORTANT" in labels}


def build_raw(to: str, subject: str, body: str, *, in_reply_to: str | None = None,
              references: str | None = None, cc: str | None = None) -> str:
    m = EmailMessage()
    m["To"] = to
    if cc:
        m["Cc"] = cc
    m["Subject"] = subject
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = f"{references} {in_reply_to}".strip() if references else in_reply_to
    m.set_content(body)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


class Gmail:
    def __init__(self, auth):
        self.auth = auth

    async def search(self, user_id: str, query: str, max_results: int = 10) -> list[dict]:
        r = await self.auth.request(user_id, "GET", f"{BASE}/messages", params={"q": query, "maxResults": max_results})
        ids = [m["id"] for m in r.json().get("messages", [])]
        sem = asyncio.Semaphore(5)

        async def meta(mid: str) -> dict:
            async with sem:
                rr = await self.auth.request(user_id, "GET", f"{BASE}/messages/{mid}", params=[
                    ("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"),
                    ("metadataHeaders", "Date")])
                return compact_message(rr.json())
        return list(await asyncio.gather(*(meta(i) for i in ids)))

    async def read(self, user_id: str, message_id: str) -> dict:
        msg = (await self.auth.request(user_id, "GET", f"{BASE}/messages/{message_id}",
                                       params={"format": "full"})).json()
        out = compact_message(msg)
        h = _headers(msg.get("payload") or {})
        out.update({"to": h.get("to", ""), "cc": h.get("cc", ""), "message_id_header": h.get("message-id"),
                    "references": h.get("references"), "body": extract_body(msg.get("payload") or {}),
                    "attachments": list_attachments(msg.get("payload") or {})})
        return out

    async def attachment(self, user_id: str, message_id: str, index: int) -> tuple[dict, bytes]:
        """(metadati, contenuto) dell'allegato numero `index` (da 1) di un messaggio."""
        msg = (await self.auth.request(user_id, "GET", f"{BASE}/messages/{message_id}",
                                       params={"format": "full"})).json()
        atts = list_attachments(msg.get("payload") or {})
        if not 1 <= index <= len(atts):
            raise LookupError("allegato non trovato")
        a = atts[index - 1]
        data = a.get("inline_data")
        if not data:
            data = (await self.auth.request(
                user_id, "GET", f"{BASE}/messages/{message_id}/attachments/{a['attachment_id']}")).json().get("data", "")
        return a, base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))

    async def create_draft(self, user_id: str, to: str, subject: str, body: str, *, cc: str | None = None,
                           reply_to: dict | None = None) -> dict:
        raw = build_raw(to, subject, body, cc=cc,
                        in_reply_to=(reply_to or {}).get("message_id_header"),
                        references=(reply_to or {}).get("references"))
        message: dict[str, Any] = {"raw": raw}
        if reply_to and reply_to.get("thread_id"):
            message["threadId"] = reply_to["thread_id"]
        return (await self.auth.request(user_id, "POST", f"{BASE}/drafts", json={"message": message})).json()

    async def send_draft(self, user_id: str, draft_id: str) -> dict:
        return (await self.auth.request(user_id, "POST", f"{BASE}/drafts/send", json={"id": draft_id})).json()
