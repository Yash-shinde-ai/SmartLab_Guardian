"""Tests for ModeManager and ModeStateMachine (agent/app/core/mode.py).

Coverage:
  • Default state is USER
  • select_mode() falls back to STUDENT on no selection (backward compat)
  • begin_admin_attempt → ADMIN_PENDING
  • cancel_admin_attempt → USER
  • authorize_admin → ADMIN_ACTIVE, session snapshot available
  • logout_admin → ADMIN_LOGGED_OUT, session cleared
  • expire_admin → ADMIN_EXPIRED, session cleared
  • reset_to_user → USER from any state, session cleared
  • agent_mode property maps states correctly
  • state_snapshot() includes admin session data when ADMIN_ACTIVE
  • state_snapshot() is safe to call from any state
  • Thread safety: concurrent reads and writes do not raise
"""

import threading

import pytest

from agent.app.core.mode import (
    AdminSessionSnapshot,
    AgentMode,
    ModeManager,
    ModeState,
    ModeStateMachine,
    select_mode,
)


# ---------------------------------------------------------------------------
# ModeStateMachine (low-level, no threading)
# ---------------------------------------------------------------------------

def test_mode_state_machine_starts_in_user():
    m = ModeStateMachine()
    assert m.state is ModeState.USER


def test_mode_state_machine_full_admin_cycle():
    m = ModeStateMachine()
    assert m.admin_attempt() is ModeState.ADMIN_PENDING
    assert m.authorize() is ModeState.ADMIN_ACTIVE
    assert m.expire() is ModeState.ADMIN_EXPIRED


def test_mode_state_machine_logout():
    m = ModeStateMachine()
    m.admin_attempt()
    m.authorize()
    assert m.logout() is ModeState.ADMIN_LOGGED_OUT


def test_mode_state_machine_reset():
    m = ModeStateMachine()
    m.admin_attempt()
    assert m.reset_to_user() is ModeState.USER


# ---------------------------------------------------------------------------
# select_mode (backward compat)
# ---------------------------------------------------------------------------

def test_select_mode_defaults_to_student():
    assert select_mode(None, 15) is AgentMode.STUDENT


def test_select_mode_honours_explicit_selection():
    assert select_mode(AgentMode.ADMINISTRATOR, 15) is AgentMode.ADMINISTRATOR
    assert select_mode(AgentMode.STUDENT, 15) is AgentMode.STUDENT


# ---------------------------------------------------------------------------
# ModeManager
# ---------------------------------------------------------------------------

def _make_session() -> AdminSessionSnapshot:
    return AdminSessionSnapshot(
        admin_session_id="s-001",
        admin_id="a-001",
        role="LAB_ADMIN",
        device_id="PC-01",
        started_at="2026-01-01T00:00:00+00:00",
        expires_at="2026-01-01T00:30:00+00:00",
        status="ACTIVE",
    )


def test_mode_manager_default_state():
    mgr = ModeManager()
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT


def test_mode_manager_begin_admin_attempt():
    mgr = ModeManager()
    state = mgr.begin_admin_attempt("evt-111")
    assert state is ModeState.ADMIN_PENDING


def test_mode_manager_cancel_returns_to_user():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-222")
    state = mgr.cancel_admin_attempt()
    assert state is ModeState.USER
    assert mgr.admin_session_snapshot() is None


def test_mode_manager_authorize_sets_admin_active():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-333")
    snap = _make_session()
    state = mgr.authorize_admin(snap)
    assert state is ModeState.ADMIN_ACTIVE
    assert mgr.agent_mode is AgentMode.ADMINISTRATOR
    stored = mgr.admin_session_snapshot()
    assert stored is not None
    assert stored.admin_session_id == "s-001"
    assert stored.role == "LAB_ADMIN"


def test_mode_manager_logout_clears_session():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-444")
    mgr.authorize_admin(_make_session())
    state = mgr.logout_admin()
    assert state is ModeState.ADMIN_LOGGED_OUT
    assert mgr.admin_session_snapshot() is None
    assert mgr.agent_mode is AgentMode.STUDENT


def test_mode_manager_expire_clears_session():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-555")
    mgr.authorize_admin(_make_session())
    state = mgr.expire_admin()
    assert state is ModeState.ADMIN_EXPIRED
    assert mgr.admin_session_snapshot() is None


def test_mode_manager_reset_from_active():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-666")
    mgr.authorize_admin(_make_session())
    state = mgr.reset_to_user()
    assert state is ModeState.USER
    assert mgr.admin_session_snapshot() is None


def test_mode_manager_state_snapshot_no_session():
    mgr = ModeManager()
    snap = mgr.state_snapshot()
    assert snap["mode_state"] == "USER"
    assert snap["agent_mode"] == "USER / STUDENT MODE"
    assert "admin_session" not in snap


def test_mode_manager_state_snapshot_with_session():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-777")
    mgr.authorize_admin(_make_session())
    snap = mgr.state_snapshot()
    assert snap["mode_state"] == "ADMIN_ACTIVE"
    assert snap["admin_session"]["role"] == "LAB_ADMIN"


def test_mode_manager_admin_session_as_dict():
    sess = _make_session()
    d = sess.as_dict()
    assert d["admin_session_id"] == "s-001"
    assert d["status"] == "ACTIVE"
    # No secret token in the dict
    assert "token" not in d
    assert "password" not in d


def test_mode_manager_thread_safety():
    """Concurrent reads and writes must not raise exceptions."""
    mgr = ModeManager()
    errors = []

    def writer():
        try:
            for _ in range(50):
                mgr.begin_admin_attempt("evt-thread")
                mgr.authorize_admin(_make_session())
                mgr.logout_admin()
                mgr.reset_to_user()
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            for _ in range(100):
                _ = mgr.state_snapshot()
                _ = mgr.agent_mode
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer) for _ in range(3)] + \
              [threading.Thread(target=reader) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert errors == [], f"Thread safety errors: {errors}"


# ---------------------------------------------------------------------------
# Mode timeout scenario — service defaults to USER
# ---------------------------------------------------------------------------

def test_mode_manager_timeout_scenario_defaults_to_user():
    """If no admin selection occurs, the mode manager stays in USER state.
    This models the SMARTLAB_MODE_SELECTION_TIMEOUT behaviour."""
    mgr = ModeManager()
    # No calls made — represents timeout with no selection
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT


def test_pending_admin_attempt_can_be_cancelled_without_exposing_its_event_id():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-private")

    cancelled, event_id = mgr.cancel_pending_admin_attempt("evt-private")

    assert cancelled is True
    assert event_id == "evt-private"
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT
    assert "evt-private" not in str(mgr.state_snapshot())


def test_pending_admin_attempt_rejects_stale_cancel_and_expires_at_ttl():
    mgr = ModeManager()
    mgr.begin_admin_attempt("evt-private", now_monotonic=10.0)

    cancelled, event_id = mgr.cancel_pending_admin_attempt("evt-stale")
    assert cancelled is False
    assert event_id is None
    assert mgr.state is ModeState.ADMIN_PENDING

    expired, event_id = mgr.expire_pending_admin_attempt(300, now_monotonic=309.0)
    assert expired is False
    assert event_id is None

    expired, event_id = mgr.expire_pending_admin_attempt(300, now_monotonic=310.0)
    assert expired is True
    assert event_id == "evt-private"
    assert mgr.state is ModeState.USER
    assert mgr.agent_mode is AgentMode.STUDENT
