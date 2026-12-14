"""Alfred ingaggia un esperto in background: «Ho ingaggiato DevOps, signore: tra poco la risposta». E arriva.

Perché serve: il router a volte non sceglie nessun esperto per una richiesta che ne richiede uno (i dati
dell'utente, il server, la posta…). Allora risponde Alfred, che non ha i tool di quel dominio. Prima poteva solo
promettere a vuoto; ora chiama `ingaggia_esperto`, che:

1. controlla il nome (anche l'etichetta: "DevOps", "Nutrizionista") e non ingaggia due volte lo stesso esperto nello
   stesso turno (al massimo MAX_PER_TURN esperti);
2. avvia il lavoro con `service.delegate(...)`, che parte quando il turno in corso è finito (stesso lucchetto
   dell'utente): la cronologia contiene già la domanda e il «ho ingaggiato…» di Alfred;
3. l'esperto lavora con i suoi tool e le stesse regole di sempre (azioni → card da confermare);
4. la risposta arriva in chat con l'etichetta dell'esperto, in coda se il telefono è scollegato, e con una push
   se nessuna app è aperta; se l'esperto fallisce o supera DELEGATE_TIMEOUT arriva comunque un messaggio;
5. la frase dell'utente diventa un esempio per il router (router_seed_learned.jsonl + router_log 'correction'),
   così la volta dopo l'esperto giusto viene scelto subito.

Spiegazione completa in docs/SMISTAMENTO.md.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .tools import _turn

log = logging.getLogger(__name__)

MAX_PER_TURN = 2

# (user_id, esperto, incarico, testo dell'utente) → avvia il lavoro in background
Runner = Callable[[str, str, str, str], Awaitable[None]]
_runner: Runner | None = None
_experts: dict[str, str] = {}          # nome → etichetta


def configure(runner: Runner | None, experts: dict[str, str] | None = None) -> None:
    global _runner, _experts
    _runner = runner
    _experts = dict(experts or {})


def resolve(name: str) -> str | None:
    """Nome dell'esperto da nome, etichetta o alias ("DevOps", "nutrizionista", "server")."""
    from .brain import ALIASES
    key = (name or "").strip().lower().replace("-", "_")
    if key in _experts:
        return key
    for n, label in _experts.items():
        if label.lower() == key or label.lower().replace(" ", "_") == key:
            return n
    alias = ALIASES.get(key) or ALIASES.get(key.replace("_", " "))
    return alias if alias in _experts else None


class DelegateInput(BaseModel):
    esperto: str = Field(description="Nome dell'esperto da ingaggiare, dall'elenco della squadra (es. devops, "
                                     "comunicazioni, agenda, finanze)")
    compito: str = Field(description="Cosa deve fare, in una frase operativa con i dettagli della richiesta")


@tool(args_schema=DelegateInput)
async def ingaggia_esperto(esperto: str, compito: str) -> str:
    """Ingaggia un ESPERTO DELLA SQUADRA che non è stato coinvolto in questo turno: lavora in background con i suoi
    strumenti e la sua risposta arriva in chat tra poco (anche come notifica). Usalo quando la richiesta è del
    campo di un esperto (dati dell'utente come posta, agenda, spese, piani; il server e i container; i progetti…)
    e tu non hai gli strumenti per rispondere. Dopo, di' all'utente in UNA frase che l'hai ingaggiato e che la
    risposta arriva tra poco, senza anticipare risultati."""
    t = _turn()
    name = resolve(esperto)
    if name is None:
        return (f"Nessun esperto «{esperto}» nella squadra. Esperti: "
                + ", ".join(f"{n} ({lab})" for n, lab in sorted(_experts.items())))
    label = _experts[name]
    if _runner is None:
        return f"Non posso ingaggiare {label} in background su questo server: dillo all'utente."
    if name in t.delegations:
        return f"{label} è già al lavoro su questa richiesta: la risposta arriverà in chat."
    if len(t.delegations) >= MAX_PER_TURN:
        return f"Hai già ingaggiato {', '.join(t.delegations)}: non ingaggiare altri esperti in questo turno."
    task = (compito or "").strip() or t.user_text
    t.delegations.append(name)
    try:
        await _runner(t.user_id, name, task[:600], t.user_text)
    except Exception:  # noqa: BLE001
        log.exception("Ingaggio di %s non avviato", name)
        t.delegations.remove(name)
        return f"Non sono riuscito a ingaggiare {label}: dillo all'utente e suggerisci di riprovare."
    log.info("Alfred ha ingaggiato %s: %s", name, task[:120])
    return (f"{label} ingaggiato: sta lavorando e la sua risposta arriverà in chat tra poco (anche come notifica). "
            "Dillo all'utente in una frase, senza anticipare risultati.")


DELEGATE_TOOLS = [ingaggia_esperto]
