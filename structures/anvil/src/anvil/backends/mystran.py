"""Native MYSTRAN adapter; no SolidsPy import or reference solve required."""

from dataclasses import dataclass
from pathlib import Path

from ..models import AnalysisCase, AnalysisResult


@dataclass
class MystranBackend:
    executable: str | Path | None = None
    timeout_s: float = 120
    diagnostics_root: str | Path = "runs"

    def solve(self, case: AnalysisCase) -> AnalysisResult:
        from ..mystran_native import solve_mystran
        return solve_mystran(case, self.diagnostics_root, executable=self.executable,
                             timeout_s=self.timeout_s)
