"""Taratura dello smistamento per significato sui dati veri (sul server, dentro il container).

    docker compose exec alfred python scripts/semantic_router_check.py

Per ogni frase di esempio (skill di Alfred, seme, frasi imparate) la toglie dalla banca e controlla dove la
manderebbe il confronto per significato, a varie soglie: quante giuste, quante sbagliate, quante lasciate ad
Alfred. Poi prova le frasi dei casi del router (scripts/router_cases.py) se ci sono. Serve a scegliere
ROUTER_SEMANTIC_THRESHOLD e ROUTER_SEMANTIC_MARGIN: meglio poche correzioni giuste che tante sbagliate.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.memory import FastEmbedder  # noqa: E402
from alfred_agents.semantic_router import NONE, decide, jsonl_examples, skill_examples  # noqa: E402
from alfred_agents.skills import SkillRegistry  # noqa: E402


async def main() -> None:
    s = Settings()
    experts = set(SkillRegistry(s.skills_dir).experts)
    ex = (skill_examples(s.skills_dir / "alfred" / "SKILL.md", experts)
          + jsonl_examples(ROOT / "alfred_agents" / "data" / "router_seed.jsonl", experts)
          + jsonl_examples(Path(s.db_path).parent / "router_seed_learned.jsonl", experts))
    print(f"{len(ex)} frasi di esempio, {len({e.expert for e in ex})} etichette (compreso '{NONE}')")
    emb = FastEmbedder(s.dense_model)
    vec = np.asarray(await emb.dense([e.text for e in ex]), dtype=np.float32)
    vec /= np.linalg.norm(vec, axis=1, keepdims=True)
    sims = vec @ vec.T
    print(f"{'soglia':>6} {'margine':>7} {'giuste':>6} {'sbagliate':>9} {'ad Alfred':>9}  (solo frasi con esperto)")
    for thr in (0.5, 0.55, 0.6, 0.62, 0.65, 0.7, 0.75):
        for margin in (0.03, 0.06, 0.1):
            ok = wrong = none = false_alarm = 0
            for i, e in enumerate(ex):
                row = sims[i].copy()
                row[i] = -1                       # la frase non vede sé stessa
                m = decide(ex, row, thr, margin)
                if e.expert == NONE:
                    false_alarm += m is not None
                elif m is None:
                    none += 1
                elif e.expert in m.experts:
                    ok += 1
                else:
                    wrong += 1
            print(f"{thr:>6.2f} {margin:>7.2f} {ok:>6} {wrong:>9} {none:>9}  "
                  f"chiacchiere mandate a un esperto: {false_alarm}")


if __name__ == "__main__":
    asyncio.run(main())
