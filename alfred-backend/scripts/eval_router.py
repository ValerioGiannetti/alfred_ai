"""Banco di prova del router di Alfred con il modello VERO (Groq): accuratezza, errori, tempi.

    docker exec alfred_backend python scripts/eval_router.py            # tutti i casi
    docker exec alfred_backend python scripts/eval_router.py --runs 3   # 3 giri (stabilità)
    GROQ_FAST_MODEL=openai/gpt-oss-20b python scripts/eval_router.py    # confronta un altro modello

Regola per decidere se servono più livelli sotto Alfred: accuratezza ≥ 92% e nessun gruppo con più di 2 errori
ricorrenti → un solo router basta; sotto, si passa a router per gruppi.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from langchain_core.messages import HumanMessage  # noqa: E402

from alfred_agents.brain import GroqBrain  # noqa: E402
from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.skills import SkillRegistry  # noqa: E402
from alfred_agents.tools import build_tools  # noqa: E402
from router_cases import CASES  # noqa: E402

CTX = "Oggi: martedì 1 dicembre 2026, ore 18:30 (Europe/Rome)\nProfilo: Valerio, 40 anni, Fonte Nuova."


def ok(pred: list[str], case: dict) -> bool:
    good = [sorted(case["exp"])] + [sorted(a) for a in case.get("alt", [])]
    return sorted(pred) in good


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--only", help="solo i casi che contengono questo testo")
    args = ap.parse_args()
    settings = Settings()
    registry = SkillRegistry(settings.skills_dir)
    brain = GroqBrain(settings, registry, build_tools(registry))
    cases = [c for c in CASES if not args.only or args.only.lower() in c["text"].lower()]
    print(f"Modello router: {settings.fast_model} · {len(cases)} casi × {args.runs} giri · "
          f"{len(registry.experts)} esperti\n")
    fails, times, wrong_by = [], [], Counter()
    total = good = 0
    for run in range(args.runs):
        for c in cases:
            t0 = time.perf_counter()
            try:
                r = await brain.route([HumanMessage(content=c["text"])], CTX)
                pred = [a.expert for a in r.assignments]
            except Exception as e:  # noqa: BLE001
                pred = [f"ERRORE: {type(e).__name__}"]
            times.append(time.perf_counter() - t0)
            total += 1
            if ok(pred, c):
                good += 1
            else:
                fails.append((c["text"], c["exp"], pred))
                for e in c["exp"] or ["alfred"]:
                    wrong_by[e] += 1
            await asyncio.sleep(float(os.getenv("EVAL_PAUSE", "0.3")))   # gentile con i limiti di Groq
    acc = 100 * good / max(total, 1)
    print(f"Accuratezza: {good}/{total} = {acc:.1f}%")
    print(f"Tempo del router: mediana {statistics.median(times):.2f}s · max {max(times):.2f}s")
    if fails:
        print("\nErrori:")
        for text, exp, pred in fails:
            print(f"  ✗ {text}\n      atteso {exp or ['alfred']} · ottenuto {pred or ['alfred']}")
        print("\nErrori per esperto atteso: " + ", ".join(f"{k} {v}" for k, v in wrong_by.most_common()))
    errors = sum(1 for _, _, pred in fails if pred and pred[0].startswith("ERRORE"))
    if errors:
        print(f"\nAttenzione: {errors} chiamate non hanno ricevuto risposta da Groq (chiave, rete o limiti): "
              "quei casi non dicono nulla sul router. Riprova o aumenta EVAL_PAUSE.")
    # gli errori su "alfred" (saluti instradati a un esperto) non dipendono dal numero di esperti:
    # i router per gruppi non li risolverebbero, quindi non contano per questa decisione
    by_expert = {k: v for k, v in wrong_by.items() if k != "alfred"}
    verdict = "UN SOLO ROUTER BASTA" if acc >= 92 and max(by_expert.values(), default=0) <= 2 * args.runs else \
        "VALUTARE ROUTER PER GRUPPI (o rivedere le descrizioni degli esperti con più errori)"
    if wrong_by.get("alfred"):
        print("Nota: gli errori su 'alfred' sono messaggi da conversazione mandati a un esperto: "
              "si correggono con needs_no_expert() in brain.py, non con altri router.")
    print(f"\nEsito: {verdict}")


if __name__ == "__main__":
    asyncio.run(main())
