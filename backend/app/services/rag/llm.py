from __future__ import annotations

import os
from typing import Protocol


class LLMProvider(Protocol):
    def generate(self, *, system_prompt: str, user_prompt: str, context: str) -> str: ...


class MockLLMProvider:
    def __init__(self, *, response_prefix: str = "Based on the project documentation:"):
        self.response_prefix = response_prefix
        self.available = True

    def generate(self, *, system_prompt: str, user_prompt: str, context: str) -> str:
        if not context.strip():
            return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."
        lines = [self.response_prefix, "", context[:1200]]
        return "\n".join(lines)

    def status(self) -> dict[str, object]:
        return {"name": "local", "available": True}


class GeminiLLMProvider:
    DEFAULT_MODEL = "gemini-2.5-flash"

    @classmethod
    def is_configured(cls, *, api_key: str | None = None) -> bool:
        resolved_api_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        if not resolved_api_key:
            return False
        try:
            from google import genai  # type: ignore
        except ImportError:
            return False
        return bool(genai)

    def __init__(self, *, api_key: str | None = None, model: str | None = None):
        resolved_api_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        if not resolved_api_key:
            raise ValueError("GEMINI_API_KEY is required to use the Gemini-backed RAG provider. Set it on the backend server environment.")

        self.api_key = resolved_api_key
        self.model = (model or os.getenv("GEMINI_MODEL") or self.DEFAULT_MODEL).strip()
        self.available = False
        self._initialization_error: str | None = None
        self._client = None

        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - dependency guard
            self._initialization_error = "The google-genai SDK is required for the Gemini RAG provider."
            self._client = None
            self.available = False
            self._import_error = exc
            return

        try:
            self._client = genai.Client(api_key=self.api_key)
            self.available = True
        except Exception as exc:  # pragma: no cover - defensive path
            self._initialization_error = f"Gemini client initialization failed: {type(exc).__name__}"
            self._client = None
            self.available = False

    def status(self) -> dict[str, object]:
        return {
            "name": "gemini",
            "available": self.available,
            "model": self.model,
            "configured": bool(self.api_key),
            "error": self._initialization_error,
        }

    def generate(self, *, system_prompt: str, user_prompt: str, context: str) -> str:
        if not context.strip():
            return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."
        if self._client is None:
            return "AI provider unavailable. The retrieved project documentation is the authoritative source for this answer."

        evidence = context.strip()
        instructions = (
            "You are an evidence-only SmartLab Guardian maintenance assistant. "
            "Use only the retrieved project documentation. "
            "Do not invent facts or claim real-time workstation state unless it is explicitly present in the retrieved evidence. "
            "If the evidence is insufficient, say so explicitly and do not speculate. "
            "Do not perform actions, modify policies, issue shutdown commands, or claim control over workstation or admin functions."
        )
        if system_prompt:
            instructions = f"{instructions}\n\n{system_prompt}"

        prompt = (
            f"{instructions}\n\n"
            f"User question: {user_prompt}\n\n"
            "Retrieved evidence:\n"
            f"{evidence}"
        )

        try:
            response = self._client.models.generate_content(
                model=self.model,
                contents=prompt,
            )
            content = getattr(response, "text", None)
            if content is None and hasattr(response, "candidates"):
                candidate = response.candidates[0]
                content = getattr(candidate, "content", None)
                if hasattr(content, "parts"):
                    pieces = []
                    for part in content.parts:
                        if hasattr(part, "text"):
                            pieces.append(part.text)
                    content = "".join(pieces)
            answer = str(content).strip() if content is not None else ""
            if not answer:
                return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."
            return answer
        except Exception:
            return "AI provider unavailable. The retrieved project documentation is the authoritative source for this answer."
