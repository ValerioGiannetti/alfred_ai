"""Le discipline addestrabili: per ognuna il generatore di problemi verificabili, gli strumenti dell'esperto e il
premio. Lo usano make_sft.py, train_grpo.py e bench_mech.py (opzione --domain)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .problems import Problem


@dataclass
class Discipline:
    name: str
    label: str
    generate: Callable[..., list[Problem]]
    tools: list
    system: str


def _system(label: str, code: bool = False) -> str:
    if code:
        return (f"Sei l'{label} di Alfred. Scrivi la soluzione in Python: codice corretto, idiomatico ed efficiente, "
                "in UN blocco ```python completo (funzioni o classi con i nomi richiesti), preceduto da una o due "
                "frasi sull'idea e sulla complessità. Rispondi in italiano.")
    return (f"Sei l'{label} di Alfred. Risolvi il problema: dati, ipotesi, formule, calcoli con le unità, verifica "
            "dell'ordine di grandezza. Rispondi in italiano e chiudi con una riga 'Risposta: <numero> <unità>'.")


def get(name: str) -> Discipline:
    if name == "meccanica":
        from . import tools as T
        from .problems import generate
        return Discipline(name, "ingegnere meccanico", generate, T.MECH_TOOLS, _system("ingegnere meccanico"))
    if name == "elettrica":
        from .problems_elettrica import generate
        from .tools_elettrica import ELEC_TOOLS
        return Discipline(name, "ingegnere elettrico", generate, ELEC_TOOLS, _system("ingegnere elettrico"))
    if name == "biochimica":
        from .problems_biochimica import generate
        from .tools_biochimica import BIO_TOOLS
        return Discipline(name, "ingegnere biochimico", generate, BIO_TOOLS, _system("ingegnere biochimico"))
    if name == "informatica":
        from .problems_informatica import generate
        from .tools_informatica import INFO_TOOLS
        return Discipline(name, "ingegnere informatico", generate, INFO_TOOLS,
                          _system("ingegnere informatico", code=True))
    raise KeyError(f"disciplina '{name}' sconosciuta: meccanica, elettrica, biochimica, informatica")


NAMES = ("meccanica", "elettrica", "biochimica", "informatica")


def extract_code(text: str) -> str | None:
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text or "", re.S)
    return max(blocks, key=len) if blocks else None


def code_reward(text: str, tests: list[str]) -> float:
    """1 se il codice supera tutti i test, 0,1·(frazione superata) se ne supera solo alcuni, 0 se non c'è codice."""
    from .tools_informatica import run_with_tests
    code = extract_code(text)
    if not code:
        return 0.0
    r = run_with_tests(code, tests)
    if r.get("esito") == "tutti superati":
        return 1.0
    if r.get("totali"):
        return 0.1 * r.get("superati", 0) / r["totali"]
    return 0.0


def reward_for(p: Problem | dict, text: str) -> float:
    from .verify import reward
    d = p if isinstance(p, dict) else p.as_dict()
    if d.get("kind") == "codice":
        return code_reward(text, d.get("tests") or [])
    return reward(text, d["answer"], d["unit"], d.get("rel_tol", 0.015))
