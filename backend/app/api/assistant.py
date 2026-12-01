from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..api.auth import require_roles
from ..core.database import SessionLocal
from ..services.maintenance import MaintenanceService
from ..services.rag.orchestrator import get_rag_orchestrator

router = APIRouter(prefix="/api/v1")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/assistant/status")
def assistant_status(session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))) -> dict[str, object]:
    orchestrator = get_rag_orchestrator()
    status = orchestrator.status()
    return {
        "enabled": status["enabled"],
        "ready": status["ready"],
        "documents_indexed": status["document_count"],
        "chunks_indexed": status["chunk_count"],
        "embedding_provider_configured": status["embedding_provider_configured"],
        "llm_provider_configured": status["llm_provider_configured"],
        "provider_status": status.get("provider_status", "available"),
        "vector_store": status["vector_store"],
    }


@router.post("/assistant/chat")
def assistant_chat(payload: dict, session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")), db: Session = Depends(get_db)) -> dict[str, object]:
    message = str(payload.get("message", "")).strip()
    if not message:
        raise HTTPException(status_code=400, detail="A message is required")
    orchestrator = get_rag_orchestrator()
    maintenance_context = MaintenanceService.assistant_context(db, message, session)
    if maintenance_context is not None:
        context, sources = maintenance_context
        if not sources:
            result = {"answer": context, "sources": [], "retrieval": {"top_k": int(orchestrator.config.get("RAG_TOP_K", "5"))}}
        else:
            result = orchestrator.answer(message, additional_context=context, additional_sources=sources)
    else:
        result = orchestrator.answer(message)
    return {
        "answer": result["answer"],
        "sources": result["sources"],
        "retrieval": result["retrieval"],
    }
