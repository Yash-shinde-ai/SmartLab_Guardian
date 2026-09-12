from datetime import datetime, time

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