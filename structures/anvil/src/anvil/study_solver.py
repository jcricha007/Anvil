"""Shared study solver selection and immutable per-level provenance checks."""

from .models import CaseError


def upgrade_study_request(data):
    # Legacy request documents had no selected solver and always used SolidsPy
    # through the CLI. Normalize their effective default into the new contract.
    if isinstance(data, dict) and data.get("schema_version") == "1.0":
        if data.get("backend", "solidspy") != "solidspy":
            raise ValueError("Legacy study schema 1.0 cannot select a native backend; use 1.1.")
        return dict(data, schema_version="1.1")
    return data


def prepare_study_backend(request, backend):
    selected = request.backend if backend is None else backend
    if isinstance(selected, str):
        if selected not in {"solidspy", "mystran", "kratos"}:
            raise CaseError(f"Unknown study backend {selected!r}; select solidspy, mystran or kratos, or inject an adapter.")
        request = type(request).model_validate(dict(request.model_dump(), backend=selected))
    return request, selected


def check_study_result_backend(request, result, previous):
    if result.backend != request.backend:
        raise CaseError("Study result backend differs from the selected backend; mixed-solver studies are rejected.")
    if previous is not None and result.backend_version != previous.backend_version:
        raise CaseError("Solver version changed during the study; mixed-version studies are rejected.")


def check_study_report_backend(request, levels, stop_reason, failure, failed_level):
    for row in levels:
        if row.backend != request.backend or row.backend_version != levels[0].backend_version:
            raise ValueError("Study levels must use the selected backend and a single solver version.")
    if stop_reason == "solver_failed":
        if not failure or failed_level != len(levels)+1 or failed_level > request.max_levels:
            raise ValueError("Solver failure requires its message and the next uncompleted level number.")
    elif failure is not None or failed_level is not None:
        raise ValueError("Only a failed study may record solver failure details.")
