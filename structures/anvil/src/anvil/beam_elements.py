"""MYSTRAN 19 CBAR F06 engineering forces and section normal-stress checks.

Column/sign definitions follow upstream OFP3_ELFE_1D, WRITE_ELEM_ENGR_FORCE,
ONE_D_STRESS_OUTPUTS and WRITE_BAR at the recorded MYSTRAN source revision.
"""

import math
import re
import numpy as np
from .beams import validated_beam
from .models import SolveError

ELEMENT_TOLERANCE = 5e-5


def parse_beam_elements(text, count):
    if (
        type(count) is not int
        or not 1 <= count <= 200
        or "* * * END OF JOB * * *" not in text
    ):
        raise SolveError(
            "Beam element recovery requires a completed, bounded static report."
        )
    mode, active, subcase, pending = None, False, None, None
    seen, force, stress = set(), {}, {}

    def numbers(line, start, n):
        try:
            values = [
                float(line[start + 14 * i : start + 14 * (i + 1)].replace("D", "E"))
                for i in range(n)
            ]
            if not all(math.isfinite(v) for v in values):
                raise ValueError("nonfinite")
            return values
        except ValueError as exc:
            raise SolveError("Malformed CBAR fixed-width numeric row.") from exc

    for line in text.splitlines():
        compact = "".join(line.split())
        if compact.startswith("OUTPUTFORSUBCASE"):
            if compact != "OUTPUTFORSUBCASE1":
                raise SolveError("CBAR reader supports only static subcase 1.")
            subcase, mode, active = 1, None, False
        if "OUTPUTFOREIGENVECTOR" in compact:
            raise SolveError("Eigenvector CBAR output is unsupported.")
        candidate = (
            "force"
            if compact == "ELEMENTENGINEERINGFORCES"
            else (
                "stress"
                if compact == "ELEMENTSTRESSESINLOCALELEMENTCOORDINATESYSTEM"
                else None
            )
        )
        if candidate:
            if subcase != 1 or candidate in seen or pending is not None:
                raise SolveError("Duplicate/incomplete CBAR table or missing subcase.")
            mode, active = candidate, False
            seen.add(mode)
            continue
        if compact.startswith("FORELEMENTTYPE") and mode:
            if compact != "FORELEMENTTYPEBAR":
                raise SolveError("Expected a BAR element output table.")
            active = True
            continue
        if not active:
            continue
        if "-------------" in line:
            if pending is not None:
                raise SolveError("Incomplete paired CBAR stress rows.")
            active = False
            continue
        if not compact:
            continue
        if mode == "force" and re.fullmatch(r"\d+", line[16:24].strip()):
            eid = int(line[16:24])
            if (
                len(line) != 136
                or not line.startswith(" " * 16)
                or not 1 <= eid <= count
                or eid in force
            ):
                raise SolveError("Invalid/duplicate CBAR force row.")
            force[eid] = numbers(line, 24, 8)
        elif mode == "stress":
            if re.fullmatch(r"\d+", line[1:9].strip()):
                eid = int(line[1:9])
                if (
                    pending is not None
                    or not 1 <= eid <= count
                    or eid in stress
                    or len(line) < 107
                    or line[107:].strip()
                ):
                    raise SolveError(
                        "Invalid CBAR stress end-A row (torsion/margins unsupported)."
                    )
                pending = (eid, numbers(line, 9, 7))
            elif pending is not None:
                if (
                    len(line) < 107
                    or line[:9].strip()
                    or line[65:79].strip()
                    or line[107:].strip()
                ):
                    raise SolveError("Invalid CBAR stress end-B row.")
                eid, a = pending
                stress[eid] = [a, numbers(line, 9, 4) + numbers(line, 79, 2)]
                pending = None
    if (
        pending is not None
        or set(force) != set(range(1, count + 1))
        or set(stress) != set(force)
    ):
        raise SolveError("Missing CBAR force/stress element rows.")
    return {
        "schema_version": "1.0",
        "coordinates": "local_beam",
        "force_columns": [
            "M1A_nm",
            "M2A_nm",
            "M1B_nm",
            "M2B_nm",
            "V1_n",
            "V2_n",
            "N_n",
            "T_nm",
        ],
        "engineering_forces": [force[i] for i in range(1, count + 1)],
        "printed_stress_rows": [stress[i] for i in range(1, count + 1)],
    }


def recover_beam_elements(request, fields):
    b = validated_beam(request)
    n = b.elements
    L = b.length_m
    le = L / n
    A = b.section.area_m2
    I = b.section.bending_inertia_m4
    try:
        f = np.asarray(fields["engineering_forces"], float)
        rows = fields["printed_stress_rows"]
        s = np.asarray(
            [
                [r[0], r[1] if len(r[1]) == 7 else r[1][:4] + [r[0][4]] + r[1][4:]]
                for r in rows
            ],
            float,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise SolveError("Invalid CBAR element arrays.") from exc
    if (
        f.shape != (n, 8)
        or s.shape != (n, 2, 7)
        or not np.isfinite(f).all()
        or not np.isfinite(s).all()
    ):
        raise SolveError("Invalid CBAR element shapes/nonfinite values.")
    x = np.linspace(0, L, n + 1)
    mom = b.transverse_force_n * (L - x) + b.end_moment_nm
    expected = np.zeros_like(f)
    expected[:, 0] = mom[:-1]
    expected[:, 2] = mom[1:]
    expected[:, 4] = b.transverse_force_n
    expected[:, 6] = b.axial_force_n
    fs = max(
        abs(b.axial_force_n), abs(b.transverse_force_n), abs(b.end_moment_nm) / L, 1e-30
    )
    ms = fs * L
    norm = np.array([ms, ms, ms, ms, fs, fs, fs, ms])
    y = np.array([1, 1, -1, -1]) * b.section.height_m / 2
    derived = f[:, 6, None, None] / A - f[:, [0, 2], None] * y[None, None, :] / I
    native = s[:, :, :4] + s[:, 0, 4, None, None]
    sigma = max(float(np.max(np.abs(derived))), fs / A, 1e-30)
    checks = {
        "force_reference_relative": float(np.max(np.abs(f - expected) / norm)),
        "stress_force_relative": float(np.max(np.abs(native - derived))) / sigma,
        "stress_maximum_relative": float(
            np.max(np.abs(s[:, :, 5] - derived.max(axis=2)))
        )
        / sigma,
        "stress_minimum_relative": float(
            np.max(np.abs(s[:, :, 6] - derived.min(axis=2)))
        )
        / sigma,
        "axial_stress_relative": float(np.max(np.abs(s[:, 0, 4] - f[:, 6] / A)))
        / sigma,
        "element_moment_balance_relative": float(
            np.max(np.abs(f[:, 2] - f[:, 0] + f[:, 4] * le))
        )
        / ms,
    }
    energy = float(
        np.sum(
            f[:, 6] ** 2 * le / (2 * b.young_modulus_pa * A)
            + (f[:, 0] ** 2 + f[:, 0] * f[:, 2] + f[:, 2] ** 2)
            * le
            / (6 * b.young_modulus_pa * I)
        )
    )
    if b.shear_factor:
        energy += float(
            np.sum(
                f[:, 4] ** 2
                * le
                / (
                    2
                    * b.shear_factor
                    * (b.young_modulus_pa / (2 * (1 + b.poisson_ratio)))
                    * A
                )
            )
        )
    from .beams import beam_reference

    checks["integrated_energy_relative"] = abs(
        energy / beam_reference(b)["strain_energy_j"] - 1
    )
    return {
        **fields,
        "normal_stress_pa": native.tolist(),
        "recovered_strain_energy_j": energy,
        "stress_points_yz_m": [
            [float(v), float(z)]
            for v, z in zip(
                y,
                [
                    b.section.width_m / 2,
                    -b.section.width_m / 2,
                    -b.section.width_m / 2,
                    b.section.width_m / 2,
                ],
            )
        ],
    }, checks
