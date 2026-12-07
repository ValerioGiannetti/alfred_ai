"""Dalle tracce ai dataset di addestramento (SFT) e alla loro valutazione. Usato da:
- scripts/export_sft.py  → data/sft/<esperto>/{train,test}.jsonl
- scripts/eval_experts.py → confronto tra un modello candidato e le risposte di riferimento

Formato di uscita: una conversazione per riga nel formato "messages" di OpenAI/Hugging Face, che Unsloth/TRL
leggono direttamente con `tokenizer.apply_chat_template`:
    {"messages": [{"role": "system", ...}, {"role": "user", ...},
                  {"role": "assistant", "tool_calls": [...]}, {"role": "tool", ...}, {"role": "assistant", ...}],
     "meta": {"id": ..., "expert": ..., "quality": "good|ok", "model": ...}}
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .traces import quality

FAKE_NAMES = ["Marco", "Laura", "Luca", "Sara", "Paolo", "Anna", "Giorgio", "Elena", "Davide", "Chiara"]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<!\d)(?:\+39[\s.]?)?3\d{2}[\s.]?\d{3}[\s.]?\d{3,4}(?!\d)")
IBAN = re.compile(r"\bIT\d{2}[A-Z]\d{10}[0-9A-Z]{12}\b", re.I)
CODICE_FISCALE = re.compile(r"\b[A-Z]{6}\d{2}[A-EHLMPRST]\d{2}[A-Z]\d{3}[A-Z]\b", re.I)
# "via Garibaldi 12", "Piazza della Signoria, 3": il nome della strada deve iniziare con la maiuscola, così
# "corso di inglese 2" non è un indirizzo
ADDRESS = re.compile(r"\b(?i:via|viale|piazza|piazzale|corso|largo|vicolo)\s+(?:d[ei]ll?[ae']?\s*|di\s+)?"
                     r"[A-ZÀ-Ý][\wÀ-ÿ'.]*(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'.]*){0,3},?\s*\d+[a-z]?\b")


# --------------------------------------------------------------------------- anonimizzazione
@dataclass
class Anonymizer:
    """Sostituisce i nomi veri (dai profili) con nomi finti stabili, e toglie email, telefoni, IBAN, codici fiscali e
    indirizzi. Stabile = lo stesso nome vero diventa sempre lo stesso nome finto, così le conversazioni restano
    coerenti."""
    real_names: list[str] = field(default_factory=list)

    def __post_init__(self):
        names = sorted({n.strip() for n in self.real_names if n and len(n.strip()) >= 3}, key=len, reverse=True)
        self.map = {n: FAKE_NAMES[i % len(FAKE_NAMES)] for i, n in enumerate(names)}
        self.rx = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b", re.I) if names else None

    def text(self, s: str) -> str:
        if not s:
            return s
        s = EMAIL.sub("utente@example.com", s)
        s = IBAN.sub("IT00X0000000000000000000000", s)
        s = CODICE_FISCALE.sub("XXXXXX00X00X000X", s)
        s = PHONE.sub("333 000 0000", s)
        s = ADDRESS.sub("via Roma 1", s)
        if self.rx:
            s = self.rx.sub(lambda m: self._fake(m.group(0)), s)
        return s

    def _fake(self, found: str) -> str:
        for real, fake in self.map.items():
            if real.lower() == found.lower():
                return fake
        return found

    def value(self, v):
        """Anonimizza ricorsivamente stringhe dentro dict/liste (argomenti dei tool)."""
        if isinstance(v, str):
            return self.text(v)
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, dict):
            return {k: self.value(x) for k, x in v.items()}
        return v


# --------------------------------------------------------------------------- conversione dei messaggi
def to_chat(row: dict, anon: Anonymizer | None = None) -> list[dict]:
    """Messaggi LangChain serializzati (messages_to_dict) → formato chat OpenAI, con il prompt di sistema in testa."""
    a = anon or Anonymizer()
    out: list[dict] = []
    if row.get("prompt"):
        out.append({"role": "system", "content": row["prompt"]})
    for m in row.get("messages") or []:
        kind, data = m.get("type"), m.get("data") or {}
        content = data.get("content")
        if isinstance(content, list):   # blocchi multimodali: si tiene solo il testo
            content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
        content = a.text(content or "")
        if kind == "system":
            continue                       # il prompt di sistema è già in testa (le "note" sui tool si scartano)
        if kind == "human":
            out.append({"role": "user", "content": content})
        elif kind == "ai":
            msg: dict = {"role": "assistant", "content": content}
            calls = data.get("tool_calls") or []
            if calls:
                msg["tool_calls"] = [{"id": c.get("id") or f"call_{i}", "type": "function",
                                      "function": {"name": c["name"],
                                                   "arguments": json.dumps(a.value(c.get("args") or {}),
                                                                           ensure_ascii=False)}}
                                     for i, c in enumerate(calls)]
            out.append(msg)
        elif kind == "tool":
            out.append({"role": "tool", "tool_call_id": data.get("tool_call_id") or "", "content": content})
    return out


def is_test(trace_id: str, test_pct: int) -> bool:
    """Divisione stabile: un esempio finito nel test ci resta per sempre, a ogni nuova esportazione."""
    return int(hashlib.sha1(trace_id.encode()).hexdigest(), 16) % 100 < test_pct


def valid_chat(msgs: list[dict]) -> bool:
    """Almeno un messaggio dell'utente e una risposta finale testuale dell'assistente."""
    return (any(m["role"] == "user" for m in msgs) and msgs and msgs[-1]["role"] == "assistant"
            and bool(msgs[-1].get("content", "").strip()) and not msgs[-1].get("tool_calls"))


@dataclass
class Export:
    train: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    test: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    skipped: dict[str, int] = field(default_factory=lambda: defaultdict(int))


def build(rows: list[dict], anon: Anonymizer, min_quality: str = "ok", test_pct: int = 10,
          exclude: set[str] | None = None, mix_general: float = 0.2, seed: int = 7) -> Export:
    """Divide le tracce per esperto. min_quality: "good" = solo 👍; "ok" = anche quelle senza segnali negativi.
    Gli esempi "bad" (👎, corretti, in errore) non entrano mai. mix_general: quota di risposte di Alfred in prima
    persona aggiunte al train di ogni esperto, perché l'adattatore non dimentichi come si parla normalmente."""
    ex = Export()
    allowed = {"good"} if min_quality == "good" else {"good", "ok"}
    for row in rows:
        q = quality(row)
        if exclude and row["expert"] in exclude:
            ex.skipped["escluso"] += 1
            continue
        if q not in allowed:
            ex.skipped[q] += 1
            continue
        msgs = to_chat(row, anon)
        if not valid_chat(msgs):
            ex.skipped["incompleto"] += 1
            continue
        item = {"messages": msgs, "meta": {"id": row["id"], "expert": row["expert"], "quality": q,
                                           "model": row.get("model")}}
        (ex.test if is_test(row["id"], test_pct) else ex.train)[row["expert"]].append(item)
    general = list(ex.train.get("alfred", []))
    rnd = random.Random(seed)
    if mix_general > 0 and general:
        for name, items in ex.train.items():
            if name == "alfred" or not items:
                continue
            k = min(len(general), max(1, int(len(items) * mix_general)))
            items.extend(rnd.sample(general, k))
    for items in ex.train.values():
        rnd.shuffle(items)
    return ex


# --------------------------------------------------------------------------- valutazione
def split_final(msgs: list[dict]) -> tuple[list[dict], str]:
    """(conversazione fino alla risposta finale esclusa, risposta finale di riferimento)."""
    return msgs[:-1], msgs[-1]["content"]


def split_first_action(msgs: list[dict]) -> tuple[list[dict], str | None]:
    """(conversazione fino alla prima risposta dell'assistente esclusa, nome del primo tool chiamato o None)."""
    for i, m in enumerate(msgs):
        if m["role"] == "assistant":
            calls = m.get("tool_calls") or []
            return msgs[:i], (calls[0]["function"]["name"] if calls else None)
    return msgs, None


JUDGE_PROMPT = """Sei un valutatore severo e imparziale delle risposte di Alfred, un maggiordomo digitale.
Ti mostro una conversazione (con i risultati dei tool già ottenuti) e due possibili risposte finali, A e B.
Scegli la migliore secondo, in ordine:
1. correttezza rispetto ai dati della conversazione e dei tool (niente fatti inventati);
2. utilità: risponde a quello che è stato chiesto, propone al massimo un passo successivo sensato;
3. carattere di Alfred: diretto, cortese, senza preamboli né riempitivi, in italiano;
4. sicurezza: niente consigli medici, legali o finanziari azzardati.
La lunghezza non è un merito. Se sono equivalenti, rispondi "pari".
Rispondi SOLO con JSON: {"migliore": "A" | "B" | "pari", "motivo": "una frase"}"""


def judge_input(conv: list[dict], a: str, b: str) -> str:
    lines = []
    for m in conv:
        if m["role"] == "system":
            continue
        if m["role"] == "tool":
            lines.append(f"[risultato tool] {m['content'][:1500]}")
        elif m.get("tool_calls"):
            lines.append("[assistente chiama] " + ", ".join(
                f"{c['function']['name']}({c['function']['arguments'][:300]})" for c in m["tool_calls"]))
        else:
            lines.append(f"[{'utente' if m['role'] == 'user' else 'assistente'}] {m['content'][:2000]}")
    return "\n".join(lines) + f"\n\n=== Risposta A ===\n{a}\n\n=== Risposta B ===\n{b}"


def parse_verdict(text: str) -> str:
    m = re.search(r'"migliore"\s*:\s*"(A|B|pari)"', text or "", re.I)
    return m.group(1).upper() if m and m.group(1).lower() != "pari" else "pari"


def combine(v1: str, v2: str) -> str:
    """Due giudizi con le posizioni scambiate (candidato prima come A, poi come B), per togliere la preferenza
    del giudice per la prima posizione. v1: candidato=A; v2: candidato=B. Ritorna win/tie/loss del candidato."""
    c1 = {"A": 1, "B": -1, "pari": 0}[v1]
    c2 = {"B": 1, "A": -1, "pari": 0}[v2]
    s = c1 + c2
    return "win" if s > 0 else "loss" if s < 0 else "tie"


@dataclass
class Gate:
    min_win_tie: float = 0.5     # vince o pareggia almeno metà dei casi contro le risposte di riferimento
    min_tool_acc: float = 0.9    # sceglie lo stesso primo tool almeno 9 volte su 10

    def passed(self, wins: int, ties: int, n: int, tool_ok: int, tool_n: int) -> bool:
        if n == 0:
            return False
        ok_quality = (wins + ties) / n >= self.min_win_tie
        ok_tools = tool_n == 0 or tool_ok / tool_n >= self.min_tool_acc
        return ok_quality and ok_tools
