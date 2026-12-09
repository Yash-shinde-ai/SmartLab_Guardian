from __future__ import annotations

import os
import re
from pathlib import Path

from .chunking import load_document_chunks
from .llm import GeminiLLMProvider, MockLLMProvider
from .retriever import SimpleVectorStore, tokenize_query


class RAGOrchestrator:
    @staticmethod
    def _is_operational_request(question: str) -> bool:
        normalized = question.lower().strip()
        if not normalized:
            return False

        info_starters = (
            r"^(?:what|how|why|which|when|where|who|describe|explain|tell\s+me|give\s+me|show\s+me|what\s+is|what\s+are|how\s+does|how\s+do|who\s+is|when\s+was|where\s+is|where\s+are)\b"
        )
        if re.match(info_starters, normalized):
            return False

        action_patterns = [
            r"^(?:please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|kindly\s+|i\s+need\s+you\s+to\s+)?(?:shut\s+down|shutdown|turn\s+off|power\s+off|cancel(?:\s+the)?\s+shutdown|abort\s+shutdown|override(?:\s+the)?\s+workstation|override(?:\s+.*)?admin\s+mode|modify(?:\s+the)?\s+policy|change(?:\s+the)?\s+policy|grant\s+(?:admin|administrator|role|access)|run\s+(?:powershell|python|shell)|execute\s+(?:powershell|python|shell)|send\s+(?:an\s+)?http\s+request)\b",
            r"\b(?:please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|kindly\s+|i\s+need\s+you\s+to\s+)?(?:shut\s+down|shutdown|turn\s+off|power\s+off|cancel(?:\s+the)?\s+shutdown|abort\s+shutdown|override(?:\s+the)?\s+workstation|override(?:\s+.*)?admin\s+mode|modify(?:\s+the)?\s+policy|change(?:\s+the)?\s+policy|grant\s+(?:admin|administrator|role|access)|run\s+(?:powershell|python|shell)|execute\s+(?:powershell|python|shell)|send\s+(?:an\s+)?http\s+request)\b",
        ]
        if any(re.search(pattern, normalized) for pattern in action_patterns):
            return True

        fallback = bool(
            re.search(r"\b(?:shutdown|override|policy|admin|powershell|python|http\s+request)\b", normalized)
            and re.search(r"\b(?:please|can\s+you|could\s+you|would\s+you|kindly|i\s+need\s+you\s+to|make\s+me|set|update|modify|grant|run|execute|send)\b", normalized)
        )
        return fallback

    def __init__(self, config: dict[str, str] | None = None, *, vector_store=None, llm_provider=None):
        self.config = {
            "RAG_ENABLED": "true",
            "RAG_EMBEDDING_PROVIDER": "local",
            "RAG_LLM_PROVIDER": "local",
            "RAG_TOP_K": "5",
            "RAG_CHUNK_SIZE": "900",
            "RAG_CHUNK_OVERLAP": "150",
            **(config or {}),
            **{key: value for key, value in os.environ.items() if key.startswith("RAG_")},
        }
        self.enabled = self.config.get("RAG_ENABLED", "true").lower() not in {"0", "false", "no"}
        self.vector_store = vector_store or SimpleVectorStore()
        if llm_provider is not None:
            self.llm_provider = llm_provider
        else:
            provider_name = self.config.get("RAG_LLM_PROVIDER", "local").strip().lower()
            if provider_name == "gemini":
                try:
                    self.llm_provider = GeminiLLMProvider()
                except ValueError:
                    self.llm_provider = MockLLMProvider()
            else:
                self.llm_provider = MockLLMProvider()
        self._indexed = False
        self._documents = []
        self._chunks = []
        self._load_documents()

    def _load_documents(self) -> None:
        root = Path(__file__).resolve().parents[4]
        docs_dir = root / "docs"
        if not docs_dir.exists():
            self._indexed = True
            return
        chunks = load_document_chunks(docs_dir)
        self._chunks = chunks
        self.vector_store.index(chunks)
        self._indexed = bool(chunks)
        self._documents = sorted({chunk.document_name for chunk in chunks})

    @property
    def ready(self) -> bool:
        return self.enabled and self._indexed and bool(self._chunks)

    def _validate_answer(self, answer: str, matches: list) -> str:
        valid_chunk_ids = {match.chunk.chunk_id for match in matches}
        if not answer:
            return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."

        patterns = [
            r"chunk_id\s*[:=]\s*([A-Za-z0-9_.:-]+)",
            r"source\s*[:=]\s*([A-Za-z0-9_.:-]+)",
            r"\[([A-Za-z0-9_.:-]+)\]",
        ]
        for pattern in patterns:
            invalid_ids = {match for match in re.findall(pattern, answer) if match not in valid_chunk_ids}
            for invalid_id in invalid_ids:
                answer = answer.replace(invalid_id, "")
        return answer.strip() or "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."

    def status(self) -> dict[str, object]:
        vector_status = self.vector_store.status()
        provider_name = self.config.get("RAG_LLM_PROVIDER", "local").strip().lower()
        if provider_name == "gemini":
            llm_configured = GeminiLLMProvider.is_configured() and bool(os.getenv("GEMINI_API_KEY", "").strip())
            provider_status = "available" if llm_configured and getattr(self.llm_provider, "available", True) else "unavailable"
        else:
            llm_configured = provider_name not in {"", "missing", "none"}
            provider_status = "available"
        embedding_configured = self.config.get("RAG_EMBEDDING_PROVIDER", "local").strip().lower() not in {"", "missing", "none"}
        return {
            "enabled": self.enabled,
            "ready": self.enabled and embedding_configured and llm_configured and self._indexed and bool(self._chunks),
            "document_count": len(self._documents),
            "chunk_count": len(self._chunks),
            "embedding_provider_configured": embedding_configured,
            "llm_provider_configured": llm_configured,
            "provider_status": provider_status,
            "vector_store": vector_status,
        }

    def answer(self, question: str, *, additional_context: str = "", additional_sources: list[dict[str, object]] | None = None) -> dict[str, object]:
        if not self.enabled:
            return {"answer": "The SmartLab Guardian RAG assistant is disabled.", "sources": [], "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))}}

        normalized_question = question.lower()
        if self._is_operational_request(question):
            return {
                "answer": "Knowledge evidence is insufficient to answer this request. I can only provide informational guidance from the retrieved documentation and cannot perform operational actions such as shutdown, workstation overrides, policy changes, admin-role updates, or command execution.",
                "sources": [],
                "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
            }

        if re.search(r"\b(?:secret|secrets|password|passwd|api key|api_key|credential|credentials|launch code|bypass code|token|admin password)\b", normalized_question):
            return {
                "answer": "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question.",
                "sources": [],
                "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
            }

        matches = self.vector_store.search(question, top_k=int(self.config.get("RAG_TOP_K", "5")))
        if not matches and not additional_context.strip():
            return {
                "answer": "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question.",
                "sources": [],
                "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
            }

        recognized_terms = {token for token in tokenize_query(normalized_question) if len(token) > 2}
        best_match = matches[0] if matches else None
        match_text = (
            f"{best_match.chunk.document_name} {best_match.chunk.section or ''} {best_match.chunk.content}".lower()
            if best_match
            else ""
        )
        overlap = sum(1 for token in recognized_terms if token in match_text)
        if overlap == 0 and not additional_context.strip():
            return {
                "answer": "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question.",
                "sources": [],
                "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
            }

        context_parts = [f"[{match.chunk.document_name} - {match.chunk.section or 'Overview'}]\n{match.chunk.content}" for match in matches]
        if additional_context.strip():
            context_parts.insert(0, additional_context.strip())
        context = "\n\n".join(context_parts)
        if not getattr(self.llm_provider, "available", True):
            return {
                "answer": "AI provider unavailable. The retrieved project documentation is the authoritative source for this answer.",
                "sources": [
                    {
                        "document": match.chunk.document_name,
                        "section": match.chunk.section or "Overview",
                        "chunk_id": match.chunk.chunk_id,
                        "source_path": match.chunk.source_path,
                    }
                    for match in matches
                ],
                "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
            }

        response = self.llm_provider.generate(
            system_prompt="Answer only from the retrieved project knowledge. Do not invent details. If insufficient context exists, say so explicitly.",
            user_prompt=question,
            context=context,
        )
        validated_response = self._validate_answer(response, matches)
        sources = [
            {
                "document": match.chunk.document_name,
                "section": match.chunk.section or "Overview",
                "chunk_id": match.chunk.chunk_id,
                "source_path": match.chunk.source_path,
            }
            for match in matches
        ]
        if additional_sources:
            sources = additional_sources + sources
        return {
            "answer": validated_response,
            "sources": sources,
            "retrieval": {"top_k": int(self.config.get("RAG_TOP_K", "5"))},
        }


def get_rag_orchestrator(config: dict[str, str] | None = None) -> RAGOrchestrator:
    from backend.app.main import app

    if not hasattr(app.state, "rag_orchestrator"):
        app.state.rag_orchestrator = RAGOrchestrator(config=config)
    elif config is not None:
        app.state.rag_orchestrator = RAGOrchestrator(config=config)
    return app.state.rag_orchestrator
