"""Banco di prova: un modello candidato (es. un adattatore LoRA su vLLM) contro le risposte di riferimento.

    python scripts/eval_experts.py --expert cuoco --model cuoco --url http://server-casa:8000/v1
    python scripts/eval_experts.py --expert cuoco --model cuoco --limit 50 --out report_cuoco.json

Legge data/sft/<esperto>/test.jsonl (scritto da export_sft.py) e fa due prove, SENZA eseguire nessun tool:
1. risposta finale: il candidato vede la conversazione con i risultati dei tool già ottenuti e scrive la risposta
   finale; un giudice (il modello Groq di Alfred) la confronta con quella di riferimento due volte, scambiando
   le posizioni A/B per togliere la preferenza per la prima posizione → vince / pari / perde;
2. prima azione: il candidato vede la conversazione fino alla prima risposta, con gli stessi tool dell'esperto;
   si controlla se chiama lo stesso tool del riferimento (o nessun tool quando il riferimento non ne chiama).
Esito: SUPERATO se vince o pareggia almeno il 50% dei casi e sceglie il tool giusto almeno 9 volte su 10.
Solo allora l'esperto si mette in EXPERT_MODELS.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.sft import (JUDGE_PROMPT, Gate, combine, judge_input, parse_verdict,  # noqa: E402
                               split_final, split_first_action)


def to_lc(msgs: list[dict]):
    """Formato chat OpenAI → messaggi LangChain (per invocare i modelli)."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    out = []
    for m in msgs:
        if m["role"] == "system":
            out.append(SystemMessage(content=m["content"]))
        elif m["role"] == "user":
            out.append(HumanMessage(content=m["content"]))
        elif m["role"] == "assistant":
            calls = [{"id": c["id"], "name": c["function"]["name"], "args": json.loads(c["function"]["arguments"] or "{}")}
                     for c in m.get("tool_calls") or []]
            out.append(AIMessage(content=m.get("content") or "", tool_calls=calls))
        elif m["role"] == "tool":
            out.append(ToolMessage(content=m["content"], tool_call_id=m.get("tool_call_id") or "x"))
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expert", required=True)
    ap.add_argument("--model", required=True, help="nome del modello/adattatore sul server candidato")
    ap.add_argument("--url", default="", help="endpoint OpenAI-compatibile (default: LOCAL_LLM_URL)")
    ap.add_argument("--data", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    from langchain_groq import ChatGroq
    from langchain_openai import ChatOpenAI
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools

    s = Settings()
    data = Path(args.data) if args.data else Path(s.db_path).parent / "sft" / args.expert / "test.jsonl"
    cases = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        cases = cases[:args.limit]
    cand = ChatOpenAI(base_url=args.url or s.local_llm_url, api_key=s.local_llm_key, model=args.model,
                      temperature=0.2, timeout=120, max_retries=1)
    judge = ChatGroq(model=s.model, temperature=0, max_tokens=300)
    reg = SkillRegistry(s.skills_dir)
    tools = build_tools(reg).get(args.expert, [])          # solo gli schemi: nessun tool viene eseguito
    cand_tools = cand.bind_tools(tools) if tools else cand

    from langchain_core.messages import HumanMessage, SystemMessage
    wins = ties = losses = tool_ok = tool_n = 0
    details = []
    t0 = time.perf_counter()
    for i, case in enumerate(cases, 1):
        msgs = case["messages"]
        # 1. risposta finale
        conv, ref = split_final(msgs)
        got = (await cand.ainvoke(to_lc(conv))).content or ""
        v1 = parse_verdict((await judge.ainvoke([SystemMessage(content=JUDGE_PROMPT),
                                                 HumanMessage(content=judge_input(conv, got, ref))])).content)
        v2 = parse_verdict((await judge.ainvoke([SystemMessage(content=JUDGE_PROMPT),
                                                 HumanMessage(content=judge_input(conv, ref, got))])).content)
        outcome = combine(v1, v2)
        wins, ties, losses = wins + (outcome == "win"), ties + (outcome == "tie"), losses + (outcome == "loss")
        # 2. prima azione
        prefix, ref_tool = split_first_action(msgs)
        if tools:
            first = await cand_tools.ainvoke(to_lc(prefix))
            got_tool = first.tool_calls[0]["name"] if getattr(first, "tool_calls", None) else None
            tool_n += 1
            tool_ok += got_tool == ref_tool
        else:
            got_tool = None
        details.append({"id": case.get("meta", {}).get("id"), "outcome": outcome, "ref_tool": ref_tool,
                        "got_tool": got_tool, "answer": got[:1500]})
        print(f"[{i}/{len(cases)}] {outcome:4}  tool rif={ref_tool} cand={got_tool}")

    n = len(cases)
    gate = Gate()
    passed = gate.passed(wins, ties, n, tool_ok, tool_n)
    summary = {"expert": args.expert, "model": args.model, "cases": n, "win": wins, "tie": ties, "loss": losses,
               "win_or_tie": round((wins + ties) / n, 3) if n else 0,
               "tool_accuracy": round(tool_ok / tool_n, 3) if tool_n else None, "passed": passed,
               "seconds": round(time.perf_counter() - t0)}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("SUPERATO: puoi aggiungerlo a EXPERT_MODELS" if passed else
          "NON superato: resta su Groq (più dati, più epoche, o un modello base più grande)")
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "details": details}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
