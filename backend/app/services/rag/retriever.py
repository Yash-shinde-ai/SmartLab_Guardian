from __future__ import annotations

from typing import Protocol

from .models import Chunk, RetrievalResult


class EmbeddingProvider(Protocol):
    def embed(self, text: str) -> list[float]: ...


class VectorStore(Protocol):
    def index(self, chunks: list[Chunk]) -> None: ...
    def search(self, query: str, top_k: int = 5) -> list[RetrievalResult]: ...
    def status(self) -> dict[str, object]: ...


class SimpleVectorStore:
    def __init__(self):
        self._chunks: list[Chunk] = []

    def index(self, chunks: list[Chunk]) -> None:
        self._chunks = list(chunks)

    def search(self, query: str, top_k: int = 5) -> list[RetrievalResult]:
        if not self._chunks:
            return []
        results: list[RetrievalResult] = []
        q = query.lower()
        for chunk in self._chunks:
            score = 0.0
            for token in q.split():
                if token in chunk.content.lower():
                    score += 1.0
            if score > 0:
                results.append(RetrievalResult(chunk=chunk, score=score))
        results.sort(key=lambda item: item.score, reverse=True)
        return results[:top_k]

    def status(self) -> dict[str, object]:
        return {"backend": "simple_local", "indexed_chunks": len(self._chunks)}
