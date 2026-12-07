"""Testo per il pre-addestramento continuato (CPT) dell'esperto: corpus della disciplina + "ripasso".

    python training/prepare_cpt.py --domain meccanica --corpus corpus --out training/data/meccanica/cpt \
        --replay-general 0.05 --replay-chat 0.05 --chat training/data/alfred_sft.jsonl

Il ripasso evita che il modello dimentichi il resto mentre impara la meccanica:
- `--replay-general`: quota di testo generale (FineWeb-Edu, scaricato sulla macchina a noleggio con `datasets`);
- `--replay-chat`: quota di conversazioni (le tue, da export_sft.py, e gli esempi svolti di make_sft.py) nel
  formato chat del modello: tiene vivo il "saper conversare" e l'uso dei tool del modello instruct.

Uscita: cpt_train.jsonl e cpt_val.jsonl (campo "text"), più manifest.json con token stimati e i documenti
usati. Con --mark-run <nome> i documenti vengono segnati come usati in quell'addestramento: il conteggio
"token nuovi" del lavoro settimanale riparte da zero.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alfred_agents.experts.corpus import CHARS_PER_TOKEN, CorpusStore  # noqa: E402


def doc_text(row) -> str:
    """Il documento come lo legge il modello: titolo, fonte e testo (la fonte aiuta a ricordare da dove viene)."""
    text = row["text"]
    first = text.lstrip().split("\n", 1)[0].lstrip("# ").strip()
    head = f"# {row['title']}\n" if row["title"] and first != row["title"] else ""
    return f"{head}Fonte: {row['source']} · {row['license']}\n\n{text}"


def general_replay(n_chars: int, seed: int) -> list[str]:
    """Testo generale di qualità (FineWeb-Edu), in streaming: si scarica solo quello che serve."""
    if n_chars <= 0:
        return []
    from datasets import load_dataset
    ds = load_dataset("HuggingFaceFW/fineweb-edu", name="sample-10BT", split="train", streaming=True)
    ds = ds.shuffle(seed=seed, buffer_size=10_000)
    out, tot = [], 0
    for ex in ds:
        out.append(ex["text"])
        tot += len(ex["text"])
        if tot >= n_chars:
            break
    return out


def chat_replay(paths: list[str], n_chars: int, tokenizer_name: str | None, seed: int) -> list[str]:
    """Conversazioni nel formato del modello (chat template); senza tokenizer, un formato <|im_start|> generico."""
    if n_chars <= 0 or not paths:
        return []
    rows = []
    for p in paths:
        with open(p) as f:
            rows += [json.loads(line) for line in f if line.strip()]
    random.Random(seed).shuffle(rows)
    tok = None
    if tokenizer_name:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(tokenizer_name)
    out, tot = [], 0
    for r in rows:
        msgs = r["messages"]
        if tok is not None:
            text = tok.apply_chat_template(msgs, tools=r.get("tools"), tokenize=False)
        else:
            text = "".join(f"<|im_start|>{m['role']}\n{m.get('content') or json.dumps(m.get('tool_calls'))}"
                           f"<|im_end|>\n" for m in msgs)
        out.append(text)
        tot += len(text)
        if tot >= n_chars:
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default="meccanica")
    ap.add_argument("--corpus", default="corpus", help="CORPUS_DIR (con corpus.db)")
    ap.add_argument("--out", default="training/data/meccanica/cpt")
    ap.add_argument("--replay-general", type=float, default=0.05)
    ap.add_argument("--replay-chat", type=float, default=0.05)
    ap.add_argument("--chat", nargs="*", default=[], help="jsonl di conversazioni (export_sft.py, make_sft.py)")
    ap.add_argument("--tokenizer", default=None, help="es. Qwen/Qwen3.5-9B per il chat template esatto")
    ap.add_argument("--only-new", action="store_true", help="solo documenti non usati in addestramenti precedenti")
    ap.add_argument("--val", type=float, default=0.01)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mark-run", default=None, help="segna i documenti come usati in questo addestramento")
    args = ap.parse_args()

    store = CorpusStore(args.corpus)
    rows = list(store.iter_docs(args.domain, only_untrained=args.only_new))
    if not rows:
        sys.exit("Nessun documento: lancia prima scripts/corpus_update.py")
    domain_texts = [doc_text(r) for r in rows]
    dom_chars = sum(len(t) for t in domain_texts)
    # le quote di ripasso sono sul totale finale: dominio = 1 − ripasso
    share_dom = 1 - args.replay_general - args.replay_chat
    total = dom_chars / share_dom
    gen = general_replay(int(total * args.replay_general), args.seed)
    chat = chat_replay(args.chat, int(total * args.replay_chat), args.tokenizer, args.seed)
    items = [("dominio", t) for t in domain_texts] + [("generale", t) for t in gen] + [("chat", t) for t in chat]
    rng = random.Random(args.seed)
    rng.shuffle(items)
    n_val = max(1, int(len(items) * args.val))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, part in (("cpt_val.jsonl", items[:n_val]), ("cpt_train.jsonl", items[n_val:])):
        with open(out / name, "w") as f:
            for kind, t in part:
                f.write(json.dumps({"text": t, "kind": kind}, ensure_ascii=False) + "\n")
    tok = {k: int(sum(len(t) for kk, t in items if kk == k) / CHARS_PER_TOKEN) for k in ("dominio", "generale", "chat")}
    manifest = {"domain": args.domain, "created": int(time.time()), "documenti": len(rows), "token_stimati": tok,
                "quote": {"generale": args.replay_general, "chat": args.replay_chat}, "doc_ids": [r["id"] for r in rows]}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    print(f"Token stimati: {tok} → {out}")
    if args.mark_run:
        n = store.mark_trained(args.domain, args.mark_run, manifest["doc_ids"], notes=f"prepare_cpt {out}")
        print(f"Segnati come usati in '{args.mark_run}': {n:,} token".replace(",", "."))


if __name__ == "__main__":
    main()
