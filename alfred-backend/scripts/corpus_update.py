"""Aggiorna il corpus e la biblioteca degli esperti.

    python scripts/corpus_update.py                       # tutte le discipline, una volta
    python scripts/corpus_update.py --domain meccanica --sources miei,wikipedia
    python scripts/corpus_update.py --loop                # servizio: una volta a settimana (docker compose)
    python scripts/corpus_update.py --status              # stato senza scaricare niente
    python scripts/corpus_update.py --no-index            # solo corpus, senza Qdrant
    python scripts/corpus_update.py --index-only          # niente download: mette in biblioteca ciò che manca

Variabili: CORPUS_DIR, QDRANT_URL, EMBED_DENSE_MODEL, CORPUS_CONTACT (email nello User-Agent), RETRAIN_MIN_TOKENS,
RETRAIN_MIN_DAYS, CORPUS_EVERY_DAYS, ARXIV_SINCE, CORPUS_HOURS (predefinito "2-6": il giro parte solo di notte),
CORPUS_EMBED_BATCH (8) e CORPUS_EMBED_THREADS (2): memoria e CPU del calcolo dei vettori.

Memoria (docs/CORPUS_MEMORIA.md): con --loop ogni giro gira in un PROCESSO FIGLIO a priorità bassa. Il modello di
embedding (~1 GB) e la memoria del motore ONNX esistono solo durante il giro e alla fine tornano al sistema; tra un
giro e l'altro il servizio resta di poche decine di MB.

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
        FastEmbedder, os.getenv("EMBED_DENSE_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"),
        batch_size=int(os.getenv("CORPUS_EMBED_BATCH", "8")),
        threads=int(os.getenv("CORPUS_EMBED_THREADS", "2")) or None)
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


def in_hours(hour: int, spec: str) -> bool:
    """"2-6" = dalle 2:00 alle 5:59; "22-4" attraversa la mezzanotte; "" o "0-24" = sempre."""
    try:
        a, b = (int(x) for x in (spec or "0-24").split("-", 1))
    except ValueError:
        return True
    if a == b or (a, b) == (0, 24):
        return True
    return a <= hour < b if a < b else (hour >= a or hour < b)


def due(now: float, hour: int, last_ok: float, last_try: float, every: float, hours: str) -> bool:
    """Si parte se è passato `every` dall'ultimo giro riuscito, siamo nella fascia oraria e non si è già provato
    nelle ultime 20 ore (un giro fallito, es. fermato per memoria, si riprova la notte dopo, non subito)."""
    return now - last_ok >= every and in_hours(hour, hours) and now - last_try >= 20 * 3600


def run_child(argv: list[str]) -> int:
    """Un giro in un processo figlio a priorità bassa: alla fine il sistema riprende TUTTA la sua memoria."""
    import subprocess
    args = [a for a in argv if a != "--loop"]
    return subprocess.run([sys.executable, str(Path(__file__).resolve()), *args],
                          preexec_fn=lambda: os.nice(10)).returncode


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
    from datetime import datetime
    from zoneinfo import ZoneInfo
    every = float(os.getenv("CORPUS_EVERY_DAYS", "7")) * 86400
    hours = os.getenv("CORPUS_HOURS", "2-6")
    tz = ZoneInfo(os.getenv("TZ") or os.getenv("ALFRED_TZ") or "Europe/Rome")
    root = Path(os.getenv("CORPUS_DIR", "corpus"))
    stamp, tried = root / ".ultimo_giro", root / ".ultimo_tentativo"

    def read(p: Path) -> float:
        try:
            return float(p.read_text())
        except (OSError, ValueError):
            return 0.0

    log.info("Corpus: un giro ogni %.0f giorni, solo tra le ore %s", every / 86400, hours)
    while True:
        now = time.time()
        if due(now, datetime.now(tz).hour, read(stamp), read(tried), every, hours):
            tried.write_text(str(now))
            code = run_child(sys.argv[1:])
            if code == 0:
                stamp.write_text(str(time.time()))
                log.info("Giro del corpus finito")
            else:   # -9 = fermato dal sistema (memoria finita o tetto del container)
                log.error("Giro del corpus non riuscito (codice %s%s): riprovo la prossima notte", code,
                          ", memoria esaurita" if code in (-9, 137) else "")
        time.sleep(600)


if __name__ == "__main__":
    main()
