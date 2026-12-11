"""Esempi svolti per gli esperti ingegneri (SFT), dai problemi generati e verificati dal codice.

    python training/make_sft.py --domain meccanica --n 6000 --out training/data/meccanica
    python training/make_sft.py --domain elettrica|biochimica|informatica …

Due stili, mescolati:
- **con strumenti** (predefinito 70%): l'esperto chiama beam_calc, section_properties, mech_formula, calc…, riceve
  i risultati VERI (gli strumenti girano davvero) e poi spiega e chiude con "Risposta: …". Insegna il metodo che
  usa in produzione: i numeri dagli strumenti.
- **ragionati** (30%): passaggi e formule scritti, senza strumenti. Insegnano la fisica dietro i conti.

Uscita (formato chat OpenAI, come export_sft.py, più gli schemi dei tool):
    sft_train.jsonl  sft_test.jsonl   ← test = frasi riservate e un seme diverso: misura la generalizzazione
Si uniscono alle conversazioni vere votate 👍 dell'esperto (export_sft.py --experts meccanica).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from langchain_core.utils.function_calling import convert_to_openai_tool  # noqa: E402

from alfred_agents.experts import catalog  # noqa: E402
from alfred_agents.experts.problems import Problem, fmt, solution_text  # noqa: E402
from alfred_agents.skills import SkillRegistry  # noqa: E402

DOMAIN = catalog.get("meccanica")
TOOLS = {t.name: t for t in DOMAIN.tools}


def system_prompt() -> str:
    return SkillRegistry(ROOT / "skills").experts[DOMAIN.name].prompt


def tool_schemas() -> list[dict]:
    return [convert_to_openai_tool(t) for t in DOMAIN.tools if t.name not in ("library_search", "library_status")]


async def with_tools(p: Problem, k: int) -> list[dict]:
    """Conversazione con chiamate agli strumenti, una alla volta, con i risultati veri."""
    msgs: list[dict] = [{"role": "user", "content": p.question}]
    intro = ("Scrivo la funzione e la provo con i test." if p.kind == "codice" else
             "Imposto il calcolo con gli strumenti.")
    for i, (name, args) in enumerate(p.tools):
        cid = f"call_{k}_{i}"
        msgs.append({"role": "assistant", "content": intro if i == 0 else "",
                     "tool_calls": [{"id": cid, "type": "function",
                                     "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]})
        out = await TOOLS[name].ainvoke(args)
        msgs.append({"role": "tool", "tool_call_id": cid, "content": out})
    if p.kind == "codice":
        final = code_answer(p, tested=True)
        msgs.append({"role": "assistant", "content": final})
        return msgs
    body = "\n".join(f"- {s}" for s in p.steps)
    final = (f"{body}\n\nControllo: unità coerenti e ordine di grandezza plausibile.\n\n"
             f"Risposta: {fmt(p.answer, 'it', 4)} {p.unit_label}").rstrip()
    msgs.append({"role": "assistant", "content": final})
    return msgs


def code_answer(p: Problem, tested: bool) -> str:
    """Risposta per un esercizio di codice: idea, codice, esito dei test."""
    idea = " ".join(s for s in p.steps if not s.startswith("Codice:"))
    code = next(s for s in p.steps if s.startswith("Codice:")).split("\n", 1)[1]
    tail = f"\n\nTest: {len(p.tests)}/{len(p.tests)} superati." if tested else ""
    return f"{idea}\n\n{code}{tail}"


async def build(n: int, seed: int, heldout: bool, tool_share: float, sys_prompt: str) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for k, p in enumerate(DOMAIN.generate(n, seed=seed, heldout=heldout)):
        if p.tools and rng.random() < tool_share:
            msgs = await with_tools(p, k)
            style = "strumenti"
        else:
            text = code_answer(p, tested=False) if p.kind == "codice" else solution_text(p)
            msgs = [{"role": "user", "content": p.question}, {"role": "assistant", "content": text}]
            style = "ragionato"
        rows.append({"id": p.id, "expert": DOMAIN.name, "family": p.family, "style": style, "kind": p.kind,
                     "answer": None if p.kind == "codice" else p.answer, "unit": p.unit, "rel_tol": p.rel_tol,
                     "tests": p.tests, "messages": [{"role": "system", "content": sys_prompt}, *msgs]})
    return rows


def main() -> None:
    global DOMAIN, TOOLS
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default="meccanica", choices=catalog.NAMES)
    ap.add_argument("--n", type=int, default=6000)
    ap.add_argument("--test", type=int, default=400)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--tools", type=float, default=0.7, help="quota di esempi con strumenti")
    ap.add_argument("--out", default=None, help="predefinito: training/data/<disciplina>")
    args = ap.parse_args()
    DOMAIN = catalog.get(args.domain)
    TOOLS = {t.name: t for t in DOMAIN.tools}
    out = Path(args.out or f"training/data/{args.domain}")
    out.mkdir(parents=True, exist_ok=True)
    sp = system_prompt()
    schemas = tool_schemas()
    train = asyncio.run(build(args.n, args.seed, False, args.tools, sp))
    test = asyncio.run(build(args.test, args.seed + 1000, True, args.tools, sp))
    for name, rows in (("sft_train.jsonl", train), ("sft_test.jsonl", test)):
        with open(out / name, "w") as f:
            for r in rows:
                f.write(json.dumps({**r, "tools": schemas}, ensure_ascii=False) + "\n")
    print(f"{len(train)} esempi di addestramento, {len(test)} di test in {out}")


if __name__ == "__main__":
    main()
