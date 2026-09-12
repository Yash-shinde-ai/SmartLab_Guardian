from datetime import datetime

from .decision import ScheduleState


class ScheduleEvaluator:
    def evaluate(self, schedules: list[dict], at: datetime) -> ScheduleState:
        enabled = [schedule for schedule in schedules if schedule.get("enabled", True)]
        if not enabled:
            return ScheduleState.NO_SCHEDULE
        weekday = at.weekday()
        matching = [schedule for schedule in enabled if schedule.get("schedule_date") == at.date() or (schedule.get("schedule_date") is None and schedule.get("weekday") == weekday)]
        if not matching:
            return ScheduleState.NO_SCHEDULE
        if any(schedule["start_time"] <= at.time() <= schedule["end_time"] for schedule in matching):
            return ScheduleState.ACTIVE_SCHEDULE
        if any(at.time() > schedule["end_time"] for schedule in matching):
            return ScheduleState.POST_SCHEDULE
        return ScheduleState.NO_SCHEDULE