"""Memoria: se cambia il modello di embedding (dimensione diversa), i ricordi si ricopiano e nulla si rompe."""
from __future__ import annotations

import pytest

qc = pytest.importorskip("qdrant_client")
from qdrant_client import AsyncQdrantClient, models  # noqa: E402

from alfred_agents.memory import Memory  # noqa: E402


class FakeEmbedder:
    """Vettori finti ma deterministici: la dimensione è quella del "modello"."""

    def __init__(self, dim: int):
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        import hashlib
        h = hashlib.sha256(text.encode()).digest()
        v = [h[i] - 127.5 for i in range(self.dim)]   # componenti di segno diverso: testi diversi, vettori lontani
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    async def dense(self, texts):
        return [self._vec(t) for t in texts]

    async def sparse_docs(self, texts):
        return [models.SparseVector(indices=[len(t) % 50], values=[1.0]) for t in texts]

    async def sparse_query(self, text):
        return models.SparseVector(indices=[len(text) % 50], values=[1.0])


async def test_cambio_di_modello_ricopia_i_ricordi():
    client = AsyncQdrantClient(location=":memory:")
    old = Memory(client, "alfred_memories", FakeEmbedder(4))      # "MiniLM": collection creata a 4
    await old.setup()
    for i in range(70):                                            # più di un blocco di scroll
        await client.upsert("alfred_memories", [models.PointStruct(
            id=i + 1, vector={"dense": (await old.embedder.dense([f"ricordo {i}"]))[0],
                              "bm25": models.SparseVector(indices=[1], values=[1.0])},
            payload={"user_id": "u", "domain": "general", "kind": "fact", "text": f"ricordo {i}", "ts": 1})])

    new = Memory(client, "alfred_memories", FakeEmbedder(6))      # "mpnet": il modello ora fa vettori da 6
    await new.setup()
    assert new.collection == "alfred_memories_6"
    assert (await client.count("alfred_memories_6")).count == 70
    assert (await client.count("alfred_memories")).count == 70     # la vecchia resta intatta
    p = (await client.retrieve("alfred_memories_6", [5], with_payload=True))[0]
    assert p.payload["text"] == "ricordo 4"
    # la memoria funziona di nuovo: niente "Vector dimension error"
    assert isinstance(await new.recall("u", "ricordo 4"), list)
    await new.remember("u", "il signore preferisce il caffè amaro")
    assert (await client.count("alfred_memories_6")).count == 71

    again = Memory(client, "alfred_memories", FakeEmbedder(6))    # riavvio: non ricopia una seconda volta
    await again.setup()
    assert again.collection == "alfred_memories_6" and (await client.count("alfred_memories_6")).count == 71

    same = Memory(client, "alfred_memories", FakeEmbedder(4))     # modello di prima: torna alla collection originale
    await same.setup()
    assert same.collection == "alfred_memories"
