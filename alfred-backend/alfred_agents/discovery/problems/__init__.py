"""Problemi del motore di scoperta: ognuno ha un VERIFICATORE affidabile (codice nostro) che dà il punteggio.

Un problema dice al modello cosa deve restituire `solve()` (dati, non codice da eseguire) e come viene giudicato;
il verificatore controlla OGNI vincolo e assegna un punteggio "più alto = meglio". Le soluzioni non valide hanno
sempre un punteggio più basso di qualsiasi soluzione valida, ma graduato: così l'evoluzione sa in che direzione
correggere.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Eval:
    score: float
    valid: bool
    metrics: dict = field(default_factory=dict)
    feedback: str = ""


@dataclass
class Problem:
    id: str
    domain: str                     # meccanica, elettrica, informatica, matematica…
    title: str
    summary: str
    params: dict                    # valori predefiniti
    bounds: dict                    # nome → (min, max) per i parametri numerici
    describe: Callable[[dict], str]           # testo per il modello: cosa restituire e come si giudica
    initial: Callable[[dict], str]            # programma di partenza (valido)
    evaluate: Callable[[Any, dict], Eval]     # verificatore
    artifacts: Callable[[Any, dict], dict[str, bytes]] | None = None   # file per il rapporto (PNG, STL…)
    reference: Callable[[dict], dict] | None = None                   # riferimento noto o calcolato
    timeout: float = 20.0
    entry: str = "solve"

    def clean_params(self, p: dict | None) -> dict:
        out = dict(self.params)
        for k, v in (p or {}).items():
            if k not in self.params:
                continue
            if k in self.bounds:
                lo, hi = self.bounds[k]
                try:
                    v = type(self.params[k])(v)
                except (TypeError, ValueError):
                    continue
                v = min(max(v, lo), hi)
            out[k] = v
        return out


def registry() -> dict[str, Problem]:
    from . import cerchi, filtro, rete, staffa
    probs = [cerchi.PROBLEM, staffa.PROBLEM, filtro.PROBLEM, rete.PROBLEM]
    return {p.id: p for p in probs}
