# RAG architecture

SmartLab Guardian RAG is a read-only maintenance and knowledge assistant. It is intentionally isolated from the deterministic shutdown/security path and is not part of the decision engine.

## Boundaries

- Authenticated users only.
- Restricted to administrative/faculty roles.
- Reads project documentation, not live device telemetry.
- Cannot execute shutdown, modify policies, grant access, or change the database.
- Only answers using retrieved project documentation.

## Components

- `backend/app/services/rag/orchestrator.py`: entry point that loads documents, indexes them, and answers questions.
- `backend/app/services/rag/chunking.py`: markdown chunking for project docs.
- `backend/app/services/rag/retriever.py`: local vector retrieval layer.
- `backend/app/services/rag/llm.py`: LLM abstraction.
- `backend/app/api/assistant.py`: authenticated API endpoints.
- `dashboard/src/pages/AssistantPage.tsx`: UI for the assistant.

## V1 implementation

This is a local, provider-independent MVP that uses a simple local vector store and a mock LLM provider by default.

The design allows later replacement with PostgreSQL + pgvector or a production embedding/LLM provider while keeping the same interface.
