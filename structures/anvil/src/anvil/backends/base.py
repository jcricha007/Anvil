from typing import Protocol

from ..models import AnalysisCase, AnalysisResult


class SolverBackend(Protocol):
    """A host may inject an adapter without changing the case or UI contracts."""

    def solve(self, case: AnalysisCase) -> AnalysisResult: ...
