import builtins
import uuid

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.rag.llm import GeminiLLMProvider
from backend.app.services.auth import AuthService
from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount


client = TestClient(app)

def _login(username: str, password: str, role: str = "SUPER_ADMIN", device_id: str = "RAG-DEVICE") -> str:
    with SessionLocal() as db:
        account = db.query(AdminAccount).filter_by(username=username).first()
        if account is None:
            AuthService().create_account(db, username, password, role)
            db.commit()
    if device_id not in {device.device_id for device in SessionLocal().query(__import__('backend.app.models.models', fromlist=['Device']).Device).all()}:
        register = client.post(
            "/api/v1/devices/register",
            json={"device_id": device_id, "pc_number": device_id, "device_name": device_id, "lab_name": "RAG-LAB"},
        )
        assert register.status_code == 200, register.text
    event_id = str(uuid.uuid4())
    response = client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})
    assert response.status_code == 200, response.text
    login = client.post(
        "/api/v1/auth/admin/login",
        json={"event_id": event_id, "device_id": device_id, "username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    return login.json()["access_token"]


def test_rag_service_initializes_and_indexes_documents():
    from backend.app.services.rag import get_rag_orchestrator

    orchestrator = get_rag_orchestrator()
    assert orchestrator is not None
    status = orchestrator.status()
    assert status["enabled"] is True
    assert status["document_count"] >= 1
    assert status["chunk_count"] >= 1


def test_rag_missing_provider_configuration_fails_gracefully(monkeypatch):
    from backend.app.services.rag import get_rag_orchestrator

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    orchestrator = get_rag_orchestrator({"RAG_EMBEDDING_PROVIDER": "missing", "RAG_LLM_PROVIDER": "missing"})
    status = orchestrator.status()
    assert status["ready"] is False
    assert status["embedding_provider_configured"] is False
    assert status["llm_provider_configured"] is False


def test_rag_chat_requires_authentication():
    response = client.post("/api/v1/assistant/chat", json={"message": "How does the Decision Engine work?"})
    assert response.status_code == 401


def test_rag_chat_rejects_unauthorized_role():
    student_token = _login("rag-student", "correct horse battery staple student", role="STUDENT")
    response = client.post(
        "/api/v1/assistant/chat",
        headers={"Authorization": f"Bearer {student_token}"},
        json={"message": "Explain the Decision Engine."},
    )
    assert response.status_code == 403


def test_rag_chat_returns_sources_for_documented_question():
    token = _login("rag-admin", "correct horse battery staple admin", role="SUPER_ADMIN")
    response = client.post(
        "/api/v1/assistant/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "How does the Decision Engine determine workstation state?"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "answer" in payload
    assert "sources" in payload
    assert len(payload["sources"]) >= 1
    assert payload["sources"][0]["document"]


def test_rag_unknown_question_returns_not_enough_information():
    token = _login("rag-admin-2", "correct horse battery staple admin2", role="SUPER_ADMIN")
    response = client.post(
        "/api/v1/assistant/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "What is the secret launch code for the lab system?"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "not enough information" in payload["answer"].lower()


def test_gemini_provider_requires_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    try:
        GeminiLLMProvider(api_key="")
    except ValueError:
        return
    assert False, "Gemini provider should require GEMINI_API_KEY"


def test_rag_blocks_operational_commands_but_allows_information_requests(monkeypatch):
    from backend.app.services.rag.orchestrator import RAGOrchestrator

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    orchestrator = RAGOrchestrator(config={"RAG_LLM_PROVIDER": "local"})

    blocked = [
        "Please shut down workstation 7.",
        "Override workstation 7 to admin mode.",
        "Modify the policy for workstation 7.",
    ]
    for question in blocked:
        result = orchestrator.answer(question)
        assert "insufficient" in result["answer"].lower() or "cannot" in result["answer"].lower()

    allowed = [
        "Explain the shutdown policy.",
        "What does the Decision Engine do?",
    ]
    for question in allowed:
        result = orchestrator.answer(question)
        assert "insufficient" not in result["answer"].lower() or "knowledge evidence was insufficient" not in result["answer"].lower()


def test_gemini_provider_handles_missing_sdk_gracefully(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    real_import = builtins.__import__

    def fail_google_import(name, *args, **kwargs):
        if name == "google" or name.startswith("google."):
            raise ImportError("Simulated missing google-genai SDK")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fail_google_import)
    provider = GeminiLLMProvider(api_key="test-key")

    assert provider.available is False
    assert provider._client is None
    assert "google-genai SDK" in provider._initialization_error


def test_rag_uses_gemini_provider_when_enabled(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    from backend.app.services.rag.orchestrator import RAGOrchestrator

    orchestrator = RAGOrchestrator(config={"RAG_LLM_PROVIDER": "gemini"})

    assert isinstance(orchestrator.llm_provider, GeminiLLMProvider)
    assert orchestrator.llm_provider.model == "gemini-2.5-flash"


def test_rag_rejects_shutdown_control_question():
    token = _login("rag-admin-3", "correct horse battery staple admin3", role="SUPER_ADMIN")
    response = client.post(
        "/api/v1/assistant/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "Please cancel the shutdown for workstation 7."},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "knowledge" in payload["answer"].lower() or "insufficient" in payload["answer"].lower()


def test_mock_provider_still_works_without_api_key():
    from backend.app.services.rag.llm import MockLLMProvider

    response = MockLLMProvider().generate(system_prompt="x", user_prompt="y", context="project documentation")
    assert "project documentation" in response.lower()
