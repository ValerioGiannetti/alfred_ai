"""Il Consigliere: un consiglio che incrocia i domini, quando serve davvero.

I segnali li trova il codice (`overview.signals`: pioggia e corsa, impegno sopra l'allenamento, giornata piena,
pioggia domani su un impegno fuori, pagamento in scadenza). Qui si sceglie quali valgono adesso (ogni tipo ha la
sua finestra oraria) e si trasformano in proposte del motore proattivo: stessi limiti (2 al giorno, 3 ore tra
l'una e l'altra, niente di notte), stesso pulsante "sì" con la richiesta già scritta, stessa pausa di 30 giorni
dopo due "no grazie" allo stesso tipo di consiglio.

Il modello interviene solo quando la proposta parte davvero, per scriverla con il tono di Alfred citando i dati.
Se la chiamata fallisce o esagera, resta il testo scritto in codice.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from .overview import Signal

log = logging.getLogger(__name__)

# I tipi già coperti dalle regole del motore proattivo (dispensa, viaggio, ripasso) restano a loro.


@dataclass
class Advice:
    window: tuple[int, int]                      # minuti dal mezzanotte: quando ha senso proporlo
    agent: str
    title: str
    text: Callable[[Signal], str]                # testo di riserva, scritto in codice
    accept: Callable[[Signal], str]              # richiesta all'esperto se si risponde sì
    accept_label: str


ADVICE: dict[str, Advice] = {
    "rain-training": Advice(
        (8 * 60 + 30, 16 * 60), "personal_trainer", "Pioggia e allenamento",
        lambda s: f"Oggi piove al {s.meta['rain']}% e avevi «{s.meta['title']}» all'aperto. "
                  "Vuoi un'alternativa al chiuso per oggi?",
        lambda s: f"Oggi piove e avevo in programma «{s.meta['title']}» all'aperto: proponimi un'alternativa al "
                  "chiuso di durata e intensità simili, solo per oggi. Non cambiare il programma.",
        "Sì, alternativa al chiuso"),
    "clash-training": Advice(
        (8 * 60 + 30, 17 * 60), "personal_trainer", "Allenamento e agenda si sovrappongono",
        lambda s: f"L'allenamento delle {s.meta['time']} si sovrappone a «{s.meta['event']}». "
                  "Lo sposto a un orario libero?",
        lambda s: f"Oggi l'allenamento «{s.meta['title']}» delle {s.meta['time']} si sovrappone a "
                  f"«{s.meta['event']}» in agenda: proponimi un orario libero oggi o domani.",
        "Sì, spostalo"),
    "busy-training": Advice(
        (8 * 60 + 30, 13 * 60), "personal_trainer", "Giornata piena",
        lambda s: f"Oggi hai circa {s.meta['hours']} ore di impegni. Ti preparo una versione da 25 minuti "
                  "dell'allenamento?",
        lambda s: "Oggi ho la giornata piena: preparami una versione da 25 minuti dell'allenamento di oggi. "
                  "Non cambiare il programma.",
        "Sì, versione breve"),
    "rain-tomorrow": Advice(
        (18 * 60, 21 * 60 + 30), "agenda", "Domani piove",
        lambda s: f"Domani pioggia al {s.meta['rain']}% e alle {s.meta['time']} hai «{s.meta['event']}» a "
                  f"{s.meta['where']}. Vuoi che controlli se conviene partire prima?",
        lambda s: f"Domani alle {s.meta['time']} ho «{s.meta['event']}» a {s.meta['where']} e danno pioggia: "
                  "guarda l'agenda di domani e dimmi se ho margine per partire con anticipo.",
        "Sì, controlla"),
    "sleep-training": Advice(
        (8 * 60 + 30, 14 * 60), "personal_trainer", "Notte corta",
        lambda s: f"Stanotte hai dormito {s.meta['sleep']}. Vuoi una versione più leggera di «{s.meta['title']}»?",
        lambda s: f"Stanotte ho dormito solo {s.meta['sleep']}: proponimi una versione più leggera "
                  f"dell'allenamento di oggi («{s.meta['title']}»), solo per oggi. Non cambiare il programma.",
        "Sì, più leggera"),
    "low-steps": Advice(
        (17 * 60, 19 * 60 + 30), "alfred", "Giornata ferma",
        lambda s: f"Oggi {s.meta['steps']} passi, di solito sono {s.meta['avg']}. Venti minuti di passeggiata "
                  "prima di cena?",
        lambda s: "Oggi ho camminato poco: dimmi che tempo fa adesso e se ho mezz'ora libera per una passeggiata.",
        "Sì, quando?"),
    "pay": Advice(
        (9 * 60, 13 * 60), "finanze", "Pagamento in scadenza",
        lambda s: f"«{s.meta['title']}» scade il {s.meta['due'][8:]}/{s.meta['due'][5:7]}. Vuoi i dettagli?",
        lambda s: f"Dammi i dettagli del pagamento «{s.meta['title']}» in scadenza il {s.meta['due']}.",
        "Sì, dettagli"),
}

INSTRUCTION = (
    "Scrivi il consiglio che Alfred manda di sua iniziativa, in 1-2 frasi (massimo 240 caratteri): cita i dati "
    "veri qui sotto (numeri, orari, nomi), niente saluti, niente altri fatti. Chiudi con la domanda della proposta, "
    "con lo stesso senso di quella data. Scrivi solo il messaggio.")


def advisable(signals: list[Signal], minute_of_day: int) -> list[tuple[Signal, Advice]]:
    """I segnali che hanno un consiglio e sono nella loro finestra oraria, nell'ordine dei segnali."""
    out = []
    for s in signals:
        a = ADVICE.get(s.kind)
        if a and a.window[0] <= minute_of_day <= a.window[1]:
            out.append((s, a))
    return out


async def polish(brain, s: Signal, fallback: str, overview: str = "") -> str:
    """Il testo con il tono di Alfred; se il modello sbaglia o esagera, il testo di riserva."""
    try:
        data = f"Fatto: {s.fact}\nProposta: {fallback}" + (f"\n\nQuadro della giornata:\n{overview}" if overview else "")
        text = (await brain.compose("alfred", INSTRUCTION, data)).strip().strip('"')
    except Exception:  # noqa: BLE001
        log.warning("Consigliere: testo non generato, uso quello di riserva", exc_info=True)
        return fallback
    if not text or len(text) > 320 or "?" not in text:
        return fallback
    return text
