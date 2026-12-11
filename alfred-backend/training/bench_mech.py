"""Banco di prova dell'esperto di meccanica: problemi con frasi mai viste in addestramento, risposte controllate
dal codice. Si misura su un modello servito da vLLM (o qualsiasi API compatibile OpenAI).

    python training/bench_mech.py --url http://100.101.102.103:8000/v1 --key $VLLM_API_KEY \
        --models base,meccanica --n 300 --tools --out bench-2027-03.json

Modalità:
- senza strumenti: misura il ragionamento puro (quello che migliora il rinforzo);
- --tools: il modello può chiamare gli strumenti veri dell'esperto (beam_calc, calc…) come in produzione;
  è il numero che conta per decidere.

Regola per passare in produzione: il candidato deve superare il modello di partenza di almeno --margin punti
(predefinito 5) nella stessa modalità e non scendere sotto di lui in nessuna famiglia di problemi di più di 10.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alfred_agents.experts import catalog  # noqa: E402

DOMAIN = catalog.get("meccanica")
SYSTEM = DOMAIN.system
TOOLS = {t.name: t for t in DOMAIN.tools if t.name not in ("library_search", "library_status")}


def set_domain(name: str) -> None:
    global DOMAIN, SYSTEM, TOOLS
    DOMAIN = catalog.get(name)
    SYSTEM = DOMAIN.system
    TOOLS = {t.name: t for t in DOMAIN.tools if t.name not in ("library_search", "library_status")}


def schemas() -> list[dict]:
    from langchain_core.utils.function_calling import convert_to_openai_tool
    return [convert_to_openai_tool(t) for t in TOOLS.values()]


async def solve(client, model: str, question: str, use_tools: bool, max_turns: int = 6) -> tuple[str, int]:
    msgs = [{"role": "system", "content": SYSTEM + (" Usa gli strumenti per ogni numero." if use_tools else "")},
            {"role": "user", "content": question}]
    calls = 0
    for _ in range(max_turns):
        kw = {"tools": schemas()} if use_tools else {}
        r = await client.chat.completions.create(model=model, messages=msgs, temperature=0, max_tokens=2048,
                                                 extra_body={"chat_template_kwargs": {"enable_thinking": False}}, **kw)
        m = r.choices[0].message
        if not use_tools or not m.tool_calls:
            return m.content or "", calls
        msgs.append({"role": "assistant", "content": m.content or "",
                     "tool_calls": [tc.model_dump() for tc in m.tool_calls]})
        for tc in m.tool_calls:
            calls += 1
            tool = TOOLS.get(tc.function.name)
            try:
                args = json.loads(tc.function.arguments or "{}")
                out = await tool.ainvoke(args) if tool else f"strumento sconosciuto: {tc.function.name}"
            except Exception as e:  # noqa: BLE001 — l'errore torna al modello, come in produzione
                out = f"Errore: {e}"
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": str(out)})
    return "", calls


async def run_model(client, model, problems, use_tools, concurrency):
    sem = asyncio.Semaphore(concurrency)
    results = []

    async def one(p):
        async with sem:
            t0 = time.time()
            try:
                text, calls = await solve(client, model, p.question, use_tools)
            except Exception as e:  # noqa: BLE001
                text, calls = f"ERRORE: {e}", 0
            if p.kind == "codice":
                r = await asyncio.to_thread(catalog.reward_for, p, text)
                chk = {"ok": r >= 1.0, "parsed": catalog.extract_code(text) is not None, "value": r}
            else:
                from alfred_agents.experts.verify import check_answer
                chk = check_answer(text, p.answer, p.unit, p.rel_tol)
            results.append({"id": p.id, "family": p.family, "lang": p.lang, "ok": chk["ok"], "parsed": chk["parsed"],
                            "value": chk["value"], "expected": None if p.kind == "codice" else p.answer,
                            "unit": p.unit, "tool_calls": calls, "seconds": round(time.time() - t0, 1),
                            "answer_tail": text[-300:]})

    await asyncio.gather(*(one(p) for p in problems))
    return results


def summarize(results: list[dict]) -> dict:
    fam = defaultdict(lambda: [0, 0])
    for r in results:
        fam[r["family"]][0] += r["ok"]
        fam[r["family"]][1] += 1
    acc = sum(r["ok"] for r in results) / max(1, len(results))
    return {"accuratezza": round(100 * acc, 1),
            "formato_ok": round(100 * sum(r["parsed"] for r in results) / max(1, len(results)), 1),
            "per_famiglia": {k: round(100 * a / n, 1) for k, (a, n) in sorted(fam.items())}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default="meccanica", choices=catalog.NAMES)
    ap.add_argument("--url", required=True)
    ap.add_argument("--key", default="EMPTY")
    ap.add_argument("--models", required=True, help="nomi serviti da vLLM: il primo è il riferimento")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=2027)
    ap.add_argument("--tools", action="store_true")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--margin", type=float, default=5.0)
    ap.add_argument("--out", default=None, help="predefinito: bench_<disciplina>.json")
    args = ap.parse_args()
    set_domain(args.domain)
    args.out = args.out or f"bench_{args.domain}.json"

    from openai import AsyncOpenAI
    client = AsyncOpenAI(base_url=args.url, api_key=args.key, timeout=180)
    problems = DOMAIN.generate(args.n, seed=args.seed, heldout=True)
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    report = {"n": len(problems), "strumenti": args.tools, "modelli": {}}
    for m in models:
        res = asyncio.run(run_model(client, m, problems, args.tools, args.concurrency))
        report["modelli"][m] = {**summarize(res), "risultati": res}
        print(f"{m:30s} accuratezza {report['modelli'][m]['accuratezza']:5.1f}%  "
              f"formato {report['modelli'][m]['formato_ok']:5.1f}%")
    if len(models) > 1:
        ref, cand = report["modelli"][models[0]], report["modelli"][models[-1]]
        gain = cand["accuratezza"] - ref["accuratezza"]
        worst = min((cand["per_famiglia"][f] - ref["per_famiglia"].get(f, 0), f) for f in cand["per_famiglia"])
        ok = gain >= args.margin and worst[0] >= -10
        report["verdetto"] = {"guadagno_punti": round(gain, 1), "famiglia_peggiore": worst[1],
                              "scarto_peggiore": round(worst[0], 1), "superato": ok}
        print(("SUPERATO" if ok else "NON SUPERATO") + f": +{gain:.1f} punti, famiglia peggiore {worst[1]} "
              f"({worst[0]:+.1f})")
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
