"""Aggiorna il corpus e la biblioteca degli esperti.

    python scripts/corpus_update.py                       # tutte le discipline, una volta
    python scripts/corpus_update.py --domain meccanica --sources miei,wikipedia
    python scripts/corpus_update.py --loop                # servizio: una volta a settimana (docker compose)
    python scripts/corpus_update.py --status              # stato senza scaricare niente
    python scripts/corpus_update.py --no-index            # solo corpus, senza Qdrant
    python scripts/corpus_update.py --index-only          # niente download: mette in biblioteca ciò che manca

Variabili: CORPUS_DIR, QDRANT_URL, EMBED_DENSE_MODEL, CORPUS_CONTACT (email nello User-Agent), RETRAIN_MIN_TOKENS,
RETRAIN_MIN_DAYS, CORPUS_EVERY_DAYS, ARXIV_SINCE.

Primo riempimento (una volta, può durare ore: arXiv chiede pause di 3 s tra le richieste):
    python scripts/corpus_update.py --domain meccanica --arxiv-since 2021-01-01 \
        --limit arxiv=3000 --limit wikipedia=3000
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alfred_agents.experts import domains  # noqa: E402
from alfred_agents.experts.corpus import CorpusStore, read_status  # noqa: E402
from alfred_agents.experts.sources import ALL_SOURCES  # noqa: E402
from alfred_agents.experts.update import run_update  # noqa: E402

log = logging.getLogger("corpus")


async def make_library():
    url = os.getenv("QDRANT_URL")
    if not url:
        log.warning("QDRANT_URL non impostato: aggiorno solo il corpus, senza biblioteca")
        return None
    from qdrant_client import AsyncQdrantClient

    from alfred_agents.experts.library import ExpertLibrary
    from alfred_agents.memory import FastEmbedder
    embedder = await asyncio.to_thread(
        FastEmbedder, os.getenv("EMBED_DENSE_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"))
    client = AsyncQdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY") or None, timeout=60)
    return ExpertLibrary(client, embedder)


async def once(args) -> None:
    root = os.getenv("CORPUS_DIR", "corpus")
    store = CorpusStore(root)
    names = [args.domain] if args.domain else list(domains.DOMAINS)
    if args.status:
        for n in names:
            print(json.dumps(read_status(root, n) or {"disciplina": n, "stato": "mai aggiornato"}, ensure_ascii=False,
                             indent=2))
        return
    library = None if args.no_index else await make_library()
    if args.arxiv_since:
        ALL_SOURCES["arxiv"].since = args.arxiv_since
    srcs = [ALL_SOURCES[s] for s in args.sources.split(",")] if args.sources else None
    if args.index_only:
        srcs = []      # niente download: solo i documenti già nel corpus che mancano dalla biblioteca
    limits = {k: int(v) for k, v in (x.split("=", 1) for x in args.limit)}
    for n in names:
        status = await run_update(store, domains.get(n), library, sources=srcs, limits=limits,
                                  contact=os.getenv("CORPUS_CONTACT", ""),
                                  min_tokens=int(os.getenv("RETRAIN_MIN_TOKENS", "5000000")),
                                  min_days=int(os.getenv("RETRAIN_MIN_DAYS", "60")))
        log.info("%s: %s documenti, %s token (%s nuovi). Riaddestrare: %s (%s)", n, status["documenti"],
                 status["token"], status["nuovi_token"], status["riaddestrare"], status["motivo"])
        print(json.dumps(status["fonti"], ensure_ascii=False))
    store.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain")
    ap.add_argument("--sources", help="elenco separato da virgole: " + ",".join(ALL_SOURCES))
    ap.add_argument("--loop", action="store_true", help="ripete ogni CORPUS_EVERY_DAYS giorni (predefinito 7)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--no-index", action="store_true")
    ap.add_argument("--index-only", action="store_true", help="non scarica: completa solo la biblioteca")
    ap.add_argument("--limit", action="append", default=[], help="es. --limit arxiv=3000 (documenti per fonte)")
    ap.add_argument("--arxiv-since", help="primo giro di arXiv da questa data (AAAA-MM-GG)")
    args = ap.parse_args()
    if not args.loop:
        asyncio.run(once(args))
        return
    every = float(os.getenv("CORPUS_EVERY_DAYS", "7")) * 86400
    stamp = Path(os.getenv("CORPUS_DIR", "corpus")) / ".ultimo_giro"
    while True:
        last = float(stamp.read_text()) if stamp.exists() else 0
        if time.time() - last >= every:
            try:
                asyncio.run(once(args))
            except Exception:  # noqa: BLE001 — il servizio non deve morire per un giro andato male
                log.exception("Aggiornamento non riuscito: riprovo al prossimo giro")
            stamp.write_text(str(time.time()))
        time.sleep(3600)


if __name__ == "__main__":
    main()
