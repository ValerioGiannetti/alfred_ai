"""Il router di Alfred come modello nostro: chi deve rispondere, deciso in pochi millisecondi sul server.

Classificatore multi-etichetta (un esperto = un'etichetta, "alfred" = nessun esperto), regressione logistica
uno-contro-tutti in numpy. Caratteristiche del testo:
- n-grammi di caratteri (3-5) con hashing: niente da scaricare, robusto a refusi e parole flesse;
- se disponibile, l'embedding multilingue già usato dalla memoria (stesso modello di FastEmbed).

Dati di addestramento (scripts/train_router.py):
- seme scritto a mano (alfred_agents/data/router_seed.jsonl) ed esempi delle skill;
- decisioni del router LLM salvate in `router_log` (il modello grande fa da insegnante).
I casi di scripts/router_cases.py restano fuori: servono a misurarlo onestamente.

Uso nel router (ROUTER_LOCAL):
- off: spento;
- shadow (predefinito): calcola la sua previsione, ma decide sempre il modello grande; le due risposte si salvano
  e si confrontano (scripts/train_router.py --report);
- on: se è sicuro (probabilità alta, un solo esperto, messaggio non di risposta a una domanda) decide lui, senza
  chiamare il modello; altrimenti decide il modello grande come prima.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

import numpy as np

log = logging.getLogger(__name__)

NONE_LABEL = "alfred"
NGRAM_DIM = 2 ** 14
# due richieste in una ("prenota … e mettilo in agenda", "dieta e allenamento"): servono più esperti con incarichi
# separati, quindi decide il modello grande
COMBO = re.compile(r"\b(?:e|poi|anche|ed)\s+(?:mett|scriv|mand|prenot|aggiung|segn|fiss|cerc|trov|ricord|avvis|"
                   r"propon|inser|blocc|organizz|prepar|dimmi|fammi)\w*|\bdieta\s+e\s+(?:allenament|scheda)|"
                   r"\ballenament\w*\s+e\s+dieta", re.I)
FOLLOWUP = re.compile(r"^\s*(?:s[iì]|no|ok|va bene|certo|perfetto|esatto|fallo|procedi|confermo|annulla|"
                      r"quell[oa]|il primo|la prima|il secondo|la seconda|dopo|più tardi|anche)\b", re.I)


# --------------------------------------------------------------------------- caratteristiche
def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def ngram_features(texts: list[str], dim: int = NGRAM_DIM) -> np.ndarray:
    """n-grammi di caratteri 3-5 (con i bordi di parola) e parole intere, hashing in `dim` colonne, norma L2."""
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, t in enumerate(texts):
        norm = normalize(t)
        feats = [f"w:{w}" for w in norm.split()]
        for w in norm.split():
            w = f" {w} "
            for n in (3, 4, 5):
                feats += [w[j:j + n] for j in range(max(1, len(w) - n + 1))]
        for f in feats:
            out[i, zlib.crc32(f.encode()) % dim] += 1.0
        out[i] = np.log1p(out[i])
        nrm = np.linalg.norm(out[i])
        if nrm:
            out[i] /= nrm
    return out


def _l2(x: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.where(n == 0, 1, n)


Embed = Callable[[list[str]], Awaitable[list[list[float]]]]


async def features(texts: list[str], embed: Embed | None, use_embed: bool) -> np.ndarray:
    x = ngram_features(texts)
    if use_embed:
        if embed is None:
            raise RuntimeError("il modello usa gli embedding ma l'embedder non è disponibile")
        e = _l2(np.asarray(await embed(texts), dtype=np.float32))
        x = np.hstack([x, e])
    return x


# --------------------------------------------------------------------------- modello
def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def train_logreg(x: np.ndarray, y: np.ndarray, weights: np.ndarray | None = None, l2: float = 1e-5,
                 epochs: int = 500, lr: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
    """Regressione logistica uno-contro-tutti (Adam, full batch). y: (n, k) in {0,1}; weights: peso per esempio."""
    n, d = x.shape
    k = y.shape[1]
    w = np.zeros((d, k), dtype=np.float32)
    b = np.zeros(k, dtype=np.float32)
    sw = (weights if weights is not None else np.ones(n, dtype=np.float32))[:, None]
    # classi rare: positivi pesati di più (bilanciamento per etichetta)
    pos = y.sum(0)
    pos_w = np.where(pos > 0, np.sqrt((n - pos) / np.maximum(pos, 1)), 1.0).astype(np.float32)
    m_w, v_w, m_b, v_b = (np.zeros_like(w), np.zeros_like(w), np.zeros_like(b), np.zeros_like(b))
    b1, b2, eps = 0.9, 0.999, 1e-8
    for t in range(1, epochs + 1):
        p = _sigmoid(x @ w + b)
        g = (p - y) * sw * np.where(y > 0, pos_w, 1.0)
        gw = x.T @ g / n + l2 * w
        gb = g.mean(0)
        m_w = b1 * m_w + (1 - b1) * gw
        v_w = b2 * v_w + (1 - b2) * gw * gw
        m_b = b1 * m_b + (1 - b1) * gb
        v_b = b2 * v_b + (1 - b2) * gb * gb
        a = lr * np.sqrt(1 - b2 ** t) / (1 - b1 ** t)
        w -= a * m_w / (np.sqrt(v_w) + eps)
        b -= a * m_b / (np.sqrt(v_b) + eps)
    return w, b


@dataclass
class Prediction:
    experts: list[str]            # vuota = risponde Alfred
    probs: dict[str, float]
    confidence: float             # probabilità della scelta (per più esperti: la più bassa tra i scelti)
    confident: bool = False
    reason: str = ""


@dataclass
class RouterModel:
    labels: list[str]
    w: np.ndarray
    b: np.ndarray
    use_embed: bool
    embed_model: str | None = None
    meta: dict = field(default_factory=dict)

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, w=self.w, b=self.b, meta=json.dumps(
            {"labels": self.labels, "use_embed": self.use_embed, "embed_model": self.embed_model, **self.meta}))

    @classmethod
    def load(cls, path: str | Path) -> "RouterModel":
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["meta"]))
            return cls(meta.pop("labels"), z["w"], z["b"], meta.pop("use_embed"), meta.pop("embed_model"), meta)

    def probs(self, x: np.ndarray) -> np.ndarray:
        return _sigmoid(x @ self.w + self.b)


def decide(labels: list[str], p: np.ndarray, threshold: float, none_threshold: float, text: str = "") -> Prediction:
    probs = {lab: round(float(v), 3) for lab, v in zip(labels, p)}
    experts = [lab for lab, v in zip(labels, p) if v >= 0.5 and lab != NONE_LABEL]
    if not experts:
        best = labels[int(np.argmax(p))]
        if best == NONE_LABEL:
            conf = float(p[labels.index(NONE_LABEL)])
            return Prediction([], probs, conf, conf >= none_threshold, "" if conf >= none_threshold else "nessuno, incerto")
        return Prediction([], probs, 0.0, False, f"nessuna etichetta sopra 0,5 (migliore {best})")
    conf = min(probs[e] for e in experts)
    if len(experts) > 1:   # combinazioni: le decide il modello grande (servono gli incarichi separati)
        return Prediction(experts, probs, conf, False, "più esperti")
    # concorrenza: un'altra etichetta vicina = incerto
    others = sorted((v for lab, v in probs.items() if lab not in experts), reverse=True)
    margin = conf - (others[0] if others else 0)
    ok = conf >= threshold and margin >= 0.3
    if ok and COMBO.search(text):
        return Prediction(experts, probs, conf, False, "forse due richieste")
    return Prediction(experts, probs, conf, ok, "" if ok else f"incerto ({conf:.2f}, margine {margin:.2f})")


class LocalRouter:
    """Carica il modello addestrato e prevede; mai bloccante per Alfred (errori → None, decide il modello grande)."""

    def __init__(self, path: str | Path, mode: str = "shadow", embed: Embed | None = None,
                 embed_model: str | None = None, threshold: float = 0.85, none_threshold: float = 0.9):
        self.path, self.mode, self.embed = Path(path), mode, embed
        self.threshold, self.none_threshold = threshold, none_threshold
        self.model: RouterModel | None = None
        self._mtime = 0.0
        self.embed_model = embed_model
        self.reload()

    @property
    def active(self) -> bool:
        return self.mode in ("shadow", "on") and self.model is not None

    @property
    def decides(self) -> bool:
        """Decide da solo solo con ROUTER_LOCAL=on E un modello che ha passato le prove (meta.ready)."""
        return self.mode == "on" and self.model is not None and bool(self.model.meta.get("ready"))

    def reload(self) -> None:
        if self.mode == "off" or not self.path.is_file():
            return
        mtime = self.path.stat().st_mtime
        if mtime == self._mtime:
            return
        try:
            m = RouterModel.load(self.path)
        except Exception:  # noqa: BLE001
            log.exception("Router locale: modello %s non leggibile", self.path)
            return
        if m.use_embed and (self.embed is None or (self.embed_model and m.embed_model != self.embed_model)):
            log.warning("Router locale: il modello usa gli embedding %s, non disponibili qui: spento", m.embed_model)
            return
        self.model, self._mtime = m, mtime
        log.info("Router locale caricato (%s, %d esempi, addestrato il %s, modalità %s)", self.path.name,
                 m.meta.get("examples", 0), m.meta.get("trained", "?"), self.mode)

    async def predict(self, text: str, after_question: bool = False) -> Prediction | None:
        self.reload()   # dopo un nuovo addestramento si aggiorna da solo
        if self.model is None:
            return None
        try:
            x = await features([text], self.embed, self.model.use_embed)
            pred = decide(self.model.labels, self.model.probs(x)[0], self.threshold, self.none_threshold, text)
        except Exception:  # noqa: BLE001
            log.exception("Router locale: previsione fallita")
            return None
        # risposte brevi a una domanda di Alfred ("sì", "il secondo"): servono la cronologia e il modello grande
        if pred.confident and (after_question or FOLLOWUP.match(text) or len(normalize(text).split()) < 2):
            pred.confident, pred.reason = False, "risposta a un messaggio precedente"
        return pred


# --------------------------------------------------------------------------- registro delle decisioni
SCHEMA = """
CREATE TABLE IF NOT EXISTS router_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, text TEXT NOT NULL, experts TEXT NOT NULL,
  source TEXT NOT NULL, local_experts TEXT, local_conf REAL, local_confident INTEGER, after_question INTEGER);
CREATE INDEX IF NOT EXISTS router_log_ts ON router_log(ts);
"""
KEEP_DAYS = 365


class RouterLog:
    """Ogni decisione del router: testo, esperti scelti, da chi (llm/local) e cosa avrebbe detto il modello locale."""

    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.execute("DELETE FROM router_log WHERE ts < ?",
                              (int((time.time() - KEEP_DAYS * 86400) * 1000),))
        await self.db.commit()

    async def add(self, text: str, experts: list[str], source: str, local: Prediction | None,
                  after_question: bool) -> None:
        await self.db.execute(
            "INSERT INTO router_log(ts, text, experts, source, local_experts, local_conf, local_confident, "
            "after_question) VALUES (?,?,?,?,?,?,?,?)",
            (int(time.time() * 1000), text[:500], json.dumps(sorted(experts)), source,
             json.dumps(sorted(local.experts)) if local else None, local.confidence if local else None,
             int(local.confident) if local else None, int(after_question)))
        await self.db.commit()

    async def rows(self) -> list[dict]:
        cur = await self.db.execute("SELECT ts, text, experts, source, local_experts, local_conf, local_confident, "
                                    "after_question FROM router_log ORDER BY id")
        cols = ("ts", "text", "experts", "source", "local_experts", "local_conf", "local_confident", "after_question")
        out = []
        for r in await cur.fetchall():
            d = dict(zip(cols, r))
            d["experts"] = json.loads(d["experts"])
            d["local_experts"] = json.loads(d["local_experts"]) if d["local_experts"] else None
            out.append(d)
        return out
