from __future__ import annotations

import re
from pathlib import Path

from .models import Chunk


def _split_sections(markdown_text: str) -> list[str]:
    parts = re.split(r"\n(?=#+ )", markdown_text)
    return [part.strip() for part in parts if part.strip()]


def chunk_markdown_document(document_id: str, document_name: str, source_path: str, content: str, chunk_size: int = 900, overlap: int = 150) -> list[Chunk]:
    sections = _split_sections(content)
    if not sections:
        sections = [content]

    chunks: list[Chunk] = []
    for section in sections:
        heading = section.splitlines()[0].lstrip('#').strip() if section.splitlines() else "Overview"
        split = re.split(r"(?<=\.)\s+(?=[A-Z])|\n\n+", section)
        current: list[str] = []
        current_length = 0
        for paragraph in split:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if current_length and current_length + len(paragraph) > chunk_size:
                text = "\n\n".join(current)
                chunks.append(Chunk(chunk_id=f"{document_id}:{len(chunks)}", document_id=document_id, document_name=document_name, source_path=source_path, section=heading, content=text, metadata={"section": heading, "document_name": document_name}))
                overflow = current[-1][-overlap:] if overlap > 0 else ""
                current = [overflow + paragraph] if overflow else [paragraph]
                current_length = len(current[0])
            else:
                current.append(paragraph)
                current_length = sum(len(item) for item in current)
        if current:
            text = "\n\n".join(current)
            chunks.append(Chunk(chunk_id=f"{document_id}:{len(chunks)}", document_id=document_id, document_name=document_name, source_path=source_path, section=heading, content=text, metadata={"section": heading, "document_name": document_name}))
    return chunks


def load_document_chunks(root: str | Path) -> list[Chunk]:
    root_path = Path(root)
    chunks: list[Chunk] = []
    for path in sorted(root_path.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        chunks.extend(chunk_markdown_document(path.stem, path.name, str(path.relative_to(root_path)), text))
    return chunks
