from .decision import DecisionEngine, DecisionResult, WorkstationContext


class WorkstationStateEngine:
    """Evaluates workstation context without owning sensors or persistence."""

    def __init__(self, decision_engine: DecisionEngine | None = None) -> None:
        self.decision_engine = decision_engine or DecisionEngine()

    def evaluate(self, context: WorkstationContext) -> DecisionResult:
        return self.decision_engine.evaluate(context)