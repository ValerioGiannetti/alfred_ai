"""Pre-addestramento continuato (CPT) a pesi pieni: il modello impara la disciplina dai testi del corpus.

Si lancia su una macchina a noleggio con 2-4 GPU da 80 GB (il 9B a pesi pieni non entra in una 3090):

    accelerate launch --config_file training/fsdp.yaml training/train_cpt.py \
        --model Qwen/Qwen3.5-9B --data training/data/meccanica/cpt --out out/alfred-base-2027-03

Scelte:
- si parte dal modello **instruct** (non dal Base): si tiene quello che Qwen ha già insegnato (conversare,
  usare i tool) e lo si protegge con il ripasso di chat e testo generale preparato da prepare_cpt.py;
- learning rate basso (1e-5) e una sola passata: si aggiunge conoscenza senza stravolgere il modello;
- sequenze "impacchettate" da 4096 token: nessun token sprecato in padding;
- Qwen3.5 è multimodale: se AutoModelForCausalLM non lo carica si usa la classe immagine+testo, si allena
  solo la parte di linguaggio (la parte visiva resta congelata) e si salva intero: vLLM lo serve come prima;
- prima e dopo si misura la perdita sul testo di validazione, separata per tipo (dominio, generale, chat):
  il dominio deve scendere, generale e chat non devono salire troppo (= non ha dimenticato).
"""
from __future__ import annotations

import argparse
import json
import math
from itertools import chain
from pathlib import Path


def load_model(name: str):
    import torch
    from transformers import AutoModelForCausalLM
    try:
        return AutoModelForCausalLM.from_pretrained(name, dtype=torch.bfloat16), "testo"
    except (ValueError, KeyError) as e:
        print(f"AutoModelForCausalLM non adatto ({e}): carico il modello multimodale e congelo la parte visiva")
        from transformers import AutoModelForImageTextToText
        model = AutoModelForImageTextToText.from_pretrained(name, dtype=torch.bfloat16)
        frozen = 0
        for n, p in model.named_parameters():
            if any(k in n for k in ("visual", "vision", "image")):
                p.requires_grad = False
                frozen += p.numel()
        print(f"Parametri visivi congelati: {frozen / 1e6:.0f} M")
        return model, "multimodale"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen3.5-9B")
    ap.add_argument("--data", default="training/data/meccanica/cpt")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seq", type=int, default=4096)
    ap.add_argument("--lr", type=float, default=1e-5)
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--batch", type=int, default=1, help="sequenze per GPU per passo")
    ap.add_argument("--accum", type=int, default=16, help="accumulo: token per aggiornamento = GPU·batch·accum·seq")
    ap.add_argument("--warmup", type=float, default=0.02)
    args = ap.parse_args()

    from datasets import load_dataset
    from transformers import AutoTokenizer, DataCollatorForLanguageModeling, Trainer, TrainingArguments

    tok = AutoTokenizer.from_pretrained(args.model)
    data = Path(args.data)
    raw = load_dataset("json", data_files={"train": str(data / "cpt_train.jsonl"), "val": str(data / "cpt_val.jsonl")})

    def tokenize(batch):
        ids = tok(batch["text"], add_special_tokens=False)["input_ids"]
        return {"input_ids": [x + [tok.eos_token_id] for x in ids]}

    def pack(batch):
        flat = list(chain.from_iterable(batch["input_ids"]))
        n = (len(flat) // args.seq) * args.seq
        blocks = [flat[i:i + args.seq] for i in range(0, n, args.seq)]
        return {"input_ids": blocks, "labels": [b[:] for b in blocks]}

    tokd = raw.map(tokenize, batched=True, remove_columns=["text"], num_proc=8)
    packed = {s: tokd[s].remove_columns(["kind"]).map(pack, batched=True, batch_size=2000, num_proc=8)
              for s in ("train", "val")}
    # validazione per tipo, per misurare cosa impara e cosa dimentica
    val_by_kind = {k: tokd["val"].filter(lambda r, k=k: r["kind"] == k).remove_columns(["kind"])
                   .map(pack, batched=True, batch_size=2000) for k in ("dominio", "generale", "chat")}
    val_by_kind = {k: v for k, v in val_by_kind.items() if len(v) > 0}
    n_tokens = len(packed["train"]) * args.seq
    print(f"Addestramento: {len(packed['train'])} sequenze da {args.seq} token ≈ {n_tokens / 1e6:.0f} M token")

    model, kind = load_model(args.model)
    model.config.use_cache = False
    targs = TrainingArguments(
        output_dir=args.out, num_train_epochs=args.epochs, learning_rate=args.lr, lr_scheduler_type="cosine",
        warmup_ratio=args.warmup, weight_decay=0.01, per_device_train_batch_size=args.batch,
        per_device_eval_batch_size=args.batch, gradient_accumulation_steps=args.accum, bf16=True,
        gradient_checkpointing=True, logging_steps=10, eval_strategy="steps", eval_steps=200, save_steps=500,
        save_total_limit=2, report_to="none", dataloader_num_workers=4)
    collator = DataCollatorForLanguageModeling(tok, mlm=False)
    trainer = Trainer(model=model, args=targs, train_dataset=packed["train"], eval_dataset=packed["val"],
                      data_collator=collator)

    def losses(tag: str) -> dict:
        out = {}
        for k, ds in val_by_kind.items():
            loss = trainer.evaluate(eval_dataset=ds, metric_key_prefix=f"{tag}_{k}")[f"{tag}_{k}_loss"]
            out[k] = {"loss": loss, "perplessita": math.exp(min(loss, 20))}
        return out

    before = losses("prima")
    trainer.train()
    after = losses("dopo")
    trainer.save_model(args.out)
    tok.save_pretrained(args.out)
    if kind == "multimodale":
        try:
            from transformers import AutoProcessor
            AutoProcessor.from_pretrained(args.model).save_pretrained(args.out)
        except Exception as e:  # noqa: BLE001
            print(f"Processor non salvato ({e}): copialo dal modello di partenza")
    report = {"modello": args.model, "tipo": kind, "token": n_tokens, "prima": before, "dopo": after}
    Path(args.out, "cpt_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    for k in after:
        delta = after[k]["loss"] - before[k]["loss"]
        verdict = "impara" if k == "dominio" and delta < 0 else ("ok" if delta < 0.05 else "ATTENZIONE: dimentica")
        print(f"{k:9s} perdita {before[k]['loss']:.3f} → {after[k]['loss']:.3f}  ({verdict})")


if __name__ == "__main__":
    main()
