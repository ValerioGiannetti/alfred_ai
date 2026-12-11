"""La biblioteca degli esperti: i testi del corpus a pezzi, cercabili con la stessa ricerca ibrida della memoria
(vettori densi multilingue + BM25, fusi con RRF) in una collection Qdrant a parte ("expert_library").

Ogni pezzo ricorda disciplina, documento, titolo, link e licenza: l'esperto cita da dove viene ciò che dice.
Le fonti nuove della settimana sono cercabili subito, senza aspettare il prossimo addestramento del modello.
"""
from __future__ import annotations

import logging
import uuid

from .corpus import CorpusStore, chunks

log = logging.getLogger(__name__)

COLLECTION = "expert_library"
BATCH = 64


def _point_id(doc_id: str, i: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}#{i}"))


class ExpertLibrary:
    def __init__(self, client, embedder, collection: str = COLLECTION):
        self.client = client
        self.embedder = embedder
        self.collection = collection

    async def setup(self) -> None:
        from qdrant_client import models
        if await self.client.collection_exists(self.collection):
            return
        await self.client.create_collection(
            self.collection,
            vectors_config={"dense": models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        for key in ("domain", "doc_id", "source"):
            await self.client.create_payload_index(self.collection, key, models.PayloadSchemaType.KEYWORD)

    async def _delete_doc(self, doc_id: str) -> None:
        from qdrant_client import models
        await self.client.delete(self.collection, points_selector=models.FilterSelector(filter=models.Filter(
            must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])))

    async def index_pending(self, store: CorpusStore, domain: str, max_docs: int | None = None) -> int:
        """Indicizza i documenti nuovi o cambiati. Ritorna quanti pezzi ha scritto."""
        from qdrant_client import models
        written = 0
        done_docs = 0
        while max_docs is None or done_docs < max_docs:
            rows = store.pending_index(domain, limit=50)
            if not rows:
                break
            points: list = []
            ids = []
            for r in rows:
                await self._delete_doc(r["id"])               # versione vecchia del testo, se c'era
                for i, c in enumerate(chunks(r["text"])):
                    points.append((r, i, c))
                ids.append(r["id"])
            for k in range(0, len(points), BATCH):
                part = points[k:k + BATCH]
                texts = [f"{r['title']}\n{c}" for r, _, c in part]
                dense = await self.embedder.dense(texts)
                sparse = await self.embedder.sparse_docs(texts)
                await self.client.upsert(self.collection, [
                    models.PointStruct(
                        id=_point_id(r["id"], i), vector={"dense": dv, "bm25": sv},
                        payload={"domain": domain, "doc_id": r["id"], "chunk": i, "text": c, "title": r["title"],
                                 "url": r["url"], "license": r["license"], "source": r["source"], "lang": r["lang"]})
                    for (r, i, c), dv, sv in zip(part, dense, sparse)])
                written += len(part)
            store.mark_indexed(ids)
            done_docs += len(rows)
            if done_docs % 500 < len(rows):
                log.info("Biblioteca %s: %d documenti indicizzati in questo giro", domain, done_docs)
        return written

    async def search(self, domain: str, query: str, k: int = 5) -> list[dict]:
        from qdrant_client import models
        if not query.strip():
            return []
        flt = models.Filter(must=[models.FieldCondition(key="domain", match=models.MatchValue(value=domain))])
        dense = (await self.embedder.dense([query]))[0]
        sparse = await self.embedder.sparse_query(query)
        res = await self.client.query_points(
            self.collection,
            prefetch=[models.Prefetch(query=dense, using="dense", filter=flt, limit=k * 4),
                      models.Prefetch(query=sparse, using="bm25", filter=flt, limit=k * 4)],
            query=models.FusionQuery(fusion=models.Fusion.RRF), query_filter=flt, limit=k * 3, with_payload=True)
        out: list[dict] = []
        per_doc: dict[str, int] = {}
        for p in res.points:                  # al massimo due pezzi per documento: più fonti, meno ripetizioni
            doc = p.payload.get("doc_id")
            if per_doc.get(doc, 0) >= 2:
                continue
            per_doc[doc] = per_doc.get(doc, 0) + 1
            out.append({"score": p.score, **p.payload})
            if len(out) >= k:
                break
        return out


def format_passages(hits: list[dict]) -> str:
    if not hits:
        return "Nessun passo trovato nella biblioteca: usa web_search o deep_research."
    lines = []
    for n, h in enumerate(hits, 1):
        src = h.get("url") or h.get("source")
        if str(src).startswith("file://"):
            src = f"tuo documento: {h.get('title')}"
        lines.append(f"[{n}] {h.get('title')} — {src} ({h.get('license')})\n{h.get('text', '')[:1100]}")
    return "\n\n".join(lines) + "\n\nCita i passi che usi con [n] e la fonte."
