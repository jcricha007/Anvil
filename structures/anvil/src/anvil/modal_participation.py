"""Translational participation in CalculiX's free-DOF mass convention.

R is a unit translation on free DOFs, zero on constrained DOFs. This is NOT
the full-body base-acceleration influence vector (which includes M_fc).
Every quantity is rederived from the sealed native matrix and mode vectors.
"""

from pathlib import Path
import re
import numpy as np
from .models import CaseError
from .eigen_results import UpperMatrix
from .mystran_native import _text

PARTICIPATION_TOLERANCE = 2e-5  # DAT vectors/tables are printed at limited precision.
CONVENTION = "CalculiX free-DOF unit translations; constrained components of R are zero"
WARNINGS = [
    "Reference mass R_f^T M_ff R_f excludes constrained-DOF coupling; it differs from physical mesh mass.",
    "Effective-mass fractions use that reference mass, not full-body base acceleration or physical mesh mass.",
    "Participation signs follow arbitrary mode signs. Mass-normalized shapes have units kg^-1/2, not metres.",
    "Captured mass is a truncation diagnostic, not a dynamic-response accuracy certificate. No damping or forcing is solved.",
    "Repeated modes may rotate; compare their combined effective mass and eigenspace.",
]


def modal_matrix(request, directory):
    if request.analysis != "modal":
        raise CaseError(
            "Participation and mass tracking require unloaded modal analysis."
        )
    lines = _text(Path(directory) / "matrices/model.dof").splitlines()
    if any(not re.fullmatch(r"\d+\.[123]", s.strip()) for s in lines):
        raise CaseError("Invalid modal free-DOF map.")
    dofs = np.array([tuple(map(int, s.split("."))) for s in lines], dtype=int)
    fixed = {(s.node + 1, d) for s in request.case.supports for d in s.dofs}
    expected = {
        (n + 1, d) for n in range(len(request.case.mesh.nodes)) for d in (1, 2, 3)
    } - fixed
    if len(dofs) != len(expected) or set(map(tuple, dofs)) != expected:
        raise CaseError("Modal free-DOF map differs from supports.")
    indices = (dofs[:, 0] - 1) * 3 + dofs[:, 1] - 1
    return UpperMatrix(Path(directory) / "matrices/model.mas", len(dofs)), indices


def matrix_columns(matrix, columns):
    return np.column_stack([matrix.dot(v) for v in np.asarray(columns).T])


def participation_values(vectors, matrix, directions):
    """Vectors are columns; outputs are invariant to nonzero mode rescaling."""
    x, r = np.asarray(vectors, float), np.asarray(directions, float)
    mx, mr = matrix_columns(matrix, x), matrix_columns(matrix, r)
    mass = np.sum(x * mx, axis=0)
    reference = np.sum(r * mr, axis=0)
    active = np.any(r != 0, axis=0)
    if (
        not np.isfinite(mx).all()
        or not np.isfinite(mr).all()
        or np.any(mass <= 0)
        or np.any(reference[active] <= 0)
        or np.any(reference[~active] != 0)
    ):
        raise CaseError("Nonpositive/nonfinite modal mass metric.")
    normalized = x / np.sqrt(mass)
    p = normalized.T @ mr
    effective = p**2
    fractions = effective / np.where(active, reference, 1.0)
    cumulative = np.cumsum(fractions, axis=0)
    gram = normalized.T @ matrix_columns(matrix, normalized)
    if (
        not np.isfinite(cumulative).all()
        or np.max(cumulative) > 1 + 2e-4
        or np.max(np.abs(gram - np.eye(len(mass)))) > 2e-4
    ):
        raise CaseError(
            "Modal basis is not mass-orthonormal or exceeds reference mass."
        )
    return dict(
        mass=mass,
        reference=reference,
        participation=p,
        effective=effective,
        fractions=fractions,
        cumulative=cumulative,
        normalized=normalized,
        active=active,
    )


def _native_tables(request, directory):
    lines = _text(Path(directory) / "native/model.dat").splitlines()
    compact = [re.sub(r"\s+", "", s) for s in lines]
    headings = [
        "PARTICIPATIONFACTORS",
        "EFFECTIVEMODALMASS",
        "TOTALEFFECTIVEMASS",
        "FRACTIONOFTOTALS",
        "EIGENVALUENUMBER1",
    ]
    positions = []
    for h in headings:
        found = [i for i, s in enumerate(compact) if s == h]
        if len(found) != 1:
            raise CaseError("Missing/duplicate native modal participation heading.")
        positions.append(found[0])
    if positions != sorted(positions):
        raise CaseError("Reordered native participation tables.")
    tables = []
    total = None
    for start, end in zip(positions, positions[1:]):
        rows = []
        for line in lines[start + 1 : end]:
            tokens = line.split()
            if not tokens or tokens[0] in {"MODE", "X-COMPONENT"}:
                continue
            is_total = tokens[0] == "TOTAL"
            try:
                values = [float(s.replace("D", "E")) for s in tokens[int(is_total) :]]
            except ValueError as exc:
                raise CaseError("Invalid native participation table row.") from exc
            if not np.isfinite(values).all():
                raise CaseError("Nonfinite native participation table.")
            if is_total:
                if total is not None or start != positions[1] or len(values) != 6:
                    raise CaseError("Invalid native effective-mass total.")
                total = np.array(values)
            else:
                rows.append(values)
        try:
            tables.append(np.array(rows))
        except ValueError as exc:
            raise CaseError("Inconsistent native participation rows.") from exc
    p, e, reference, fraction = tables
    for t in (p, e):
        if t.shape != (request.modes, 7) or not np.array_equal(
            t[:, 0], np.arange(1, request.modes + 1)
        ):
            raise CaseError("Incomplete/duplicate native participation mode IDs.")
    if reference.shape != (1, 6) or fraction.shape != (1, 6) or total is None:
        raise CaseError("Incomplete native participation summaries.")
    if (
        np.any(e[:, 1:] < 0)
        or np.any(reference < 0)
        or np.any(fraction < 0)
        or np.any(total < 0)
    ):
        raise CaseError("Invalid native effective mass.")
    return p[:, 1:4], e[:, 1:4], reference[0, :3], fraction[0, :3], total[:3]


def modal_participation(request, result, directory):
    matrix, indices = modal_matrix(request, directory)
    shapes = np.array([m["shape_unit_peak"] for m in result["modes"]])
    vectors = shapes.reshape(request.modes, -1).T[indices]
    directions = np.eye(3)[indices % 3]
    values = participation_values(vectors, matrix, directions)
    native_p, native_e, native_r, native_f, native_total = _native_tables(
        request, directory
    )
    ref, p, e = values["reference"], values["participation"], values["effective"]
    active = values["active"]
    scale = np.where(active, ref, np.max(ref))
    # CalculiX prints a fraction of one for a zero reference mass. Report null
    # for these axes so the UI never presents that placeholder as 100% capture.
    expected_fraction = np.where(active, values["cumulative"][-1], 1.0)
    checks = dict(
        participation_scaled=float(np.max(np.abs(native_p - p) / np.sqrt(scale))),
        effective_mass_scaled=float(np.max(np.abs(native_e - e) / scale)),
        reference_mass_relative=float(np.max(np.abs(native_r - ref) / scale)),
        captured_fraction_absolute=float(np.max(np.abs(native_f - expected_fraction))),
        captured_mass_scaled=float(
            np.max(np.abs(native_total - e.sum(axis=0)) / scale)
        ),
    )
    if any(v > PARTICIPATION_TOLERANCE for v in checks.values()):
        raise CaseError(
            "Native participation/mass tables do not reproduce from native matrix and shapes."
        )
    frequencies = [m["frequency_hz"] for m in result["modes"]]
    if any(a > b for a, b in zip(frequencies, frequencies[1:])):
        raise CaseError(
            "Modal frequencies must be ordered for cumulative mass reporting."
        )
    rows = []
    for i, mode in enumerate(result["modes"]):
        rows.append(
            dict(
                mode=mode["mode"],
                frequency_hz=mode["frequency_hz"],
                unit_peak_generalized_mass_kg=float(values["mass"][i]),
                participation_sqrt_kg=p[i].tolist(),
                effective_mass_kg=e[i].tolist(),
                effective_mass_fraction=[
                    float(v) if active[j] else None
                    for j, v in enumerate(values["fractions"][i])
                ],
                cumulative_mass_fraction=[
                    float(v) if active[j] else None
                    for j, v in enumerate(values["cumulative"][i])
                ],
            )
        )
    return dict(
        schema_version="1.0",
        kind="modal_participation",
        convention=CONVENTION,
        physical_mesh_mass_kg=result["mass_kg"],
        reference_mass_kg=ref.tolist(),
        active_translation_xyz=active.tolist(),
        modes=rows,
        checks=checks,
        tolerance=PARTICIPATION_TOLERANCE,
        passed=True,
        warnings=WARNINGS
        + (
            [
                "Axes with no free translational DOFs have zero reference mass and undefined (null) mass fractions."
            ]
            if not active.all()
            else []
        ),
    )
