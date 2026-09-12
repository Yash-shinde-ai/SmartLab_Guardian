from .applications import ApplicationSession


class ApplicationSessionManager:
    def __init__(self) -> None:
        self.current: ApplicationSession | None = None

    def observe(self, process_name: str | None, observed_at: float) -> tuple[ApplicationSession | None, ApplicationSession | None]:
        closed = None
        if process_name is None:
            closed = self.finish(observed_at)
        elif self.current is None:
            self.current = ApplicationSession(process_name, observed_at)
        elif self.current.process_name != process_name:
            closed = self.finish(observed_at)
            self.current = ApplicationSession(process_name, observed_at)
        return closed, self.current

    def finish(self, ended_at: float) -> ApplicationSession | None:
        if self.current is None:
            return None
        finished = ApplicationSession(self.current.process_name, self.current.started_at, ended_at)
        self.current = None
        return finished
