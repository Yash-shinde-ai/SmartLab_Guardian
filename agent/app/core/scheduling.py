from datetime import date, datetime, time

from .decision import ScheduleState


def _coerce_date(value: date | str | None) -> date | None:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    return date.fromisoformat(value)


def _coerce_time(value: time | str) -> time:
    if isinstance(value, time):
        return value
    return time.fromisoformat(value)


class ScheduleEvaluator:
    def evaluate(self, schedules: list[dict], at: datetime) -> ScheduleState:
        enabled = [schedule for schedule in schedules if schedule.get("enabled", True)]
        if not enabled:
            return ScheduleState.NO_SCHEDULE
        weekday = at.weekday()
        current_date = at.date()
        current_time = at.time()
        matching = []
        for schedule in enabled:
            sched_date = _coerce_date(schedule.get("schedule_date"))
            if sched_date is not None:
                if sched_date == current_date:
                    matching.append(schedule)
            elif schedule.get("weekday") in (None, weekday):
                matching.append(schedule)
        if not matching:
            return ScheduleState.NO_SCHEDULE
        if any(_coerce_time(schedule["start_time"]) <= current_time <= _coerce_time(schedule["end_time"]) for schedule in matching):
            return ScheduleState.ACTIVE_SCHEDULE
        if any(current_time > _coerce_time(schedule["end_time"]) for schedule in matching):
            return ScheduleState.POST_SCHEDULE
        return ScheduleState.NO_SCHEDULE