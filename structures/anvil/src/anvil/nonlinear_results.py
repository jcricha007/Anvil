"""Read every accepted DAT increment and check finite-deformation equilibrium."""

import re
import numpy as np
from .models import SolveError
from .solids import GAUSS, gradients, applied_forces, stress_invariants
from .io import case_digest
from .mystran_native import _text


def convergence_history(text):
    rows = []
    for line in text.splitlines():
        v = line.split()
        if not v or not v[0].isdigit():
            continue
        try:
            if len(v) != 7 or not re.fullmatch(r"[0-9]+U?", v[2]):
                raise ValueError()
            a = [float(x.replace("D", "E")) for x in v[4:]]
            if not np.isfinite(a).all():
                raise ValueError()
            rows.append(
                dict(
                    step=int(v[0]),
                    increment=int(v[1]),
                    attempt=int(v[2].rstrip("U")),
                    iterations=int(v[3]),
                    converged=not v[2].endswith("U"),
                    total_time=a[0],
                    load_factor=a[1],
                    increment_size=a[2],
                )
            )
        except ValueError as exc:
            raise SolveError("Malformed native STA convergence row.") from exc
    return rows


def iteration_history(text):
    rows = []
    for line in text.splitlines():
        v = line.split()
        if not v or not v[0].isdigit():
            continue
        try:
            if len(v) != 9:
                raise ValueError()
            ids = [int(x) for x in v[:5]]
            values = [float(x.replace("D", "E")) for x in v[5:]]
            if not np.isfinite(values).all():
                raise ValueError()
        except ValueError as exc:
            raise SolveError("Malformed native CVG iteration row.") from exc
        rows.append(
            dict(
                zip(
                    [
                        "step",
                        "increment",
                        "attempt",
                        "iteration",
                        "contact_elements",
                        "force_residual_percent",
                        "displacement_correction_percent",
                        "flux_residual_percent",
                        "temperature_correction_percent",
                    ],
                    ids + values,
                )
            )
        )
    return rows


def read_increment_fields(request, text):
    """Strict DAT table reader; never silently select the last or a partial frame."""
    sections = []
    current = None
    pattern = re.compile(
        r"^\s*(displacements|forces|stresses|equivalent plastic strain)\s+\(.*for set (ALLN|ALLE) and time\s+(\S+)\s*$"
    )
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            current = dict(name=m[1], time=float(m[3].replace("D", "E")), rows=[])
            if m[2] != ("ALLN" if m[1] in ["displacements", "forces"] else "ALLE"):
                raise SolveError("Unexpected nonlinear DAT set.")
            sections.append(current)
        elif line.strip() and current is not None:
            if line.strip()[0].isdigit():
                try:
                    current["rows"].append(
                        [float(v.replace("D", "E")) for v in line.split()]
                    )
                except ValueError as exc:
                    raise SolveError("Malformed nonlinear DAT number.") from exc
            else:
                current = None
    names = ["displacements", "forces", "stresses"]
    if request.plastic_curve:
        names += ["equivalent plastic strain"]
    if not sections or len(sections) % len(names):
        raise SolveError("Incomplete nonlinear DAT increment.")
    frames = []
    n, ne = len(request.case.mesh.nodes), len(request.case.mesh.tetrahedra)
    keys = np.array([(e, q) for e in range(1, ne + 1) for q in range(1, 5)])
    for start in range(0, len(sections), len(names)):
        tables = sections[start : start + len(names)]
        if [s["name"] for s in tables] != names or any(
            s["time"] != tables[0]["time"] for s in tables
        ):
            raise SolveError(
                "Duplicate, unordered or inconsistent nonlinear DAT fields."
            )
        frame = dict(load_factor=tables[0]["time"])
        for s in tables:
            a = np.asarray(s["rows"], float)
            nodal = s["name"] in names[:2]
            width = 4 if nodal else (8 if s["name"] == "stresses" else 3)
            if a.shape != (n if nodal else ne * 4, width) or not np.isfinite(a).all():
                raise SolveError("Incomplete/nonfinite nonlinear " + s["name"])
            if nodal:
                if not np.array_equal(a[:, 0], np.arange(1, n + 1)):
                    raise SolveError("Invalid nonlinear DAT node ordering.")
                key = (
                    "displacement_m"
                    if s["name"] == "displacements"
                    else "native_force_n"
                )
                frame[key] = a[:, 1:]
            else:
                if not np.array_equal(a[:, :2], keys):
                    raise SolveError(
                        "Invalid nonlinear DAT integration-point ordering."
                    )
                if width == 8:
                    frame["ip_stress_pa"] = a[:, [2, 3, 4, 5, 7, 6]].reshape(ne, 4, 6)
                else:
                    frame["ip_equivalent_plastic_strain"] = a[:, 2].reshape(ne, 4)
        frames.append(frame)
    return frames


def nonlinear_result(request, work, *, dat_text=None):
    from .solid_nonlinear import SolidNonlinearRequest, NONLINEAR_TOLERANCE

    r = SolidNonlinearRequest.validated(request)
    history = convergence_history(_text(work / "model.sta"))
    iterations = iteration_history(_text(work / "model.cvg"))
    accepted = [h for h in history if h["converged"]]
    fields = read_increment_fields(r, _text(work / "model.dat") if dat_text is None else dat_text)
    if (
        not accepted
        or len(accepted) != len(fields)
        or len(accepted) > r.maximum_increments
    ):
        raise SolveError("Nonlinear DAT/STA increment count mismatch.")
    previous = 0.0
    for i, (h, f) in enumerate(zip(accepted, fields), 1):
        if (
            h["step"] != 1
            or h["increment"] != i
            or h["attempt"] < 1
            or h["iterations"] < 1
            or not previous < h["load_factor"] <= 1 + 2e-6
            or not np.isclose(h["total_time"], h["load_factor"], atol=2e-6, rtol=0)
            or not np.isclose(
                h["load_factor"] - previous, h["increment_size"], atol=2e-6, rtol=0
            )
            or h["increment_size"] > r.maximum_increment + 2e-6
            or not np.isclose(h["load_factor"], f["load_factor"], atol=2e-6, rtol=0)
        ):
            raise SolveError("Invalid nonlinear load path or DAT/STA time binding.")
        matches = [
            v
            for v in iterations
            if (v["step"], v["increment"], v["attempt"], v["iteration"])
            == (1, i, h["attempt"], h["iterations"])
        ]
        if len(matches) != 1 or matches[0]["contact_elements"] != 0:
            raise SolveError("Missing or unsupported nonlinear CVG iteration.")
        previous = h["load_factor"]
    if not np.isclose(previous, 1.0, atol=2e-6, rtol=0) or not history[-1]["converged"]:
        raise SolveError("Nonlinear analysis did not reach the full requested load.")
    x = np.asarray(r.case.mesh.nodes)
    fixed = np.zeros(x.shape, bool)
    for s in r.case.supports:
        fixed[s.node, np.array(s.dofs) - 1] = True
    forces = applied_forces(r.case)
    length = float(np.ptp(x, axis=0).max())
    # Reference gradients are reused for all frames; this is integration/checking only.
    quadrature = [
        (np.array(row), gradients(x[row], l)[1:])
        for row in np.asarray(r.case.mesh.tetrahedra)
        for l in GAUSS
    ]
    frames = []
    last_peeq = np.zeros((len(r.case.mesh.tetrahedra), 4))
    for h, f in zip(accepted, fields):
        u, native, stress = f["displacement_m"], f["native_force_n"], f["ip_stress_pa"]
        loads = forces * f["load_factor"]
        reaction = np.where(fixed, native - loads, 0.0)
        scale = max(
            float(np.linalg.norm(loads, axis=1).sum()),
            float(np.linalg.norm(reaction, axis=1).sum()),
            1e-300,
        )
        internal = np.zeros_like(x)
        min_j = float("inf")
        for (row, (g, jac)), sigma in zip(quadrature, stress.reshape(-1, 6)):
            deformation = np.eye(3) + u[row].T @ g
            j = float(np.linalg.det(deformation))
            min_j = min(min_j, j)
            if j <= 0 or not np.isfinite(j):
                raise SolveError(
                    "Inverted/nonfinite deformed element at an integration point."
                )
            tensor = np.array(
                [
                    [sigma[0], sigma[3], sigma[5]],
                    [sigma[3], sigma[1], sigma[4]],
                    [sigma[5], sigma[4], sigma[2]],
                ]
            )
            piola = j * tensor @ np.linalg.inv(deformation).T
            np.add.at(internal, row, (g @ piola.T) * jac / 24)
        checks = dict(
            force_balance_relative=float(np.linalg.norm((loads + reaction).sum(axis=0)))
            / scale,
            moment_balance_relative=float(
                np.linalg.norm(
                    np.cross(x + u - x.mean(axis=0), loads + reaction).sum(axis=0)
                )
            )
            / (scale * length),
            fixed_displacement_relative=float(np.abs(u[fixed]).max(initial=0))
            / max(float(np.abs(u).max()), 1e-300),
            free_native_force_relative=float(
                np.abs((native - loads)[~fixed]).max(initial=0)
            )
            / scale,
            free_internal_residual_relative=float(
                np.abs((internal - loads)[~fixed]).max(initial=0)
            )
            / scale,
            reaction_from_stress_relative=float(
                np.abs((internal - loads - reaction)[fixed]).max(initial=0)
            )
            / scale,
        )
        peeq = f.get("ip_equivalent_plastic_strain", np.zeros_like(last_peeq))
        if np.any(peeq < -1e-12) or np.any(peeq < last_peeq - 1e-8):
            raise SolveError("Nonphysical equivalent plastic strain history.")
        if (
            r.plastic_curve
            and np.max(peeq) > r.plastic_curve[-1].equivalent_plastic_strain + 1e-8
        ):
            raise SolveError(
                "Plastic strain exceeded the supplied hardening curve; extend the curve."
            )
        last_peeq = peeq
        frames.append(
            dict(
                increment=h["increment"],
                load_factor=f["load_factor"],
                iterations=h["iterations"],
                attempt=h["attempt"],
                displacement_m=u.tolist(),
                reaction_n=reaction.tolist(),
                ip_stress_pa=stress.tolist(),
                ip_von_mises_pa=stress_invariants(stress)[0].tolist(),
                ip_equivalent_plastic_strain=peeq.tolist(),
                minimum_deformation_jacobian=min_j,
                checks=checks,
                passed=all(v <= NONLINEAR_TOLERANCE for v in checks.values()),
            )
        )
    checks = {k: max(f["checks"][k] for f in frames) for k in frames[0]["checks"]}
    return dict(
        schema_version="1.0",
        kind="solid_nonlinear_result",
        units="SI",
        request_sha256=case_digest(r),
        stress_components=["xx", "yy", "zz", "xy", "yz", "zx"],
        stress_measure="Cauchy (true)",
        stress_location="four unaveraged integration points per C3D10",
        frames=frames,
        convergence_history=history,
        iteration_history=iterations,
        checks=checks,
        passed=all(f["passed"] for f in frames),
        warnings=[
            "Single monotonic proportional dead-force load path; load factor is pseudo-time, not physical time.",
            "Independent checks cover finite-deformation equilibrium, not general constitutive accuracy or stability.",
            "No contact, follower pressure, unloading, fracture, damage, creep or snap-through qualification.",
            "Mesh and load-increment convergence must be assessed for each engineering application.",
        ],
    )
