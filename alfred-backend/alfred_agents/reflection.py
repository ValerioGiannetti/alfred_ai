"""Riflessione: due volte al giorno Alfred guarda il quadro intero e si chiede se c'è qualcosa da proporre.

Le regole del motore proattivo e del Consigliere vedono solo le situazioni scritte nel codice. La riflessione
dà al modello lo stesso quadro della giornata (agenda, meteo, programmi, casa, viaggi, studio, server, salute se
attivata, progetti), gli obiettivi aperti, le proposte già fatte oggi e quelle che l'utente non vuole, e chiede:
c'è UNA cosa che il signore dovrebbe sapere o che posso fare adesso? Al massimo una proposta, oppure niente.

- Quando: nelle finestre SLOTS (mattina 8:40-9:40, pomeriggio 17:20-18:20), una volta per finestra al giorno, e
  solo se il motore può mandare una proposta in quel momento (stessi limiti: 2 al giorno, 3 ore tra l'una e l'altra).
- Cosa NON vede: il contenuto delle email e i documenti personali (come il quadro della giornata).
- Cosa esce: una proposta come le altre (testo, pulsante «sì» con la richiesta già scritta per l'esperto giusto,
  «no grazie»). Regola "riflessione": due «no grazie» di fila → in pausa per 30 giorni, come le altre.
- Controlli: esperto esistente, testo breve con una domanda, richiesta non vuota; altrimenti niente proposta.
- Costo: una chiamata al modello per finestra (due al giorno per persona).
Spiegazione completa in docs/INIZIATIVA.md.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

SLOTS = (("mattino", 8 * 60 + 40, 9 * 60 + 40), ("pomeriggio", 17 * 60 + 20, 18 * 60 + 20))
RULE = "riflessione"

INSTRUCTION = """Sei Alfred, il maggiordomo della famiglia, e stai riflettendo DA SOLO sulla giornata del signore
(nessuno ti ha chiesto niente). Qui sotto c'è il quadro di oggi e di domani, gli obiettivi che stai seguendo e le
proposte già fatte o non gradite.

Chiediti: c'è UNA cosa concreta, utile ADESSO, che il signore dovrebbe sapere o che potresti fare per lui, e che
non è già stata proposta oggi? Collega i dati tra loro (meteo e impegni, agenda e programmi, viaggi e casa,
scadenze e obiettivi). Niente consigli generici ("bevi acqua", "riposati"), niente cose già proposte, niente che
riguardi le regole in pausa. Se non c'è niente di davvero utile, non proporre niente: è la risposta giusta il più
delle volte.

Rispondi SOLO con un oggetto JSON:
{"proponi": true|false,
 "titolo": "titolo della notifica, max 40 caratteri",
 "messaggio": "1-2 frasi con i dati veri, tono di Alfred, che finiscono con una domanda (max 240 caratteri)",
 "richiesta": "la richiesta completa da mandare all'esperto se il signore risponde sì, in prima persona",
 "pulsante": "testo del pulsante, max 24 caratteri",
 "esperto": "nome dell'esperto che fa la richiesta (o alfred)"}"""


def slot_now(minute_of_day: int) -> str | None:
    return next((name for name, a, b in SLOTS if a <= minute_of_day <= b), None)


def parse(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


def valid(d: dict | None, experts: set[str]) -> dict | None:
    """La proposta del modello, se è una proposta vera e ben fatta; altrimenti None."""
    if not d or d.get("proponi") is not True:
        return None
    msg, req = str(d.get("messaggio") or "").strip(), str(d.get("richiesta") or "").strip()
    exp = str(d.get("esperto") or "alfred").strip().lower()
    if not msg or "?" not in msg or len(msg) > 320 or len(req) < 10:
        return None
    if exp not in experts and exp != "alfred":
        return None
    return {"title": str(d.get("titolo") or "Un'idea di Alfred").strip()[:48], "text": msg, "accept": req[:600],
            "label": str(d.get("pulsante") or "Sì, grazie").strip()[:28], "expert": exp}


async def context(engine, uid: str, now: datetime, tz: str, st: dict) -> str:
    """Quello che il modello vede: quadro della giornata, obiettivi, proposte di oggi e regole in pausa."""
    svc = engine.svc
    parts = []
    if getattr(svc, "overview", None) is not None:
        from .overview import overview_text
        parts.append("QUADRO DELLA GIORNATA\n" + overview_text(await svc.overview.get(uid, tz, now)))
    goals = getattr(svc, "goals", None)
    if goals is not None:
        from .goals import goal_brief
        gs = await goals.list(uid, include_closed=False)
        if gs:
            parts.append("OBIETTIVI CHE STAI SEGUENDO\n" + "\n".join(goal_brief(g, ZoneInfo(tz)) for g in gs))
    since = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    sent = await svc.store.events(uid, "proactive.sent", since)
    if sent:
        parts.append("PROPOSTE GIÀ FATTE OGGI: " + ", ".join(sorted({e["rule"] for e in sent})))
    if st.get("muted"):
        parts.append("REGOLE IN PAUSA (il signore non le vuole): " + ", ".join(sorted(st["muted"])))
    parts.append(f"ORA: {now:%A %d/%m %H:%M}")
    return "\n\n".join(parts)


async def reflect(engine, uid: str, now: datetime, tz: str, st: dict):
    """Una proposta della riflessione (Suggestion) o None. Una sola chiamata per finestra al giorno."""
    from .proactive import Suggestion
    slot = slot_now(now.hour * 60 + now.minute)
    if slot is None or RULE in st.get("muted", {}):
        return None
    done = dict(st.get("reflected") or {})
    today = now.date().isoformat()
    if done.get(slot) == today:
        return None
    done[slot] = today
    st["reflected"] = done
    await engine.svc.store.update_settings(uid, {"proactive_state": st})      # una volta sola, anche se fallisce
    data = await context(engine, uid, now, tz, st)
    text = await engine.svc.brain.compose("alfred", INSTRUCTION, data)
    d = valid(parse(text), set(engine.svc.registry.experts))
    log.info("Riflessione %s per %s: %s", slot, uid, "proposta" if d else "niente da proporre")
    if d is None:
        return None
    return Suggestion(RULE, f"{RULE}:{today}:{slot}", d["title"], d["text"], d["accept"], d["label"],
                      engine.svc.registry.label(d["expert"]) if d["expert"] != "alfred" else "Alfred")
