"""Memoria semantica su Qdrant: ricordi delle conversazioni, ricerca ibrida (denso + BM25) con filtri.

- Un punto per ricordo; payload: user_id, domain, kind, text, ts, sensitivity.
- Vettore denso multilingue (FastEmbed, in locale) + vettore sparso BM25 con stemming italiano, fusi con RRF.
- I filtri (utente, dominio) stanno nel payload: il trainer non pesca i ricordi del concierge, e cancellare
  tutto di un utente è un solo filtro.
- In scrittura: se esiste già un ricordo quasi identico lo aggiorna invece di duplicarlo.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from typing import Any, Protocol

try:  # qdrant_client importa fastembed → huggingface_hub: un'installazione rotta non deve fermare il server
    from qdrant_client import AsyncQdrantClient, models
    _IMPORT_ERROR: Exception | None = None
except Exception as _e:  # pragma: no cover - dipende dall'ambiente
    AsyncQdrantClient = models = None  # type: ignore[assignment]
    _IMPORT_ERROR = _e

log = logging.getLogger(__name__)

DOMAINS = ("general", "nutrition", "training", "concierge")
FORGET_THRESHOLD = 0.6   # similarità minima per cancellare un ricordo su richiesta
EVENT_TTL_DAYS = 30      # gli eventi smettono di tornare nel contesto dopo un mese
DEDUPE_THRESHOLD = 0.92


class Embedder(Protocol):
    dim: int

    async def dense(self, texts: list[str]) -> list[list[float]]: ...
    async def sparse_docs(self, texts: list[str]) -> list[models.SparseVector]: ...
    async def sparse_query(self, text: str) -> models.SparseVector: ...


class FastEmbedder:
    """Embedding in locale con FastEmbed (nessun dato inviato fuori). I modelli si scaricano al primo avvio."""

    def __init__(self, dense_model: str, sparse_model: str = "Qdrant/bm25", language: str = "italian",
                 batch_size: int = 256, threads: int | None = None):
        """`batch_size`: quanti testi il modello elabora insieme. Il motore ONNX tiene la memoria del blocco più
        grande visto, quindi un valore piccolo abbassa molto il picco di RAM (il corpus usa 8, vedi
        docs/CORPUS_MEMORIA.md). `threads`: thread della CPU (None = tutti)."""
        from fastembed import SparseTextEmbedding, TextEmbedding
        self.batch_size = batch_size
        self._dense = TextEmbedding(dense_model, threads=threads)
        self._sparse = SparseTextEmbedding(sparse_model, language=language, threads=threads)
        self.dim = len(next(iter(self._dense.embed(["prova"]))))

    async def dense(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(
            lambda: [v.tolist() for v in self._dense.embed(texts, batch_size=self.batch_size)])

    async def sparse_docs(self, texts: list[str]) -> list[models.SparseVector]:
        def run():
            return [models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())
                    for e in self._sparse.embed(texts, batch_size=self.batch_size)]
        return await asyncio.to_thread(run)

    async def sparse_query(self, text: str) -> models.SparseVector:
        def run():
            e = next(iter(self._sparse.query_embed(text)))
            return models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())
        return await asyncio.to_thread(run)


class Memory:
    def __init__(self, client: AsyncQdrantClient, collection: str, embedder: Embedder):
        self.client = client
        self.collection = collection
        self.embedder = embedder
        self.enabled = True

    async def setup(self) -> None:
        """Crea la collection se manca. Se esiste ma i vettori hanno un'altra dimensione (è cambiato il modello di
        embedding, es. da MiniLM 384 a mpnet 768), non la tocca: passa a "<nome>_<dim>" e ci ricopia i ricordi
        ricalcolando i vettori dal testo, così la memoria continua a funzionare e nulla va perso."""
        base = self.collection
        if not await self.client.collection_exists(base):
            await self._create(base)
            return
        have = await self._dense_size(base)
        if have is None or have == self.embedder.dim:
            return
        target = f"{base}_{self.embedder.dim}"
        log.warning("Qdrant: %s ha vettori da %d ma il modello ne produce %d: uso %s", base, have,
                    self.embedder.dim, target)
        self.collection = target
        if not await self.client.collection_exists(target):
            await self._create(target)
            n = await self._migrate(base, target)
            log.warning("Qdrant: %d ricordi ricopiati da %s a %s con i vettori nuovi (la vecchia resta intatta)",
                        n, base, target)

    async def _create(self, name: str) -> None:
        await self.client.create_collection(
            name,
            vectors_config={"dense": models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        # indici del payload PRIMA di inserire i dati
        for key, schema in (("user_id", models.PayloadSchemaType.KEYWORD),
                            ("domain", models.PayloadSchemaType.KEYWORD),
                            ("kind", models.PayloadSchemaType.KEYWORD),
                            ("ts", models.PayloadSchemaType.INTEGER)):
            await self.client.create_payload_index(name, key, schema)
        log.info("Qdrant: creata la collection %s (dim %d)", name, self.embedder.dim)

    async def _dense_size(self, name: str) -> int | None:
        info = await self.client.get_collection(name)
        vectors = info.config.params.vectors
        if isinstance(vectors, dict):
            vp = vectors.get("dense")
            return vp.size if vp is not None else None
        return getattr(vectors, "size", None)

    async def _migrate(self, src: str, dst: str, batch: int = 64) -> int:
        """Ricopia tutti i punti: stesso id e payload, vettori ricalcolati dal campo "text"."""
        n, offset = 0, None
        while True:
            points, offset = await self.client.scroll(src, limit=batch, offset=offset, with_payload=True,
                                                      with_vectors=False)
            todo = [p for p in points if str((p.payload or {}).get("text") or "").strip()]
            if todo:
                texts = [p.payload["text"] for p in todo]
                dense = await self.embedder.dense(texts)
                sparse = await self.embedder.sparse_docs(texts)
                await self.client.upsert(dst, [models.PointStruct(id=p.id, vector={"dense": d, "bm25": sp},
                                                                  payload=p.payload)
                                               for p, d, sp in zip(todo, dense, sparse)])
                n += len(todo)
            if offset is None:
                return n

    @staticmethod
    def _filter(user_id: str, domain: str | None) -> models.Filter:
        must: list[Any] = [models.FieldCondition(key="user_id", match=models.MatchValue(value=user_id))]
        if domain:
            must.append(models.FieldCondition(key="domain", match=models.MatchAny(any=[domain, "general"])))
        return models.Filter(must=must)

    async def recall(self, user_id: str, query: str, domain: str | None = None, k: int = 4) -> list[dict]:
        if not query.strip():
            return []
        dense = (await self.embedder.dense([query]))[0]
        sparse = await self.embedder.sparse_query(query)
        flt = self._filter(user_id, domain)
        res = await self.client.query_points(
            self.collection,
            prefetch=[models.Prefetch(query=dense, using="dense", filter=flt, limit=k * 4),
                      models.Prefetch(query=sparse, using="bm25", filter=flt, limit=k * 4)],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=flt, limit=k * 2, with_payload=True,
        )
        now = time.time() * 1000
        scored = []
        for p in res.points:
            age_days = max(0.0, (now - float(p.payload.get("ts", now))) / 86_400_000)
            if p.payload.get("kind") == "event" and age_days > EVENT_TTL_DAYS:
                continue   # un evento vecchio (colloquio, visita…) non deve tornare come se fosse attuale
            scored.append((p.score * (1 + 0.3 * math.exp(-age_days / 60)), p))  # un po' di peso ai ricordi recenti
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"id": str(p.id), **p.payload} for _, p in scored[:k]]

    async def remember(self, user_id: str, text: str, domain: str = "general", kind: str = "fact",
                       sensitivity: str = "normal") -> str:
        text = text.strip()
        domain = domain if domain in DOMAINS else "general"
        dense = (await self.embedder.dense([text]))[0]
        sparse = (await self.embedder.sparse_docs([text]))[0]
        # dedupe: un ricordo quasi uguale dello stesso utente viene aggiornato, non duplicato
        near = await self.client.query_points(self.collection, query=dense, using="dense",
                                              query_filter=self._filter(user_id, None), limit=1,
                                              score_threshold=DEDUPE_THRESHOLD)
        point_id = near.points[0].id if near.points else str(uuid.uuid4())   # l'id così com'è (uuid o numero)
        await self.client.upsert(self.collection, [models.PointStruct(
            id=point_id, vector={"dense": dense, "bm25": sparse},
            payload={"user_id": user_id, "domain": domain, "kind": kind, "text": text,
                     "ts": int(time.time() * 1000), "sensitivity": sensitivity})])
        return str(point_id)

    async def forget(self, user_id: str, query: str | None = None) -> int:
        """Senza query: cancella tutti i ricordi dell'utente. Con query: solo i più pertinenti."""
        if query is None:
            await self.client.delete(self.collection, points_selector=models.FilterSelector(
                filter=self._filter(user_id, None)))
            return -1
        # solo i ricordi davvero simili a ciò che va dimenticato (prima cancellava sempre i 3 più vicini,
        # anche se non c'entravano nulla)
        dense = (await self.embedder.dense([query]))[0]
        near = await self.client.query_points(self.collection, query=dense, using="dense",
                                              query_filter=self._filter(user_id, None), limit=3,
                                              score_threshold=FORGET_THRESHOLD)
        ids = [p.id for p in near.points]
        if ids:
            await self.client.delete(self.collection, points_selector=models.PointIdsList(points=ids))
        return len(ids)


class NullMemory:
    """Usata quando Qdrant non è configurato o non risponde: Alfred funziona lo stesso, senza ricordi."""
    enabled = False

    async def setup(self) -> None: ...
    async def recall(self, *a, **k) -> list[dict]: return []
    async def remember(self, *a, **k) -> str: return ""
    async def forget(self, *a, **k) -> int: return 0


async def make_memory(settings) -> Memory | NullMemory:
    if not settings.qdrant_url:
        log.warning("QDRANT_URL non impostato: memoria semantica disattivata")
        return NullMemory()
    if _IMPORT_ERROR is not None:
        log.error("qdrant-client/fastembed non importabili (%s: %s): memoria semantica disattivata. "
                  "Vedi README → 'Problemi di installazione'", type(_IMPORT_ERROR).__name__, _IMPORT_ERROR)
        return NullMemory()
    try:
        client = AsyncQdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key, timeout=10)
        embedder = await asyncio.to_thread(FastEmbedder, settings.dense_model)
        mem = Memory(client, settings.qdrant_collection, embedder)
        await mem.setup()
        log.info("Memoria Qdrant attiva su %s", settings.qdrant_url)
        return mem
    except Exception:
        log.exception("Qdrant non disponibile: memoria semantica disattivata")
        return NullMemory()
