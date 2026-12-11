"""Rinforzo con risposte verificabili (GRPO): l'esperto prova a risolvere problemi, il codice controlla il
risultato e premia solo le risposte giuste.

    python training/train_grpo.py --model out/alfred-base-2027-03 --sft-adapter lora/meccanica-sft \
        --out lora/meccanica-2027-03 --steps 600

- I problemi vengono da problems.py (frasi di addestramento; quelle riservate restano al banco di prova) e
  sono sempre nuovi: il modello non può impararli a memoria.
- Premio: 1 se il risultato è giusto entro l'1,5%, 0,1 se c'è almeno una "Risposta:" leggibile, 0 altrimenti.
- Si allena un adattatore LoRA (rango 32) sopra il modello ingegnere: con 9B in bf16 serve una GPU da 48-80 GB
  (A100/H100 a noleggio); sulla 3090 solo con Unsloth in 4 bit (--unsloth), più lento.
- Si parte dall'adattatore SFT (--sft-adapter) se c'è: il rinforzo funziona meglio su un modello che sa già
  impostare la soluzione e chiudere con "Risposta:".

Qui il modello ragiona senza strumenti (il rinforzo con chiamate ai tool richiede un ambiente a più passi):
migliora il ragionamento fisico, mentre l'uso degli strumenti lo insegna lo SFT.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alfred_agents.experts import catalog  # noqa: E402


def dataset(n: int, seed: int, domain: str = "meccanica"):
    from datasets import Dataset
    d = catalog.get(domain)
    rows = []
    for p in d.generate(n, seed=seed):
        rows.append({"prompt": [{"role": "system", "content": d.system}, {"role": "user", "content": p.question}],
                     "answer": 0.0 if p.kind == "codice" else p.answer, "unit": p.unit, "rel_tol": p.rel_tol,
                     "family": p.family, "kind": p.kind, "tests": p.tests})
    return Dataset.from_list(rows)


def correctness(completions, answer, unit, rel_tol, kind=None, tests=None, **_):
    """Premio verificabile: numeri con pint e tolleranza, codice con i test nella sandbox."""
    out = []
    kind = kind or ["numero"] * len(completions)
    tests = tests or [[]] * len(completions)
    for c, a, u, t, k, ts in zip(completions, answer, unit, rel_tol, kind, tests):
        text = c[-1]["content"] if isinstance(c, list) else str(c)
        out.append(catalog.reward_for({"kind": k, "answer": a, "unit": u, "rel_tol": t, "tests": ts}, text))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default="meccanica", choices=catalog.NAMES)
    ap.add_argument("--model", required=True, help="modello ingegnere (uscita di train_cpt.py) o il base")
    ap.add_argument("--sft-adapter", default=None, help="adattatore LoRA dello SFT da cui partire")
    ap.add_argument("--out", required=True)
    ap.add_argument("--steps", type=int, default=600)
    ap.add_argument("--n", type=int, default=20000, help="problemi generati (ne servono più dei passi)")
    ap.add_argument("--generations", type=int, default=8, help="risposte per problema confrontate tra loro")
    ap.add_argument("--lr", type=float, default=5e-6)
    ap.add_argument("--vllm", action="store_true", help="generazione veloce con vLLM (consigliato)")
    ap.add_argument("--unsloth", action="store_true", help="4 bit con Unsloth, per una GPU da 24 GB")
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    from peft import LoraConfig
    from trl import GRPOConfig, GRPOTrainer

    ds = dataset(args.n, args.seed, args.domain)
    model = args.model
    peft_config = LoraConfig(r=32, lora_alpha=64, lora_dropout=0.0, target_modules="all-linear",
                             task_type="CAUSAL_LM")
    if args.unsloth:
        from unsloth import FastLanguageModel
        model, _tok = FastLanguageModel.from_pretrained(args.model, max_seq_length=2048, load_in_4bit=True)
        model = FastLanguageModel.get_peft_model(model, r=32, lora_alpha=64, target_modules="all-linear")
        peft_config = None
    elif args.sft_adapter:
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM
        base = AutoModelForCausalLM.from_pretrained(args.model, dtype=torch.bfloat16)
        model = PeftModel.from_pretrained(base, args.sft_adapter, is_trainable=True)
        peft_config = None

    cfg = GRPOConfig(
        output_dir=args.out, max_steps=args.steps, learning_rate=args.lr, lr_scheduler_type="cosine",
        warmup_ratio=0.03, per_device_train_batch_size=args.generations, gradient_accumulation_steps=4,
        num_generations=args.generations, max_completion_length=1024, temperature=1.0, beta=0.0, bf16=True,
        gradient_checkpointing=True, logging_steps=5, save_steps=100, save_total_limit=3, report_to="none",
        use_vllm=args.vllm, seed=args.seed)
    trainer = GRPOTrainer(model=model, reward_funcs=[correctness], args=cfg, train_dataset=ds,
                          peft_config=peft_config)
    trainer.train()
    trainer.save_model(args.out)
    print(f"Adattatore salvato in {args.out}: ora il banco di prova (training/bench_mech.py)")


if __name__ == "__main__":
    main()
