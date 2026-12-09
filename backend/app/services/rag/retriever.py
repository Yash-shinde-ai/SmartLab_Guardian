from __future__ import annotations

import re
from typing import Protocol

from .models import Chunk, RetrievalResult

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "did", "do", "does",
        "for", "from", "give", "how", "i", "in", "into", "is", "it", "its", "me", "my", "now",
        "of", "on", "or", "please", "right", "show", "tell", "that", "the", "their", "them",
        "there", "these", "this", "to", "use", "using", "what", "when", "where", "which",
        "who", "why", "will", "with", "work", "works", "you", "your",
    }
)


def tokenize_query(text: str) -> list[str]:
    """Extract normalized alphanumeric tokens, filtering stopwords while keeping domain terms."""
    tokens = re.findall(r"[a-z0-9][a-z0-9_.-]*", text.lower())
    filtered = [token for token in tokens if token not in _STOPWORDS and len(token) >= 2]
    return filtered or [token for token in tokens if len(token) >= 2]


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
        tokens = tokenize_query(query)
        if not tokens:
            return []
        q_lower = query.lower()
        explicit_historical = any(
            hint in q_lower for hint in ("handoff", "phase 1", "phase-1", "phase 2", "phase-2", "frontend-backend-gaps")
        )
        results: list[RetrievalResult] = []
        for chunk in self._chunks:
            content_lower = chunk.content.lower()
            content_words = set(re.findall(r"[a-z0-9][a-z0-9_.-]*", content_lower))
            section_lower = (chunk.section or "").lower()
            doc_lower = chunk.document_name.lower()
            score = 0.0
            matched_tokens = 0
            for token in tokens:
                token_hit = False
                if token in content_words:
                    score += 2.2
                    token_hit = True
                elif len(token) >= 4 and token in content_lower:
                    score += 1.0
                    token_hit = True
                if token in section_lower:
                    score += 2.5
                    token_hit = True
                if token in doc_lower:
                    score += 2.0
                    token_hit = True
                if token_hit:
                    matched_tokens += 1
            if score <= 0:
                continue
            if matched_tokens > 1:
                score += matched_tokens * 0.75
            path_norm = chunk.source_path.replace("\\", "/").lower()
            if not explicit_historical and (
                doc_lower.startswith("handoff-")
                or doc_lower == "frontend-backend-gaps.md"
                or "/phase-" in path_norm
                or doc_lower in {"phase-1.md", "phase-2.md"}
            ):
                score *= 0.45
            results.append(RetrievalResult(chunk=chunk, score=score))
        results.sort(key=lambda item: item.score, reverse=True)
        return results[:top_k]

    def status(self) -> dict[str, object]:
        return {"backend": "simple_local", "indexed_chunks": len(self._chunks)}
