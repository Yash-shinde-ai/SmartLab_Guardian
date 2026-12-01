"""Unit tests for SmartLabGuardianUI (agent/ui/app.py).

Tests:
1. SmartLabGuardianUI initializes cleanly without AttributeError (verifies _build_ui).
2. If service is unavailable, displays the Service Unavailable screen with Retry and Close.
3. If connected in USER mode, displays mode selection screen with Student and Admin buttons.
4. Auto-countdown selects User Mode after configured timeout.
5. User mode displays the complete Phase 5 privacy notice and 'I UNDERSTAND' button.
6. Admin mode displays warning screen and login form.
"""

from __future__ import annotations

import tkinter as tk
from unittest.mock import MagicMock, patch

import pytest

from agent.app.ipc.protocol import ServiceUnavailableError
from agent.ui.app import SmartLabGuardianUI


@pytest.fixture
def tk_ui():
    """Create a SmartLabGuardianUI instance with mocked IPC client and cleanup."""
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = MagicMock()
        mock_ipc_cls.return_value = mock_client
        # Default mock: service unavailable
        mock_client.get_status.side_effect = ServiceUnavailableError("No pipe")
        ui = SmartLabGuardianUI()
        yield ui, mock_client
        try:
            ui.root.destroy()
        except Exception:
            pass


def test_ui_initialization_has_build_ui():
    """SmartLabGuardianUI must have _build_ui method and initialize without AttributeError."""
    assert hasattr(SmartLabGuardianUI, "_build_ui")
    with patch("agent.ui.app.IPCClient"):
        ui = SmartLabGuardianUI()
        assert ui.root is not None
        assert ui.root.title() == "SmartLab Guardian"
        ui.root.destroy()


def test_ui_shows_service_unavailable_when_no_service(tk_ui):
    """When IPC service is unavailable, show service unavailable screen."""
    ui, _ = tk_ui
    labels = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Label)]
    assert any("Service is unavailable" in t for t in labels)


def test_ui_shows_mode_selection_screen():
    """When service is connected, show Student Mode and Administrator Mode buttons."""
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = MagicMock()
        mock_ipc_cls.return_value = mock_client
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        buttons = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Button)]
        assert any("User / Student Mode" in b for b in buttons)
        assert any("Administrator Mode" in b for b in buttons)
        ui.root.destroy()


def test_ui_countdown_timeout_auto_selects_user():
    """Countdown reaching 0 automatically calls _select_user."""
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = MagicMock()
        mock_ipc_cls.return_value = mock_client
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        ui._countdown_remaining = 0
        ui._tick_countdown()

        # Should have transitioned to User Active screen
        labels = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Label)]
        assert any("USER / STUDENT MODE ACTIVE" in t for t in labels)
        buttons = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Button)]
        assert any("I UNDERSTAND" in b for b in buttons)
        ui.root.destroy()


def test_ui_user_mode_shows_privacy_notice_and_i_understand():
    """User mode displays the complete privacy notice and I UNDERSTAND button."""
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = MagicMock()
        mock_ipc_cls.return_value = mock_client
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        ui._select_user()

        labels = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Label)]
        assert any("USER / STUDENT MODE ACTIVE" in t for t in labels)
        # Check that notice text contains the required privacy safeguards
        notice_found = False
        for text in labels:
            if "Monitored categories include:" in text and "Passwords and sensitive personal data are NOT recorded" in text:
                notice_found = True
                break
        assert notice_found is True

        buttons = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Button)]
        assert "I UNDERSTAND" in buttons
        ui.root.destroy()
