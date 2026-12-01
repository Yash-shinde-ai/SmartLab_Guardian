from agent.app.monitoring.activity import UserActivityMonitor


def build_monitor(ticks: dict[str, int]) -> UserActivityMonitor:
    return UserActivityMonitor(
        clock=lambda: 1_700_000_000.0,
        last_input_fn=lambda: (True, ticks["last_input"]),
        tick_fn=lambda: ticks["current"],
        session_fn=lambda: (1, 1),
    )


def test_idle_time_increases_without_new_input():
    ticks = {"last_input": 8_000, "current": 10_000}
    monitor = build_monitor(ticks)

    first = monitor.current_state()
    ticks["current"] += 2_500
    second = monitor.current_state()

    assert first.idle_seconds == 2.0
    assert second.idle_seconds == 4.5


def test_idle_time_resets_after_new_input():
    ticks = {"last_input": 8_000, "current": 10_000}
    monitor = build_monitor(ticks)

    assert monitor.current_state().idle_seconds == 2.0
    ticks["current"] += 2_500
    ticks["last_input"] = ticks["current"]

    assert monitor.current_state().idle_seconds == 0.0


def test_tick_conversion_uses_milliseconds_to_seconds():
    ticks = {"last_input": 12_345, "current": 32_345}

    state = build_monitor(ticks).current_state()

    assert state.idle_seconds == 20.0


def test_tick_arithmetic_handles_unsigned_32_bit_wraparound():
    ticks = {"last_input": 0xFFFFFFF0, "current": 0x10}

    state = build_monitor(ticks).current_state()

    assert state.idle_seconds == 0.032


def test_last_input_api_failure_reports_unavailable():
    monitor = UserActivityMonitor(
        clock=lambda: 1_700_000_000.0,
        last_input_fn=lambda: (False, 0),
        tick_fn=lambda: 10_000,
        session_fn=lambda: (1, 1),
    )

    state = monitor.current_state()

    assert state.idle_seconds is None
    assert state.last_interaction is None
    assert monitor.get_diagnostics()["success"] is False


def test_session_0_isolation_reports_unavailable():
    monitor = UserActivityMonitor(
        clock=lambda: 1_700_000_000.0,
        last_input_fn=lambda: (True, 5_000),
        tick_fn=lambda: 10_000,
        session_fn=lambda: (0, 1),  # Process in session 0, console session 1
    )

    state = monitor.current_state()

    assert state.idle_seconds is None
    assert state.last_interaction is None
    assert monitor.get_diagnostics()["error"] == "session_0_isolation_mismatch"

