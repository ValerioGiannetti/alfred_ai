"""Addestra il router locale di Alfred (alfred_agents/router_model.py) e dice quanto è bravo.

    docker exec alfred_backend python scripts/train_router.py             # addestra, misura, salva
    docker exec alfred_backend python scripts/train_router.py --report    # solo: come va in shadow
    docker exec alfred_backend python scripts/train_router.py --no-embed  # solo n-grammi (senza FastEmbed)

Dati:
  1. seme scritto a mano (alfred_agents/data/router_seed.jsonl) ed esempi della skill di Alfred;
  2. decisioni del router LLM registrate in router_log (il modello grande fa da insegnante; si escludono le
     risposte brevi a una domanda, che dipendono dalla conversazione).
Misura:
  - validazione incrociata a 5 parti sui dati di addestramento;
  - prova sui casi di scripts/router_cases.py, tenuti FUORI dall'addestramento: accuratezza su tutti i casi e,
    quello che conta per ROUTER_LOCAL=on, quanti casi decide da solo (copertura) e con che precisione.
Il modello salvato alla fine usa anche i casi di prova (più dati), solo se la prova ha superato la soglia.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.router_model import (NONE_LABEL, RouterLog, RouterModel, decide, features,  # noqa: E402
                                        normalize, train_logreg)
from alfred_agents.skills import SkillRegistry  # noqa: E402
from router_cases import CASES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "alfred_agents" / "data" / "router_seed.jsonl"
MIN_HOLDOUT_PRECISION = 0.95   # precisione minima quando decide da solo, sui casi di prova…
MIN_CV_PRECISION = 0.92        # …e nella validazione incrociata: altrimenti il modello non si salva


def ok(pred: list[str], case: dict) -> bool:
    return sorted(pred) in [sorted(case["exp"])] + [sorted(a) for a in case.get("alt", [])]


def skill_examples(skills_dir: Path, experts: set[str]) -> list[dict]:
    """Le frasi di esempio della skill di Alfred ('  - agenda: "…", "…"')."""
    out = []
    for line in (skills_dir / "alfred" / "SKILL.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s+-\s+([a-z_]+):\s+(.+)$", line)
        if m and m.group(1) in experts:
            for q in re.findall(r'"([^"]{4,200})"', m.group(2)):
                out.append({"text": q, "experts": [m.group(1)], "src": "skill"})
    return out


async def load_data(settings: Settings, experts: set[str], eval_texts: set[str]) -> list[dict]:
    data = [{**json.loads(line), "src": "seed"} for line in SEED.read_text(encoding="utf-8").splitlines() if line.strip()]
    learned = Path(settings.db_path).parent / "router_seed_learned.jsonl"   # dalla revisione notturna (review.py)
    if learned.exists():
        data += [{**json.loads(line), "src": "learned"} for line in learned.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
    data += skill_examples(settings.skills_dir, experts)
    rows = await read_log(settings)
    latest: dict[str, dict] = {}
    for r in rows:   # l'ultima decisione del modello grande per ogni testo
        if r["source"] == "llm" and not r["after_question"]:
            latest[normalize(r["text"])] = {"text": r["text"], "experts": r["experts"], "src": "log"}
    for r in rows:   # gli ingaggi di Alfred correggono il modello grande: valgono di più e vincono
        if r["source"] == "correction":
            latest[normalize(r["text"])] = {"text": r["text"], "experts": r["experts"], "src": "correction"}
    data += latest.values()
    seen, clean = set(), []
    for d in data:
        key = normalize(d["text"])
        d["experts"] = [e for e in d["experts"] if e in experts]
        if key in seen or key in eval_texts or len(key.split()) < 2:
            continue
        seen.add(key)
        clean.append(d)
    return clean


async def read_log(settings: Settings) -> list[dict]:
    import aiosqlite
    if not Path(settings.db_path).is_file():
        return []
    async with aiosqlite.connect(settings.db_path) as db:
        rl = RouterLog(db)
        await rl.setup()
        return await rl.rows()


def matrix(data: list[dict], labels: list[str]) -> np.ndarray:
    y = np.zeros((len(data), len(labels)), dtype=np.float32)
    for i, d in enumerate(data):
        for e in d["experts"] or [NONE_LABEL]:
            y[i, labels.index(e)] = 1
    return y


WEIGHT = {"seed": 1.0, "skill": 1.0, "log": 0.7, "eval": 1.0, "learned": 1.0, "correction": 1.0}


def fit(x, data, labels):
    w = np.array([WEIGHT[d["src"]] for d in data], dtype=np.float32)
    return train_logreg(x, matrix(data, labels), w)


def score(labels, w, b, x, cases, threshold):
    p = 1 / (1 + np.exp(-(x @ w + b)))
    right = covered = covered_right = 0
    errors = []
    for i, c in enumerate(cases):
        pred = decide(labels, p[i], threshold, 0.9, c["text"])
        good = ok(pred.experts, c)
        right += good
        if pred.confident:
            covered += 1
            covered_right += good
            if not good:
                errors.append((c["text"], pred.experts, c["exp"], pred.confidence))
    n = len(cases)
    return {"acc": right / n, "coverage": covered / n, "precision": covered_right / covered if covered else 1.0,
            "errors": errors}


async def report(settings: Settings) -> None:
    rows = [r for r in await read_log(settings) if r["local_experts"] is not None and r["source"] == "llm"]
    if not rows:
        print("Nessun confronto registrato: serve ROUTER_LOCAL=shadow con un modello addestrato.")
        return
    agree = sum(sorted(r["local_experts"]) == sorted(r["experts"]) for r in rows)
    conf = [r for r in rows if r["local_confident"]]
    agree_c = sum(sorted(r["local_experts"]) == sorted(r["experts"]) for r in conf)
    print(f"Decisioni confrontate: {len(rows)} · accordo con il modello grande {agree / len(rows):.1%}")
    if conf:
        print(f"Quando il router locale è sicuro ({len(conf) / len(rows):.0%} dei messaggi): accordo "
              f"{agree_c / len(conf):.1%}")
        print("→ con ROUTER_LOCAL=on queste chiamate al modello grande si risparmiano.")
        for r in [r for r in conf if sorted(r["local_experts"]) != sorted(r["experts"])][-10:]:
            print(f"   disaccordo: «{r['text'][:70]}» locale={r['local_experts'] or ['alfred']} "
                  f"grande={r['experts'] or ['alfred']}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="solo il confronto shadow dal registro")
    ap.add_argument("--no-embed", action="store_true", help="solo n-grammi di caratteri")
    ap.add_argument("--dry-run", action="store_true", help="misura senza salvare")
    args = ap.parse_args()
    settings = Settings()
    if args.report:
        await report(settings)
        return
    registry = SkillRegistry(settings.skills_dir)
    experts = set(registry.experts)
    labels = sorted(experts) + [NONE_LABEL]
    eval_texts = {normalize(c["text"]) for c in CASES}
    data = await load_data(settings, experts, eval_texts)
    print(f"Esempi: {len(data)} " + str(dict(Counter(d['src'] for d in data))) + f" · etichette {len(labels)}")

    embed, use_embed = None, False
    if not args.no_embed:
        try:
            from fastembed import TextEmbedding
            model = TextEmbedding(settings.dense_model)
            async def embed(texts):  # noqa: E306
                return await asyncio.to_thread(lambda: [v.tolist() for v in model.embed(texts)])
            use_embed = True
        except Exception as e:  # noqa: BLE001
            print(f"Embedding non disponibili ({type(e).__name__}): uso solo gli n-grammi")
    x = await features([d["text"] for d in data], embed, use_embed)
    xe = await features([c["text"] for c in CASES], embed, use_embed)

    # validazione incrociata
    rng = np.random.default_rng(7)
    idx = rng.permutation(len(data))
    folds = np.array_split(idx, 5)
    cv = []
    for k in range(5):
        test = folds[k]
        train = np.concatenate([folds[j] for j in range(5) if j != k])
        w, b = fit(x[train], [data[i] for i in train], labels)
        cases = [{"text": data[i]["text"], "exp": data[i]["experts"]} for i in test]
        cv.append(score(labels, w, b, x[test], cases, settings.router_threshold))
    cv_precision = float(np.mean([c["precision"] for c in cv]))
    print(f"Validazione incrociata: accuratezza {np.mean([c['acc'] for c in cv]):.1%} · "
          f"copertura {np.mean([c['coverage'] for c in cv]):.1%} · "
          f"precisione quando decide da solo {np.mean([c['precision'] for c in cv]):.1%}")

    # casi di prova tenuti fuori
    t0 = time.perf_counter()
    w, b = fit(x, data, labels)
    s = score(labels, w, b, xe, CASES, settings.router_threshold)
    print(f"Casi di prova ({len(CASES)}, mai visti): accuratezza {s['acc']:.1%} · decide da solo "
          f"{s['coverage']:.1%} · precisione {s['precision']:.1%}  [addestramento {time.perf_counter() - t0:.1f}s]")
    for text, pred, exp, conf in s["errors"]:
        print(f"   ✗ «{text[:70]}» → {pred or ['alfred']} ({conf:.2f}), atteso {exp or ['alfred']}")

    if args.dry_run:
        return
    ready = s["precision"] >= MIN_HOLDOUT_PRECISION and cv_precision >= MIN_CV_PRECISION
    full = data + [{"text": c["text"], "experts": c["exp"], "src": "eval"} for c in CASES]
    xf = np.vstack([x, xe])
    w, b = fit(xf, full, labels)
    RouterModel(labels, w, b, use_embed, settings.dense_model if use_embed else None, {
        "examples": len(full), "trained": time.strftime("%Y-%m-%d %H:%M"),
        "holdout": {k: round(v, 4) for k, v in s.items() if k != "errors"}, "cv_precision": round(cv_precision, 4),
        "threshold": settings.router_threshold, "ready": ready,
    }).save(settings.router_model_path)
    print(f"Salvato in {settings.router_model_path}: Alfred lo ricarica da solo al prossimo messaggio.")
    if ready:
        print("Pronto per ROUTER_LOCAL=on: deciderà da solo i messaggi in cui è sicuro.")
    else:
        print(f"Per ora solo shadow: quando decide da solo deve azzeccare almeno il {MIN_HOLDOUT_PRECISION:.0%} dei "
              f"casi di prova e il {MIN_CV_PRECISION:.0%} in validazione incrociata. Anche con ROUTER_LOCAL=on "
              "resta in osservazione; riaddestralo quando il registro ha più decisioni.")


if __name__ == "__main__":
    asyncio.run(main())
