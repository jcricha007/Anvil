"""Independent equilibrium, work and native sectional recovery checks."""

import numpy as np
from .models import SolveError
from .structural import validated_structure
from .beam_elements import parse_beam_elements
from .mystran_elements import read_element_f06, to_global, printed_roundoff


def structural_result(case, nodal, f06_path):
    c = validated_structure(case)
    xy = np.asarray(c.nodes)
    u = np.asarray(nodal["displacement_6dof"], float)
    r = np.asarray(nodal["spc_force_6dof"], float)
    if (
        u.shape != (len(xy), 6)
        or r.shape != u.shape
        or not np.isfinite(u).all()
        or not np.isfinite(r).all()
    ):
        raise SolveError("Invalid structural nodal arrays.")
    loads = np.zeros_like(u)
    fixed = np.zeros_like(u, dtype=bool)
    fixed[:, [2, 3, 4] if c.kind == "frame2d" else [5]] = True
    for s in c.supports:
        fixed[s.node, np.array(s.dofs) - 1] = True
    for l in c.loads:
        loads[l.node] += np.array([*l.force_n, *l.moment_nm])
    span = max(float(np.ptp(xy, axis=0).max()), 1e-12)
    fs = max(
        float(np.linalg.norm(loads[:, :3], axis=1).sum()),
        float(np.linalg.norm(r[:, :3], axis=1).sum()),
        float(np.linalg.norm(loads[:, 3:], axis=1).sum()) / span,
        1e-20,
    )
    if c.temperatures_k is not None:
        fs = max(
            fs,
            c.material.young_modulus_pa
            * c.members[0].section.area_m2
            * c.thermal_expansion_per_k
            * max(abs(t - c.reference_temperature_k) for t in c.temperatures_k),
        )
    scale = np.array([fs] * 3 + [fs * span] * 3)
    net = r + loads
    moments = net[:, 3:].sum(axis=0) + np.cross(
        np.column_stack([xy, np.zeros(len(xy))]), net[:, :3]
    ).sum(axis=0)
    us = max(float(np.max(np.abs(u[:, :3]))), 1e-20)
    rs = max(float(np.max(np.abs(u[:, 3:]))), us / span)
    checks = {
        "force_balance_relative": float(np.linalg.norm(net[:, :3].sum(axis=0))) / fs,
        "moment_balance_relative": float(np.linalg.norm(moments)) / (fs * span),
        "fixed_displacement_relative": float(
            np.max((np.abs(u) / np.array([us] * 3 + [rs] * 3))[fixed])
        ),
        "free_spc_force_relative": (
            float(np.max((np.abs(r) / scale)[~fixed])) if (~fixed).any() else 0
        ),
    }
    work = float(0.5 * np.sum(u * loads))
    if np.any(loads) and work <= 0 and c.temperatures_k is None:
        raise SolveError("Loaded structural model has nonpositive external work.")
    result = {
        "displacement_6dof": u.tolist(),
        "spc_force_6dof": r.tolist(),
        "external_work_j": work,
    }
    if float(np.max(np.linalg.norm(u[:, :3], axis=1))) / span > 0.05:
        raise SolveError(
            "Native displacements exceed the supported linear envelope (5% of model span)."
        )
    if c.kind == "frame2d":
        from .mystran_native import _text

        fields = parse_beam_elements(_text(f06_path), len(c.members))
        f = np.asarray(fields["engineering_forces"])
        internal = np.zeros_like(u)
        energy = 0.0
        thermal_work = 0.0
        thermal_reference_energy = 0.0
        normal = []
        stress_error = 0.0
        balance = 0.0
        kinematic = 0.0
        for e, m in enumerate(c.members):
            ia, ib = m.nodes
            delta = xy[ib] - xy[ia]
            le = float(np.linalg.norm(delta))
            co, si = delta / le
            Q = np.array([[co, si], [-si, co]])
            N, V, Ma, Mb = f[e, 6], f[e, 4], f[e, 0], f[e, 2]
            sec = m.section
            E = c.material.young_modulus_pa
            A = sec.area_m2
            I = sec.bending_inertia_m4
            internal[ia, :2] += np.array([-N, -V]) @ Q
            internal[ib, :2] += np.array([N, V]) @ Q
            internal[ia, 5] -= Ma
            internal[ib, 5] += Mb
            balance = max(
                balance,
                abs(Mb - Ma + V * le) / (fs * span),
                float(np.max(np.abs(f[e, [1, 3, 5, 7]]) / scale[[4, 4, 2, 3]])),
            )
            energy += N * N * le / (2 * E * A) + (Ma * Ma + Ma * Mb + Mb * Mb) * le / (
                6 * E * I
            )
            # Integrate the member's axial strain and curvature; this does not
            # assemble or solve a stiffness system.
            ua = u[ia, :2] @ Q.T
            ub = u[ib, :2] @ Q.T
            thermal_extension = (
                0.0
                if c.temperatures_k is None
                else c.thermal_expansion_per_k
                * (
                    (c.temperatures_k[ia] + c.temperatures_k[ib]) / 2
                    - c.reference_temperature_k
                )
                * le
            )
            axial = N * le / (E * A) + thermal_extension
            rotation = le * (Ma + Mb) / (2 * E * I)
            transverse = le * le * (2 * Ma + Mb) / (6 * E * I)
            if m.shear_factor:
                transverse += (
                    V
                    * le
                    / (m.shear_factor * (E / (2 * (1 + c.material.poisson_ratio))) * A)
                )
            ds = max(us, abs(thermal_extension), 1e-20)
            kinematic = max(
                kinematic,
                abs(ub[0] - ua[0] - axial) / ds,
                abs(u[ib, 5] - u[ia, 5] - rotation) / max(rs, 1e-20),
                abs(ub[1] - ua[1] - le * u[ia, 5] - transverse) / max(ds, le * rs),
            )
            if m.shear_factor:
                energy += (
                    V
                    * V
                    * le
                    / (
                        2
                        * m.shear_factor
                        * (E / (2 * (1 + c.material.poisson_ratio)))
                        * A
                    )
                )
            if c.temperatures_k is not None:
                thermal_reference_energy += (
                    E * A * (thermal_extension / le) ** 2 * le / 2
                )
                thermal_work -= (
                    0.5
                    * N
                    * c.thermal_expansion_per_k
                    * (
                        (c.temperatures_k[ia] + c.temperatures_k[ib]) / 2
                        - c.reference_temperature_k
                    )
                    * le
                )
            y = np.array([1, 1, -1, -1]) * sec.height_m / 2
            derived = N / A - np.array([Ma, Mb])[:, None] * y / I
            a, b = fields["printed_stress_rows"][e]
            printed = np.array([a[:4], b[:4]]) + a[4]
            normal.append(printed.tolist())
            ss = max(float(np.max(np.abs(derived))), fs / A, 1e-20)
            stress_error = max(
                stress_error,
                float(np.max(np.abs(derived - printed))) / ss,
                abs(a[4] - N / A) / ss,
                float(
                    np.max(
                        np.abs(
                            np.array([a[5:7], b[4:6]])
                            - np.column_stack(
                                [derived.max(axis=1), derived.min(axis=1)]
                            )
                        )
                    )
                )
                / ss,
            )
        residual = (internal - loads - r) / scale
        checks.update(
            member_kinematic_relative=kinematic,
            internal_nodal_balance_relative=float(np.max(np.abs(residual))),
            element_moment_balance_relative=balance,
            stress_force_relative=stress_error,
            energy_work_relative=abs(energy - work - thermal_work)
            / max(
                energy, abs(work) + abs(thermal_work), thermal_reference_energy, 1e-20
            ),
        )
        result.update(
            element_fields=fields,
            normal_stress_pa=normal,
            strain_energy_j=energy,
            thermal_work_j=thermal_work,
            thermal_reference_energy_j=thermal_reference_energy,
        )
    else:
        fields = read_element_f06(f06_path, len(c.triangles))
        stress = []
        strain = []
        constitutive = 0.0
        membrane_kinematic = 0.0
        bending_kinematic = 0.0
        energy = 0.0
        D = (
            c.material.young_modulus_pa
            / (1 - c.material.poisson_ratio**2)
            * np.array(
                [
                    [1, c.material.poisson_ratio, 0],
                    [c.material.poisson_ratio, 1, 0],
                    [0, 0, (1 - c.material.poisson_ratio) / 2],
                ]
            )
        )
        for i, tri in enumerate(c.triangles):
            points = xy[list(tri)]
            dx = points[1] - points[0]
            co, si = dx / np.linalg.norm(dx)
            sf = fields["stress_fibers"][i]
            ef = fields["strain_fibers"][i]
            if any(abs(a[0] - b[0]) > c.thickness_m * 1e-6 for a, b in zip(sf, ef)):
                raise SolveError("Shell stress/strain fiber positions differ.")
            sig = np.array([to_global(v[1:4], co, si) for v in sf])
            eps = np.array(
                [to_global(v[1:4], co, si, engineering_strain=True) for v in ef]
            )
            stress.append(sig.tolist())
            strain.append(eps.tolist())
            ss = max(float(np.max(np.abs(sig))), 1e-20)
            constitutive = max(
                constitutive, float(np.max(np.abs(sig - eps @ D.T))) / ss
            )
            if (
                abs(sf[0][0] - sf[1][0]) < 0.99 * c.thickness_m
                or max(abs(abs(v[0]) - c.thickness_m / 2) for v in sf)
                > c.thickness_m * 1e-3
            ):
                raise SolveError(
                    "Shell fiber positions do not match the physical thickness."
                )
            membrane = (sig[0] + sig[1]) / 2
            bending = (sig[1] - sig[0]) / 2
            em = (eps[0] + eps[1]) / 2
            eb = (eps[1] - eps[0]) / 2
            a, b = points[1] - points[0], points[2] - points[0]
            twice = a[0] * b[1] - a[1] * b[0]
            grad = (
                np.array(
                    [
                        [
                            points[1, 1] - points[2, 1],
                            points[2, 1] - points[0, 1],
                            points[0, 1] - points[1, 1],
                        ],
                        [
                            points[2, 0] - points[1, 0],
                            points[0, 0] - points[2, 0],
                            points[1, 0] - points[0, 0],
                        ],
                    ]
                )
                / twice
            )
            du = grad @ u[list(tri), :2]
            expected = np.array([du[0, 0], du[1, 1], du[1, 0] + du[0, 1]])
            membrane_kinematic = max(
                membrane_kinematic,
                float(np.max(np.abs(expected - em)))
                / max(float(np.max(np.abs(em))), us / span, 1e-20),
            )
            rotation_grad = grad @ u[list(tri), 3:5]
            curvature = np.array(
                [
                    rotation_grad[0, 1],
                    -rotation_grad[1, 0],
                    rotation_grad[1, 1] - rotation_grad[0, 0],
                ]
            )
            nodal_bounds = printed_roundoff(u[list(tri)], 6)
            ug = np.abs(grad) @ nodal_bounds[:, :2]
            rg = np.abs(grad) @ nodal_bounds[:, 3:5]
            membrane_bound = np.array([ug[0, 0], ug[1, 1], ug[1, 0] + ug[0, 1]])
            curvature_bound = np.array([rg[0, 1], rg[1, 0], rg[1, 1] + rg[0, 0]])
            strain_scale = max(
                float(np.max(np.abs(eps))), us / span, rs * c.thickness_m / span, 1e-20
            )
            for face in range(2):
                z = ef[face][0]
                expected_face = expected + z * curvature
                # ES13.5 fiber fields and ES14.6 grid fields, propagated through
                # the linear membrane/MIN3 rotation-gradient recovery.
                printed_bound = 3 * float(np.max(printed_roundoff(ef[face][1:4], 5)))
                excess = np.maximum(
                    np.abs(eps[face] - expected_face)
                    - membrane_bound
                    - abs(z) * curvature_bound
                    - printed_bound,
                    0,
                )
                bending_kinematic = max(
                    bending_kinematic, float(excess.max()) / strain_scale
                )
            area = (a[0] * b[1] - a[1] * b[0]) / 2
            energy += 0.5 * area * c.thickness_m * (membrane @ em + bending @ eb / 3)
        from .mystran_native import _text

        internal, element_nodal = parse_shell_nodal_forces(
            _text(f06_path), c.triangles, len(c.nodes)
        )
        checks["internal_nodal_balance_relative"] = float(
            np.max(np.abs((internal - loads - r) / scale))
        )
        checks["constitutive_relative"] = constitutive
        result["rounding_diagnostics"] = {
            "membrane_kinematic_raw_relative": membrane_kinematic,
            "acceptance": "fiber strain excess beyond propagated F06 print rounding",
        }
        checks["fiber_kinematic_excess_relative"] = bending_kinematic
        result["element_nodal_forces_basic"] = element_nodal
        # Printed face fields are lower precision; transverse shear energy is not
        # available from these tables, so shell energy is informational only.
        result.update(
            element_fields_local=fields,
            stress_fibers_global_pa=stress,
            strain_fibers_global=strain,
            membrane_bending_energy_j=float(energy),
            warnings=[
                "Shell transverse-shear energy is not certified by face stress/strain output."
            ],
        )
    if not np.isfinite(list(checks.values())).all():
        raise SolveError("Nonfinite structural checks.")
    result["checks"] = checks
    return result


def parse_shell_nodal_forces(text, triangles, node_count):
    import re

    if "* * * END OF JOB * * *" not in text:
        raise SolveError("Incomplete shell report.")
    active = False
    ready = False
    seen = False
    subcase = None
    eid = None
    records = {}
    for line in text.splitlines():
        compact = "".join(line.split())
        if compact.startswith("OUTPUTFORSUBCASE"):
            if compact != "OUTPUTFORSUBCASE1":
                raise SolveError("Shell force reader supports only subcase 1.")
            subcase = 1
            active = False
        if compact.startswith("ELEMNODALFORCESIN"):
            if subcase != 1 or seen or compact != "ELEMNODALFORCESINBASICCOORDS":
                raise SolveError("Expected one basic-frame shell nodal force table.")
            active = True
            seen = True
            continue
        if not active:
            continue
        if compact.startswith("FORELEMENTTYPE"):
            if compact != "FORELEMENTTYPETRIA3":
                raise SolveError("Expected TRIA3 nodal forces.")
            ready = True
            continue
        if "-------------" in line:
            active = False
            continue
        if not re.fullmatch(r"\d+", line[16:24].strip()):
            continue
        if not ready or len(line) != 108:
            raise SolveError("Malformed shell nodal force row.")
        if line[7:15].strip():
            eid = int(line[7:15])
        grid = int(line[16:24]) - 1
        if (
            eid is None
            or not 1 <= eid <= len(triangles)
            or grid not in triangles[eid - 1]
            or (eid, grid) in records
        ):
            raise SolveError("Unknown/duplicate shell force element/grid.")
        try:
            values = [
                float(line[j : j + 14].replace("D", "E")) for j in range(24, 108, 14)
            ]
        except ValueError as exc:
            raise SolveError("Malformed shell nodal force value.") from exc
        if not np.isfinite(values).all():
            raise SolveError("Nonfinite shell nodal force.")
        records[eid, grid] = values
    if len(records) != 3 * len(triangles):
        raise SolveError("Incomplete shell nodal forces.")
    internal = np.zeros((node_count, 6))
    elements = []
    for i, tri in enumerate(triangles, 1):
        values = []
        for node in tri:
            internal[node] += records[i, node]
            values.append(records[i, node])
        elements.append(values)
    return internal, elements
