"""Smistamento per somiglianza di significato: l'ultima rete quando il router non sceglie nessuno.

Il messaggio diventa un vettore con lo stesso modello di embedding della memoria (FastEmbed, nessuna chiamata a
Groq, pochi millisecondi) e si confronta con una banca di frasi di esempio, ciascuna con il suo esperto:
- gli esempi della skill di Alfred ('  - devops: "com'è il server?", …');
- il seme scritto a mano (alfred_agents/data/router_seed.jsonl), compresi gli esempi "nessun esperto";
- le frasi imparate (DATA_DIR/router_seed_learned.jsonl): dalla revisione notturna e da ogni ingaggio di un esperto
  che il router aveva saltato. Il file si rilegge da solo quando cambia, quindi un errore corretto oggi vale
  già dal messaggio dopo.

Decisione (k vicini più simili):
- l'esperto con la somiglianza più alta deve superare THRESHOLD;
- e superare di MARGIN la frase "nessun esperto" più simile (saluti, cultura generale): se il messaggio somiglia
  tanto a una chiacchiera quanto a una richiesta, non si cambia niente;
- tra gli esperti dei vicini vince quello con la somma delle somiglianze più alta; un secondo esperto si aggiunge
  solo se è quasi alla pari (richieste doppie).

Soglie da variabili d'ambiente (ROUTER_SEMANTIC, ROUTER_SEMANTIC_THRESHOLD, ROUTER_SEMANTIC_MARGIN); per
tararle sui dati veri c'è scripts/semantic_router_check.py.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

import numpy as np

log = logging.getLogger(__name__)

Embed = Callable[[list[str]], Awaitable[list[list[float]]]]
NONE = "alfred"


@dataclass
class Example:
    text: str
    expert: str            # NONE = nessun esperto


@dataclass
class Match:
    experts: list[str]
    score: float           # somiglianza del vicino migliore dell'esperto scelto
    none_score: float      # somiglianza della frase "nessun esperto" più vicina
    neighbour: str         # la frase di esempio più vicina


def skill_examples(skill_md: Path, experts: set[str]) -> list[Example]:
    """Le frasi di esempio della skill di Alfred: '  - agenda: "…", "…"' (anche 'nessuno (rispondi tu…)')."""
    out: list[Example] = []
    try:
        lines = skill_md.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return out
    for line in lines:
        m = re.match(r"^\s+-\s+([a-z_]+)[^:]*:\s+(.+)$", line)
        if not m:
            continue
        name = m.group(1)
        label = name if name in experts else (NONE if name == "nessuno" else None)
        if label is None:
            continue
        for q in re.findall(r'"([^"]{4,200})"', m.group(2)):
            out.append(Example(q, label))
    return out


def jsonl_examples(path: Path, experts: set[str]) -> list[Example]:
    out: list[Example] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return out
    for line in lines:
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        names = [e for e in d.get("experts") or [] if e in experts]
        if not d.get("experts"):
            out.append(Example(d["text"], NONE))
        for e in names:
            out.append(Example(d["text"], e))
    return out


def _l2(x: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.where(n == 0, 1, n)


class SemanticRouter:
    def __init__(self, embed: Embed, experts: set[str], skill_md: Path, seed: Path, learned: Path,
                 threshold: float = 0.62, margin: float = 0.06, k: int = 5):
        self.embed, self.experts = embed, set(experts)
        self.skill_md, self.seed, self.learned = Path(skill_md), Path(seed), Path(learned)
        self.threshold, self.margin, self.k = threshold, margin, k
        self.examples: list[Example] = []
        self.vectors: np.ndarray | None = None
        self._stamp: tuple = ()

    def _files_stamp(self) -> tuple:
        out = []
        for p in (self.skill_md, self.seed, self.learned):
            try:
                out.append(p.stat().st_mtime)
            except FileNotFoundError:
                out.append(0.0)
        return tuple(out)

    async def _ensure(self) -> None:
        stamp = self._files_stamp()
        if stamp == self._stamp and self.vectors is not None:
            return
        ex = (skill_examples(self.skill_md, self.experts) + jsonl_examples(self.seed, self.experts)
              + jsonl_examples(self.learned, self.experts))
        seen, uniq = set(), []
        for e in ex:
            key = (e.text.strip().lower(), e.expert)
            if key not in seen:
                seen.add(key)
                uniq.append(e)
        if not uniq:
            self.examples, self.vectors, self._stamp = [], None, stamp
            return
        vecs = _l2(np.asarray(await self.embed([e.text for e in uniq]), dtype=np.float32))
        self.examples, self.vectors, self._stamp = uniq, vecs, stamp
        log.info("Smistamento per significato: %d frasi di esempio", len(uniq))

    async def match(self, text: str) -> Match | None:
        """Esperti per somiglianza, o None se il messaggio non somiglia abbastanza a nessuna richiesta."""
        try:
            await self._ensure()
            if self.vectors is None or not text.strip():
                return None
            q = _l2(np.asarray((await self.embed([text]))[0], dtype=np.float32))
        except Exception:  # noqa: BLE001 - mai bloccare una risposta per l'embedding
            log.exception("Smistamento per significato non disponibile")
            return None
        return decide(self.examples, self.vectors @ q, self.threshold, self.margin, self.k)


def decide(examples: list[Example], sims: np.ndarray, threshold: float, margin: float, k: int = 5) -> Match | None:
    order = np.argsort(-sims)
    none_best = max((float(sims[i]) for i in range(len(examples)) if examples[i].expert == NONE), default=0.0)
    best: dict[str, float] = {}
    total: dict[str, float] = {}
    for i in order[:k]:
        e = examples[i].expert
        if e == NONE:
            continue
        s = float(sims[i])
        best[e] = max(best.get(e, 0.0), s)
        total[e] = total.get(e, 0.0) + s
    if not total:
        return None
    ranked = sorted(total, key=lambda e: -total[e])
    top = ranked[0]
    if best[top] < threshold or best[top] - none_best < margin:
        return None
    chosen = [top]
    if len(ranked) > 1:
        second = ranked[1]
        if (best[second] >= threshold and best[second] - none_best >= margin
                and best[top] - best[second] < 0.02):
            chosen.append(second)
    neighbour = next(examples[i].text for i in order if examples[i].expert == top)
    return Match(chosen, best[top], none_best, neighbour)
