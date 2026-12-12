"""Quali email contano davvero, e cosa c'è negli allegati che contano.

Gmail da solo non basta: un preventivo di un'azienda finisce spesso in "Promozioni" o senza l'etichetta
"Importante", e l'allegato con i numeri non lo legge nessuno. Qui:

- `score()` dà un punteggio a ogni email con segnali semplici e spiegabili (motivi in italiano):
  parole chiave nell'oggetto, nell'anteprima e nel nome dell'allegato (preventivo, fattura, contratto,
  scadenza…), un allegato da documento (PDF, Word, Excel), un mittente che leggi sempre (mail_habits),
  l'etichetta Importante di Gmail; in meno: newsletter e mittenti che ignori sempre.
- `digest()` legge l'email intera e, se è importante, il TESTO del primo allegato utile (prime pagine),
  da passare al briefing e all'agente Comunicazioni come contenuto di terzi.
- Gli allegati sensibili (sanitari, documenti d'identità, buste paga, estratti conto) non si leggono mai da
  soli: si segnalano soltanto. L'utente può sempre chiederne la lettura esplicitamente.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

IMPORTANT = 3          # da qui in su l'email è "importante"
ALERT = 5              # da qui in su merita un avviso subito (push)
DOC_EXT = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".odt", ".ods")

CATEGORIES: list[tuple[str, re.Pattern]] = [
    ("preventivo", re.compile(r"\b(?:preventiv\w*|offert[ae]\b(?! special)|quotazion\w*|quote\b|stima dei costi|"
                              r"proposta (?:economica|commerciale))", re.I)),
    ("pagamento", re.compile(r"\b(?:fattur\w*|ricevut\w*|bollett\w*|pagament\w*|bonific\w*|sollecit\w*|"
                             r"insolut\w*|addebit\w*|rata\b|rate\b|invoice)", re.I)),
    ("contratto", re.compile(r"\b(?:contratt\w*|da firmare|firma(?:re)? (?:il|la|digitale)|accordo|ordine n|"
                             r"conferma d'ordine|disdetta|rinnovo)", re.I)),
    ("scadenza", re.compile(r"\b(?:scadenz\w*|scade\b|entro (?:il|domani|oggi|venerd|luned|marted|mercoled|gioved|"
                            r"sabato|domenica|\d)|urgente|ultimo giorno|termine ultimo)", re.I)),
    ("appuntamento", re.compile(r"\b(?:appuntament\w*|colloqui\w*|convocazion\w*|riunione|sopralluogo)", re.I)),
]
SENSITIVE = re.compile(r"(?:referto|analisi del sangue|esami? (?:clinic|del sangue|medic)|cartella clinica|"
                       r"certificato medico|ricetta medica|diagnos|carta d.?identit|passaporto|patente|"
                       r"codice fiscale|tessera sanitaria|busta paga|cedolino|estratto conto|\biban\b|cud\b|"
                       r"certificazione unica|730\b)", re.I)


@dataclass
class Triage:
    score: int
    reasons: list[str] = field(default_factory=list)
    category: str | None = None

    @property
    def important(self) -> bool:
        return self.score >= IMPORTANT

    def tag(self) -> str:
        if not self.important:
            return ""
        return f"[importante: {self.category or ', '.join(self.reasons[:2])}]"


def score(msg: dict, attachments: list[dict] | None = None, habit: str = "normale",
          has_attachment: bool | None = None, newsletter: bool = False) -> Triage:
    """`msg`: {subject, snippet, important}; `attachments`: [{filename, mime}] se noti."""
    subject = str(msg.get("subject") or "")
    snippet = str(msg.get("snippet") or "")
    # nei nomi dei file "_" "-" "." separano le parole (Offerta_economica.pdf)
    names = re.sub(r"[_.\-]+", " ", " ".join(str(a.get("filename") or "") for a in attachments or []))
    docs = [a for a in attachments or [] if str(a.get("filename") or "").lower().endswith(DOC_EXT)
            or "pdf" in str(a.get("mime") or "") or "officedocument" in str(a.get("mime") or "")]
    t = Triage(0)
    for cat, rx in CATEGORIES:
        if rx.search(subject) or rx.search(names):
            t.score += 3
            t.reasons.append(cat)
            t.category = t.category or cat
        elif rx.search(snippet):
            t.score += 1
            t.reasons.append(f"{cat} nel testo")
            t.category = t.category or cat
    if docs:
        t.score += 2
        t.reasons.append("allegato " + docs[0]["filename"])
    elif has_attachment:
        t.score += 1
        t.reasons.append("con allegato")
    if habit == "importante":
        t.score += 3
        t.reasons.append("mittente che leggi sempre")
    if msg.get("important"):
        t.score += 1
        t.reasons.append("segnata importante da Gmail")
    if newsletter:
        t.score -= 3
    if habit == "ignorato":
        t.score -= 5
    return t


def sensitive(*texts: str) -> bool:
    return any(SENSITIVE.search(x or "") for x in texts)


async def digest(gmail, uid: str, message_id: str, habit: str = "normale", max_chars: int = 2500) -> dict:
    """Email intera + punteggio; se è importante, il testo del primo allegato da documento (non sensibile)."""
    from .attachments import AttachmentError, extract_text
    m = await gmail.read(uid, message_id)
    atts = m.get("attachments") or []
    tri = score(m, atts, habit)
    out = {"id": message_id, "from": m.get("from", ""), "subject": m.get("subject", ""), "date": m.get("date", ""),
           "snippet": (m.get("body") or m.get("snippet") or "")[:400], "triage": tri, "attachments": atts,
           "attachment_text": None, "attachment_name": None, "attachment_note": None}
    if not tri.important:
        return out
    for a in atts:
        name = str(a.get("filename") or "")
        if not name.lower().endswith(DOC_EXT) and "pdf" not in str(a.get("mime") or ""):
            continue
        if sensitive(name, m.get("subject", "")):
            out["attachment_note"] = f"{name}: documento personale o sanitario, non letto (lo leggo se me lo chiede)"
            break
        try:
            meta, data = await gmail.attachment(uid, message_id, int(a["index"]))
            text, info = extract_text(meta["filename"], meta["mime"], data, "1-3")
        except AttachmentError as e:
            out["attachment_note"] = f"{name}: {e}"
            continue
        except Exception as e:  # noqa: BLE001
            log.warning("Allegato %s non letto: %s", name, type(e).__name__)
            out["attachment_note"] = f"{name}: non scaricabile"
            continue
        out["attachment_name"], out["attachment_text"] = name, text[:max_chars]
        out["attachment_info"] = info
        break
    return out
