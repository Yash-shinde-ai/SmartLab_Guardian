from datetime import date, datetime, time

from agent.app.core.decision import ScheduleState
from agent.app.core.scheduling import ScheduleEvaluator


def test_schedule_evaluator_states():
    evaluator = ScheduleEvaluator()
    assert evaluator.evaluate([], datetime(2026, 8, 28, 15, 0)) is ScheduleState.NO_SCHEDULE
    schedule = {"weekday": 4, "schedule_date": None, "start_time": time(14), "end_time": time(17), "enabled": True}
    assert evaluator.evaluate([schedule], datetime(2026, 8, 28, 13, 0)) is ScheduleState.NO_SCHEDULE
    assert evaluator.evaluate([schedule], datetime(2026, 8, 28, 15, 0)) is ScheduleState.ACTIVE_SCHEDULE
    assert evaluator.evaluate([schedule], datetime(2026, 8, 28, 17, 30)) is ScheduleState.POST_SCHEDULE


def test_disabled_schedule_is_not_active():
    schedule = {"weekday": 4, "schedule_date": None, "start_time": time(14), "end_time": time(17), "enabled": False}
    assert ScheduleEvaluator().evaluate([schedule], datetime(2026, 8, 28, 15, 0)) is ScheduleState.NO_SCHEDULE


def test_daily_schedule_matches_every_weekday():
    evaluator = ScheduleEvaluator()
    daily = {"weekday": None, "schedule_date": None, "start_time": time(9), "end_time": time(12), "enabled": True}
    for dt in (
        datetime(2026, 8, 24, 10, 0),  # Monday
        datetime(2026, 8, 28, 10, 0),  # Friday
        datetime(2026, 8, 30, 10, 0),  # Sunday
    ):
        assert evaluator.evaluate([daily], dt) is ScheduleState.ACTIVE_SCHEDULE
    assert evaluator.evaluate([daily], datetime(2026, 8, 24, 8, 30)) is ScheduleState.NO_SCHEDULE
    assert evaluator.evaluate([daily], datetime(2026, 8, 24, 12, 30)) is ScheduleState.POST_SCHEDULE


def test_weekly_and_specific_date_schedules():
    evaluator = ScheduleEvaluator()
    weekly = {"weekday": 4, "schedule_date": None, "start_time": time(14), "end_time": time(17), "enabled": True}
    # Thursday must not match Friday weekly schedule
    assert evaluator.evaluate([weekly], datetime(2026, 8, 27, 15, 0)) is ScheduleState.NO_SCHEDULE

    specific = {"weekday": None, "schedule_date": date(2026, 8, 28), "start_time": time(10), "end_time": time(12), "enabled": True}
    assert evaluator.evaluate([specific], datetime(2026, 8, 28, 11, 0)) is ScheduleState.ACTIVE_SCHEDULE
    assert evaluator.evaluate([specific], datetime(2026, 8, 28, 12, 5)) is ScheduleState.POST_SCHEDULE
    # Same weekday one week later does not match specific date
    assert evaluator.evaluate([specific], datetime(2026, 9, 4, 11, 0)) is ScheduleState.NO_SCHEDULE


def test_evaluator_handles_iso_strings_and_ignores_disabled():
    evaluator = ScheduleEvaluator()
    disabled_daily = {"weekday": None, "schedule_date": None, "start_time": "08:00:00", "end_time": "20:00:00", "enabled": False}
    enabled_specific = {"weekday": None, "schedule_date": "2026-09-01", "start_time": "10:00:00", "end_time": "12:00:00", "enabled": True}
    assert evaluator.evaluate([disabled_daily, enabled_specific], datetime(2026, 9, 1, 11, 0)) is ScheduleState.ACTIVE_SCHEDULE
    assert evaluator.evaluate([disabled_daily, enabled_specific], datetime(2026, 9, 2, 11, 0)) is ScheduleState.NO_SCHEDULE