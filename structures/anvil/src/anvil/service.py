"""One application service used by standalone and embedded callers."""

from .backends.base import SolverBackend
from .models import AnalysisCase, AnalysisResult, CaseError


def solve_case(case: AnalysisCase | dict, *, backend: str | SolverBackend = "solidspy") -> AnalysisResult:
    # Revalidate mutable models at the boundary, including nested list edits.
    case = AnalysisCase.model_validate(case.model_dump() if isinstance(case, AnalysisCase) else case)
    if isinstance(backend, str):
        if backend == "solidspy":
            from .backends.solidspy import SolidsPyBackend
            backend = SolidsPyBackend()
        elif backend == "mystran":
            from .backends.mystran import MystranBackend
            backend = MystranBackend()
        elif backend == "kratos":
            from .backends.kratos import KratosBackend
            backend = KratosBackend()
        else:
            raise CaseError(f"Backend {backend!r} is not implemented. Available: solidspy, mystran, kratos.")
    return backend.solve(case)
