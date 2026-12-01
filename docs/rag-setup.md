# RAG setup

## Environment variables

- `RAG_ENABLED=true`
- `RAG_EMBEDDING_PROVIDER=local`
- `RAG_LLM_PROVIDER=local`
- `GEMINI_API_KEY=<backend-only key for the optional Gemini provider>`
- `GEMINI_MODEL=gemini-2.5-flash`
- `RAG_TOP_K=5`
- `RAG_CHUNK_SIZE=900`
- `RAG_CHUNK_OVERLAP=150`

The `GEMINI_API_KEY` must remain server-side only. It is never exposed to the dashboard, browser, static frontend config, or committed source files.

## Running the assistant

1. Start the backend.
2. Log in as a `SUPER_ADMIN`, `LAB_ADMIN`, or `FACULTY` user.
3. Open `/assistant` in the dashboard.
4. Ask a documented question.

## Provider behavior

- The local/mock provider remains the default fallback and is deterministic for tests and offline environments.
- When `RAG_LLM_PROVIDER=gemini`, the backend uses the official `google-genai` SDK.
- Gemini is optional and should be treated as evidence-grounded LLM interpretation with source citations and unsupported-claim safeguards.
- If the API key is absent, the provider is unavailable, or the request fails, the assistant falls back to the retrieved project evidence and returns a safe status instead of crashing the app.

## Security boundaries

RAG is informational only and is not part of the deterministic shutdown or security decision path.

The assistant may explain documentation but cannot:

- execute shutdown
- cancel a shutdown
- modify policies
- update overrides
- mutate admin access
- create or change user roles
- run arbitrary shell commands
- execute arbitrary Python or HTTP requests
- act as a privileged control plane

The assistant is read-only and knowledge-oriented. It only interprets retrieved documentation and never issues actions.

## Limitations

- V1 uses a local index and a safe local provider by default.
- Gemini is an optional provider; core monitoring, safety logic, and shutdown behavior do not depend on it.
- The assistant answers only from the retrieved project documentation and must explicitly say when the evidence is insufficient.
- Citations are based only on documents and chunks already retrieved; no synthetic or invented sources are allowed.
