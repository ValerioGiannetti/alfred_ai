"""Aggiornamento continuo del corpus: il lavoro settimanale.

Per ogni disciplina:
1. ogni fonte porta i testi nuovi o cambiati (Wikipedia per revisione, arXiv per data, OpenStax per commit,
   la cartella "miei" per data di modifica);
2. il corpus li pulisce, scarta doppioni e testi rotti;
3. la biblioteca li indicizza: dal giorno dopo l'esperto li trova e li cita;
4. si scrive lo stato (stato.json): quanti testi, quanti token nuovi dall'ultimo addestramento e se è ora di
   riaddestrare (abbastanza testo nuovo E abbastanza tempo passato).
"""
from __future__ import annotations

import logging
import time
from collections import Counter

from .corpus import CorpusStore
from .domains import DomainSources
from .sources import ALL_SOURCES, Source, client

log = logging.getLogger(__name__)

DEFAULT_LIMITS = {"miei": 500, "wikipedia": 400, "openstax": 400, "arxiv": 150}


def retrain_due(stats: dict, min_tokens: int, min_days: int, now: float | None = None) -> tuple[bool, str]:
    now = now or time.time()
    new = stats.get("nuovi_token", 0)
    last = stats.get("ultimo_addestramento")
    if not last:
        if stats.get("token", 0) >= min_tokens:
            return True, f"primo addestramento: {stats['token']:,} token nel corpus".replace(",", ".")
        return False, f"corpus ancora piccolo: {stats.get('token', 0):,} token su {min_tokens:,}".replace(",", ".")
    days = (now - last["started"]) / 86400
    if new < min_tokens:
        return False, f"{new:,} token nuovi su {min_tokens:,} necessari".replace(",", ".")
    if days < min_days:
        return False, f"testo nuovo sufficiente, ma l'ultimo addestramento è di {days:.0f} giorni fa (minimo {min_days})"
    return True, f"{new:,} token nuovi e {days:.0f} giorni dall'ultimo addestramento".replace(",", ".")


def update_sources(store: CorpusStore, d: DomainSources, sources: list[Source] | None = None,
                   limits: dict[str, int] | None = None, contact: str = "", http=None) -> dict:
    """Parte sincrona (rete e disco). Ritorna il resoconto per fonte."""
    limits = {**DEFAULT_LIMITS, **(limits or {})}
    sources = sources if sources is not None else list(ALL_SOURCES.values())
    report: dict[str, dict] = {}
    own = http is None
    http = http or client(contact)
    try:
        for src in sources:
            started = int(time.time())
            counts: Counter = Counter()
            try:
                for doc in src.fetch(store, d, http, limits.get(src.name, 200)):
                    status = store.upsert(d.name, doc)
                    counts["scartati" if status.startswith("scartato") else status] += 1
                store.set_run(d.name, src.name, started, store.last_run(d.name, src.name)[1])
                report[src.name] = dict(counts)
            except Exception as e:  # noqa: BLE001 — una fonte giù non ferma le altre
                log.exception("Fonte %s non riuscita", src.name)
                report[src.name] = {**counts, "errore": f"{type(e).__name__}: {e}"[:300]}
    finally:
        if own:
            http.close()
    return report


async def run_update(store: CorpusStore, d: DomainSources, library=None, *, sources: list[Source] | None = None,
                     limits: dict[str, int] | None = None, contact: str = "", min_tokens: int = 5_000_000,
                     min_days: int = 60, http=None) -> dict:
    import asyncio
    report = await asyncio.to_thread(update_sources, store, d, sources, limits, contact, http)
    indexed = 0
    if library is not None:
        try:
            await library.setup()
            indexed = await library.index_pending(store, d.name)
        except Exception as e:  # noqa: BLE001
            log.exception("Indicizzazione non riuscita")
            report["biblioteca"] = {"errore": f"{type(e).__name__}: {e}"[:300]}
    stats = store.stats(d.name)
    due, why = retrain_due(stats, min_tokens, min_days)
    status = {"disciplina": d.name, "nome": d.label, "aggiornato": int(time.time()), "fonti": report,
              "pezzi_indicizzati": indexed, **stats, "riaddestrare": due, "motivo": why,
              "soglia_token": min_tokens, "giorni_minimi": min_days}
    store.write_status(d.name, status)
    return status
