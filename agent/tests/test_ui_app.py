"""Unit tests for SmartLabGuardianUI (agent/ui/app.py).

Tests:
1. SmartLabGuardianUI initializes cleanly without AttributeError (verifies _build_ui).
2. If service is unavailable, displays the Service Unavailable screen with Retry and Close.
3. If connected in USER mode, displays mode selection screen with Student and Admin buttons.
4. Auto-countdown selects User Mode after configured timeout.
5. User mode displays the complete Phase 5 privacy notice and 'I UNDERSTAND' button.
6. Administrator selection opens the configured browser login without native authentication.
"""

from __future__ import annotations

import tkinter as tk
from unittest.mock import MagicMock, patch

import pytest

from agent.app.core.config import validate_dashboard_login_url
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
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}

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
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}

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
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}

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


def test_pending_admin_screen_preserves_student_privileges_and_has_safe_cancel():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "ADMIN_PENDING",
                "agent_mode": "USER / STUDENT MODE",
            },
        }
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]
        buttons = [widget for widget in ui.root.winfo_children() if isinstance(widget, tk.Button)]

        assert any(
            "Administrator authorization pending, Student privileges remain." == text
            for text in labels
        )
        cancel_button = next(button for button in buttons if "Cancel and return" in button.cget("text"))
        cancel_button.invoke()

        mock_client.request_user_mode.assert_called_once_with()
        assert any(
            "USER / STUDENT MODE ACTIVE" in widget.cget("text")
            for widget in ui.root.winfo_children()
            if isinstance(widget, tk.Label)
        )
        ui.root.destroy()


def test_window_close_requests_cancellation_of_pending_admin_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "ADMIN_PENDING",
                "agent_mode": "USER / STUDENT MODE",
            },
        }
        mock_client.request_user_mode.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        ui._on_window_close()

        mock_client.request_user_mode.assert_called_once_with()
        with pytest.raises(tk.TclError):
            ui.root.winfo_exists()


def test_ui_displays_agent_enrollment_status_banner():
    """Mode selection displays backend authentication/enrollment state without secrets."""
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = MagicMock()
        mock_ipc_cls.return_value = mock_client
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "auth_state": "UNENROLLED",
                "auth_diagnostic": "Device token missing; workstation requires enrollment.",
            },
        }

        ui = SmartLabGuardianUI()
        labels = [w.cget("text") for w in ui.root.winfo_children() if isinstance(w, tk.Label)]
        assert any("UNENROLLED" in t and "requires enrollment" in t for t in labels)
        ui.root.destroy()


def test_unenrolled_initial_screen_prominently_shows_connection_and_mode_choices():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": False,
                "auth_state": "UNENROLLED",
                "auth_diagnostic": "Device token missing; workstation requires enrollment.",
            },
        }

        ui = SmartLabGuardianUI()
        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]
        buttons = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Button)]

        enrollment_labels = [
            widget.cget("text")
            for widget in ui._enrollment_frame.winfo_children()
            if isinstance(widget, tk.Label)
        ]
        enrollment_buttons = [
            widget.cget("text")
            for widget in ui._enrollment_frame.winfo_children()
            if isinstance(widget, tk.Button)
        ]
        assert any("CONNECT WORKSTATION" in text for text in enrollment_labels)
        assert "Connect Workstation" in enrollment_buttons
        assert ui._enrollment_code_entry is not None
        assert ui._enrollment_code_entry.cget("show") == "•"
        assert any("User / Student Mode" in text for text in buttons)
        assert any("Administrator Mode" in text for text in buttons)
        ui.root.destroy()


def test_authenticated_initial_screen_does_not_ask_for_enrollment():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": True,
                "auth_state": "AUTHENTICATED",
                "auth_diagnostic": "Authenticated with backend.",
            },
        }

        ui = SmartLabGuardianUI()
        assert ui._enrollment_code_entry is None
        assert ui._enrollment_frame is None
        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]
        assert any("Agent connection: AUTHENTICATED" in text for text in labels)
        ui.root.destroy()


def test_authenticated_state_without_backend_confirmation_is_not_shown_as_authenticated():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": False,
                "auth_state": "AUTHENTICATED",
            },
        }

        ui = SmartLabGuardianUI()
        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]

        assert any("Agent connection: UNVERIFIED" in text for text in labels)
        assert ui._enrollment_code_entry is not None
        ui.root.destroy()


def test_backend_unavailable_does_not_prompt_for_enrollment_when_credential_is_enrolled():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": True,
                "auth_state": "BACKEND_UNAVAILABLE",
                "auth_diagnostic": "Backend unavailable during heartbeat; retrying.",
            },
        }

        ui = SmartLabGuardianUI()
        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]

        assert any("BACKEND_UNAVAILABLE" in text for text in labels)
        assert ui._enrollment_code_entry is None
        ui.root.destroy()


def test_ui_retries_after_ipc_service_loss_and_recovers():
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": False,
                "auth_state": "UNENROLLED",
            },
        }

        ui = SmartLabGuardianUI()
        mock_client.get_status.side_effect = ServiceUnavailableError("No pipe")
        ui._auth_poll_job = None
        ui._refresh_auth_status()

        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]
        assert any("Service is unavailable" in text for text in labels)
        assert ui._service_retry_job is not None

        mock_client.get_status.side_effect = None
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": True,
                "auth_state": "AUTHENTICATED",
                "auth_diagnostic": "Authenticated with backend.",
            },
        }
        ui._retry_service_connection()

        labels = [widget.cget("text") for widget in ui.root.winfo_children() if isinstance(widget, tk.Label)]
        assert any("Agent connection: AUTHENTICATED" in text for text in labels)
        assert ui._enrollment_code_entry is None
        ui.root.destroy()


def test_ui_accepts_one_time_enrollment_code_without_displaying_it():
    code = "A" * 43
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {
                "mode_state": "USER",
                "enrolled": False,
                "auth_state": "UNENROLLED",
                "auth_diagnostic": "Device token missing; workstation requires enrollment.",
            },
        }
        mock_client.submit_workstation_enrollment_code.return_value = {
            "ok": True,
            "data": {
                "auth_state": "ENROLLING",
                "diagnostic": "Enrollment code stored securely.",
            },
        }

        ui = SmartLabGuardianUI()
        assert ui._enrollment_code_entry is not None
        ui._enrollment_code_entry.insert(0, code)
        ui._submit_workstation_enrollment_code()

        mock_client.submit_workstation_enrollment_code.assert_called_once_with(code)
        assert ui._enrollment_code_entry.get() == ""
        visible_text = " ".join(
            widget.cget("text")
            for widget in ui.root.winfo_children()
            if isinstance(widget, tk.Label)
        )
        assert code not in visible_text
        assert "backend authentication is pending" in ui._enrollment_status_label.cget("text").lower()
        ui.root.destroy()


def test_admin_selection_hands_off_to_configured_browser_without_ipc_credentials(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    login_url = "https://guardian.example.test/login"
    monkeypatch.setenv("SMARTLAB_DASHBOARD_LOGIN_URL", login_url)
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        with patch("agent.ui.app.webbrowser.open", return_value=True) as open_browser:
            ui._select_admin()

        open_browser.assert_called_once_with(login_url, new=2)
        mock_client.request_admin_mode.assert_not_called()
        mock_client.submit_admin_login.assert_not_called()
        mock_client.request_user_mode.assert_not_called()
        assert ui._service_status["mode_state"] == "USER"
        with pytest.raises(tk.TclError):
            ui.root.winfo_exists()


def test_admin_handoff_failure_keeps_retry_and_student_choices(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {"ok": True, "data": {"mode_state": "USER"}}

        ui = SmartLabGuardianUI()
        with patch("agent.ui.app.webbrowser.open", return_value=False):
            ui._select_admin()

        assert ui._handoff_in_progress is False
        assert ui._admin_button is not None
        assert ui._admin_button.cget("state") == tk.NORMAL
        assert ui._handoff_status_label is not None
        assert "Check the default browser" in ui._handoff_status_label.cget("text")
        assert any(
            "User / Student Mode" in widget.cget("text")
            for widget in ui.root.winfo_children()
            if isinstance(widget, tk.Button)
        )
        mock_client.request_admin_mode.assert_not_called()
        ui.root.destroy()


def test_repeated_admin_click_does_not_launch_multiple_browsers(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_ipc_cls.return_value.get_status.return_value = {
            "ok": True,
            "data": {"mode_state": "USER"},
        }
        ui = SmartLabGuardianUI()

        def reenter_handoff(_url, **_kwargs):
            ui._select_admin()
            return True

        with patch("agent.ui.app.webbrowser.open", side_effect=reenter_handoff) as open_browser:
            ui._select_admin()

        open_browser.assert_called_once()
        with pytest.raises(tk.TclError):
            ui.root.winfo_exists()


def test_legacy_admin_session_is_logged_out_without_showing_native_admin_interface(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("agent.ui.app.IPCClient") as mock_ipc_cls:
        mock_client = mock_ipc_cls.return_value
        mock_client.get_status.return_value = {
            "ok": True,
            "data": {"mode_state": "ADMIN_ACTIVE"},
        }
        mock_client.logout_admin.return_value = {
            "ok": True,
            "data": {
                "mode_state": "ADMIN_LOGGED_OUT",
                "server_revoked": False,
                "retryable": True,
            },
        }

        ui = SmartLabGuardianUI()

        mock_client.logout_admin.assert_called_once_with()
        labels = [
            widget.cget("text")
            for widget in ui.root.winfo_children()
            if isinstance(widget, tk.Label)
        ]
        buttons = [
            widget.cget("text")
            for widget in ui.root.winfo_children()
            if isinstance(widget, tk.Button)
        ]
        assert not any("ADMINISTRATOR MODE ACTIVE" in text for text in labels)
        assert any("server logout could not be confirmed" in text for text in labels)
        assert "Retry native session logout" in buttons
        ui.root.destroy()


@pytest.mark.parametrize(
    "login_url",
    [
        "http://dashboard.example.test/login",
        "https://user@dashboard.example.test/login",
        "https://dashboard.example.test/dashboard",
        "https://dashboard.example.test/login?next=/dashboard",
        "https://dashboard.example.test/login#session",
    ],
)
def test_dashboard_login_url_rejects_unsafe_or_non_login_urls(login_url):
    with pytest.raises(ValueError):
        validate_dashboard_login_url(login_url)


def test_dashboard_login_url_allows_local_development_default():
    assert validate_dashboard_login_url("http://localhost:5173/login") == (
        "http://localhost:5173/login"
    )
