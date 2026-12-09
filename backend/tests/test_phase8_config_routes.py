from __future__ import annotations

from backend.app.core.config import resolve_allowed_origins


def test_resolve_allowed_origins_combines_allowed_and_dashboard_origins(monkeypatch):
    monkeypatch.delenv("SMARTLAB_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("SMARTLAB_DASHBOARD_ORIGINS", raising=False)
    assert resolve_allowed_origins() == ("http://localhost:5173", "http://127.0.0.1:5173")

    monkeypatch.setenv("SMARTLAB_DASHBOARD_ORIGINS", "https://smartlab.college.edu/")
    assert resolve_allowed_origins() == ("https://smartlab.college.edu",)

    monkeypatch.setenv("SMARTLAB_ALLOWED_ORIGINS", "https://admin.college.edu, https://smartlab.college.edu")
    assert resolve_allowed_origins() == (
        "https://admin.college.edu",
        "https://smartlab.college.edu",
    )
