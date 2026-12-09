from __future__ import annotations

import os
import re
from typing import Protocol


class LLMProvider(Protocol):
    def generate(self, *, system_prompt: str, user_prompt: str, context: str) -> str: ...


def _summarize_retrieved_context(context: str, user_prompt: str, *, response_prefix: str) -> str:
    """Format retrieved chunks as clean, scannable Markdown without abrupt mid-word slicing."""
    blocks = [block.strip() for block in re.split(r"\n(?=\[[^\]]+\])", context.strip()) if block.strip()]
    if not blocks:
        return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."

    query_terms = set(re.findall(r"[a-z0-9]{3,}", user_prompt.lower()))
    sections: list[str] = [f"### {response_prefix.rstrip(':')}", ""]

    seen_lines: set[str] = set()
    for block in blocks[:3]:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        header_match = re.match(r"^\[([^\]]+)\]$", lines[0])
        header = header_match.group(1) if header_match else "Project Documentation"
        body_lines = lines[1:] if header_match else lines

        # Drop raw markdown headings inside snippet body and prioritize lines matching the question.
        cleaned_lines: list[tuple[int, str]] = []
        for raw in body_lines:
            if raw.startswith("#"):
                continue
            stripped = re.sub(r"^[-*•]\s+", "", raw).strip()
            if not stripped or stripped in seen_lines:
                continue
            seen_lines.add(stripped)
            words = set(re.findall(r"[a-z0-9]{3,}", stripped.lower()))
            overlap = len(words & query_terms)
            cleaned_lines.append((overlap, stripped))

        cleaned_lines.sort(key=lambda pair: pair[0], reverse=True)
        selected = [text for _, text in cleaned_lines[:4]]
        if not selected:
            continue

        sections.append(f"**{header}**")
        for point in selected:
            sections.append(f"- {point}")
        sections.append("")

    if len(sections) <= 2:
        return f"{response_prefix}\n\n{context.strip()}"
    return "\n".join(sections).strip()


class MockLLMProvider:
    def __init__(self, *, response_prefix: str = "Based on the project documentation:"):
        self.response_prefix = response_prefix
        self.available = True

    def generate(self, *, system_prompt: str, user_prompt: str, context: str) -> str:
        if not context.strip():
            return "Knowledge evidence was insufficient to answer this question. There is not enough information in the available documentation to answer that question."
        return _summarize_retrieved_context(context, user_prompt, response_prefix=self.response_prefix)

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
            "You are an evidence-only SmartLab Guardian assistant. "
            "Use only the retrieved project documentation and verified evidence. "
            "Format your response cleanly using Markdown headings and bullet points where helpful. "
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
