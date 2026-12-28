"""Replay every accepted contact increment from native DAT/STA fields."""

import re
import numpy as np
from .models import SolveError
from .solids import GAUSS, shape, stress_invariants
from .nonlinear_results import convergence_history
from .io import case_digest

HEADERS = (
    "displacements",
    "forces",
    "stresses",
    "strains",
    "internal energy density",
    "relative contact displacement",
    "contact stress",
    "contact spring energy",
    "total number of contact elements",
    "statistics for slave set",
)


def _number(token):
    # Fortran ES output omits E when the exponent needs three digits.
    if re.fullmatch(r"[+-]?\d+\.\d+[+-]\d{3}", token):
        token = re.sub(r"([+-]\d{3})$", r"E\1", token)
    return float(token.replace("D", "E"))


def _rows(text):
    rows, started = [], False
    for line in text.splitlines():
        value = line.strip()
        if not value:
            if started:
                break
            continue
        try:
            row = [_number(v) for v in value.split()]
        except ValueError:
            if started:
                break
            continue
        rows.append(row)
        started = True
    return rows


def read_contact_fields(request, dat, sta):
    pattern = re.compile(
        r"^\s*(" + "|".join(HEADERS) + r")\b[^\n]*time\s+(\S+)\s*$", re.M
    )
    matches = list(pattern.finditer(dat))
    if not matches or len(matches) % len(HEADERS):
        raise SolveError("Missing contact DAT sections.")
    sections = []
    for i, m in enumerate(matches):
        text = dat[
            m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(dat)
        ]
        sections.append((m[1], float(m[2].replace("D", "E")), _rows(text), text, m[0]))
    history = convergence_history(sta)
    accepted = [r for r in history if r["converged"]]
    if len(accepted) != len(sections) // len(HEADERS) or not 1 <= len(accepted) <= 400:
        raise SolveError("DAT and accepted STA increments disagree.")
    previous = 0.0
    per_step = {}
    n = len(request.left.nodes) + len(request.right.nodes)
    ne = len(request.left.tetrahedra) + len(request.right.tetrahedra)
    slave = {
        (e + len(request.left.tetrahedra) + 1, f)
        for e, f in request.right.face_regions["xmin"]
    }
    frames = []
    for i, record in enumerate(accepted):
        group = sections[i * len(HEADERS) : (i + 1) * len(HEADERS)]
        time = group[0][1]
        step = record["step"]
        if (
            [s[0] for s in group] != list(HEADERS)
            or any(s[1] != time for s in group)
            or not np.isfinite(time)
            or time < previous
            or (time == previous and record["increment_size"] > 1.01e-6)
            or record["increment_size"] <= 0
            or not 1 <= step <= len(request.recipe.schedule())
            or not np.isclose(time, record["total_time"], rtol=0, atol=2e-6)
            or not np.isclose(time, step - 1 + record["load_factor"], rtol=0, atol=2e-6)
            or record["increment"] != per_step.get(step, 0) + 1
        ):
            raise SolveError("Unordered or inconsistent contact increment identity.")
        if (
            step > 1
            and per_step.get(step, 0) == 0
            and abs(previous - (step - 1)) > 2e-6
        ):
            raise SolveError("Contact step ended prematurely.")
        per_step[step] = record["increment"]
        frame = dict(step=step, increment=record["increment"], time=time)
        for j, (name, _, rows, _, header) in enumerate(group[:5]):
            a = np.asarray(rows)
            width = 4 if j < 2 else (3 if j == 4 else 8)
            count = n if j < 2 else ne * 4
            expected = (
                np.arange(1, n + 1)[:, None]
                if j < 2
                else np.array([(e, q) for e in range(1, ne + 1) for q in range(1, 5)])
            )
            cols = 1 if j < 2 else 2
            if (
                a.shape != (count, width)
                or not np.isfinite(a).all()
                or not np.array_equal(a[:, :cols], expected)
                or f"for set {'ALLN' if j < 2 else 'ALLE'} and time" not in header
            ):
                raise SolveError("Incomplete, duplicate or nonfinite contact " + name)
            values = (
                a[:, 1:]
                if j < 2
                else (
                    a[:, 2].reshape(ne, 4)
                    if j == 4
                    else a[:, [2, 3, 4, 5, 7, 6]].reshape(ne, 4, 6)
                )
            )
            frame[["u", "force", "stress", "strain", "energy"][j]] = values
        contact = []
        for j in range(5, 8):
            width = 3 if j == 7 else 5
            a = np.asarray(group[j][2], dtype=float).reshape(-1, width)
            if (
                not np.isfinite(a).all()
                or any(tuple(row[:2]) not in slave for row in a)
                or len(a) > 100000
            ):
                raise SolveError("Invalid contact integration-point field.")
            contact.append(a)
        if any(not np.array_equal(a[:, :2], contact[0][:, :2]) for a in contact[1:]):
            raise SolveError("Contact integration-point tables disagree.")
        if group[8][2] != [[len(contact[0])]]:
            raise SolveError("Contact point count differs from CNUM.")
        force = np.asarray(group[9][2])
        stats = group[9][3]
        area_rows = _rows(
            stats.split("area,  normal force (+ = tension) and shear force (size)")[-1]
        )
        if (
            "SLAVE, master set MASTER" not in group[9][4]
            or force.shape != (1, 6)
            or not np.isfinite(force).all()
            or len(area_rows) != 1
            or len(area_rows[0]) != 3
        ):
            raise SolveError("Invalid contact resultant table.")
        area, normal, shear = area_rows[0]
        if not np.isfinite(area) or area < 0:
            raise SolveError("Invalid contact area.")
        if not len(contact[0]):
            # CCX emits undefined centroid/normal (NaN) for an empty contact patch.
            if area != 0 or np.any(force):
                raise SolveError("Open contact has a nonzero native resultant.")
        elif not np.isfinite([normal, shear]).all():
            raise SolveError("Nonfinite active contact statistics.")
        frame.update(
            contact_gap=contact[0],
            contact_stress=contact[1],
            contact_energy=contact[2],
            contact_force=force[0, :3],
            contact_moment=force[0, 3:],
            contact_area=area,
        )
        frames.append(frame)
        previous = time
    if abs(previous - len(request.recipe.schedule())) > 2e-6:
        raise SolveError("Contact history did not reach every prescribed target.")
    return frames, history


def contact_result(r, dat, sta):
    frames, history = read_contact_fields(r, dat, sta)
    p = r.recipe
    x, cells = r.arrays()
    fixed = r.boundaries()
    nl, el = len(r.left.nodes), len(r.left.tetrahedra)
    interface = [
        np.asarray(r.left.region_nodes("xmax")),
        np.asarray(r.right.region_nodes("xmin")) + nl,
    ]
    end = np.asarray(r.right.region_nodes("xmax")) + nl
    young = np.r_[
        np.full(el, p.left_young_pa), np.full(len(r.right.tetrahedra), p.right_young_pa)
    ]
    refs = [p.reference(a) for a in p.approach_targets_m]
    pressure_scale = max(1.0, *(v["pressure_pa"] for v in refs))
    force_scale = max(1.0, pressure_scale * p.width_m * p.height_m)
    length = float(np.ptp(x, axis=0).max())
    disp_scale = max(max(map(abs, p.approach_targets_m)), 1e-10)
    # Lateral expansion changes the contact pairing; retain a bounded physical
    # gap/planarity allowance (5 ppm of motion) for that qualified extension.
    # The original zero-Poisson archive contract remains exactly unchanged.
    gap_limit = (5e-6 if p.poisson_ratio else 2e-6) * disp_scale
    strain_scale = max(pressure_scale / min(p.left_young_pa, p.right_young_pa), 1e-10)
    energy_scale = max(
        1e-12, *(v["strain_energy_j"] + v["penalty_energy_j"] for v in refs)
    )
    geometry = []
    for l in GAUSS:
        _, d = shape(l)
        jac = np.einsum("eni,nj->eij", x[cells], d)
        g = np.einsum("ni,eij->enj", d, np.linalg.inv(jac))
        geometry.append((g, np.linalg.det(jac) / 24))
    rows = []
    for raw in frames:
        u, native, stress = raw["u"], raw["force"], raw["stress"]
        strain = raw["strain"].copy()
        strain[:, :, 3:] *= 2
        approach = p.approach(raw["time"] / 10)
        reference = p.reference(approach)
        target = np.zeros_like(u)
        target[end, 0] = -approach
        reaction = np.where(fixed, native, 0)
        internal = np.zeros_like(u)
        kin = constit = density = energy = native_energy = 0.0
        for q, (g, w) in enumerate(geometry):
            h = np.einsum("eni,enj->eij", u[cells], g)
            eps = np.stack(
                [
                    h[:, 0, 0],
                    h[:, 1, 1],
                    h[:, 2, 2],
                    h[:, 0, 1] + h[:, 1, 0],
                    h[:, 1, 2] + h[:, 2, 1],
                    h[:, 2, 0] + h[:, 0, 2],
                ],
                axis=1,
            )
            predicted = strain[:, q] * young[:, None]
            predicted[:, 3:] *= 0.5
            if p.poisson_ratio:
                nu = p.poisson_ratio
                predicted = strain[:, q] * young[:, None] / (1 + nu)
                predicted[:, :3] += (
                    young
                    * nu
                    / ((1 + nu) * (1 - 2 * nu))
                    * strain[:, q, :3].sum(axis=1)
                )[:, None]
                predicted[:, 3:] *= 0.5
            sigma = stress[:, q]
            tensor = np.zeros((len(cells), 3, 3))
            for c, (a, b) in enumerate(
                ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))
            ):
                tensor[:, a, b] = tensor[:, b, a] = sigma[:, c]
            np.add.at(
                internal, cells, np.einsum("eni,eij->enj", g, tensor) * w[:, None, None]
            )
            ed = 0.5 * np.sum(eps * sigma, axis=1)
            energy += float(ed @ w)
            native_energy += float(raw["energy"][:, q] @ w)
            kin = max(kin, float(np.max(abs(eps - strain[:, q]))))
            constit = max(constit, float(np.max(abs(predicted - sigma))))
            density = max(density, float(np.max(abs(ed - raw["energy"][:, q]))))
        signed_gap = float(
            np.mean((x + u)[interface[1], 0]) - np.mean((x + u)[interface[0], 0])
        )
        points = raw["contact_stress"]
        gaps = raw["contact_gap"]
        springs = raw["contact_energy"]
        maximum = lambda a: float(np.max(np.abs(a), initial=0))
        free_bulk = ~fixed.copy()
        free_bulk[np.r_[interface[0], interface[1]], :] = False
        cf = raw["contact_force"]
        cm = raw["contact_moment"]
        checks = {}

        def check(name, error, limit):
            checks[name] = dict(
                error=float(error), limit=float(limit), utilization=float(error / limit)
            )

        check("kinematic_strain", kin, 2e-4 * strain_scale)
        check("constitutive_stress_pa", constit, 2e-4 * pressure_scale)
        check("native_energy_j", abs(energy - native_energy), 2e-4 * energy_scale)
        check("energy_density_j_m3", density, 2e-4 * pressure_scale * strain_scale)
        check(
            "prescribed_displacement_m", maximum((u - target)[fixed]), 2e-6 * disp_scale
        )
        check("free_bulk_force_n", maximum(internal[free_bulk]), 2e-4 * force_scale)
        check(
            "native_reaction_from_stress_n",
            maximum((internal - reaction)[fixed]),
            2e-4 * force_scale,
        )
        check(
            "global_force_n", np.linalg.norm(reaction.sum(axis=0)), 2e-4 * force_scale
        )
        check(
            "global_moment_nm",
            np.linalg.norm(np.cross(x, reaction).sum(axis=0)),
            2e-4 * force_scale * length,
        )
        for b, subset in enumerate((slice(0, nl), slice(nl, None))):
            sign = -1 if b == 0 else 1
            check(
                f"body_{b}_force_n",
                np.linalg.norm(reaction[subset].sum(axis=0) + sign * cf),
                2e-4 * force_scale,
            )
            check(
                f"body_{b}_moment_nm",
                np.linalg.norm(
                    np.cross(x[subset], reaction[subset]).sum(axis=0) + sign * cm
                ),
                2e-4 * force_scale * length,
            )
            check(
                f"body_{b}_interface_force_n",
                np.linalg.norm(internal[interface[b]].sum(axis=0) - sign * cf),
                2e-4 * force_scale,
            )
            check(
                f"body_{b}_interface_planarity_m",
                np.ptp((x + u)[interface[b], 0]),
                gap_limit,
            )
        check("frictionless_shear_pa", maximum(points[:, 3:]), 2e-4 * pressure_scale)
        check(
            "no_tension_pa",
            max(0.0, -float(np.min(points[:, 2], initial=0))),
            2e-4 * pressure_scale,
        )
        # CCX 2.23 face-to-face DAT CDIS is negative in penetration (qualified by native fixture).
        check(
            "penalty_law_pa",
            maximum(points[:, 2] - p.penalty_pa_per_m * np.maximum(-gaps[:, 2], 0)),
            2e-4 * pressure_scale,
        )
        check(
            "reference_contact_pressure_pa",
            maximum(points[:, 2] - reference["pressure_pa"]),
            5e-3 * pressure_scale,
        )
        check(
            "nonnegative_penalty_energy_j",
            max(0.0, -float(np.min(springs[:, 2], initial=0))),
            2e-4 * energy_scale,
        )
        if len(points):
            check(
                "native_vs_geometric_gap_m",
                maximum(gaps[:, 2] - signed_gap),
                gap_limit,
            )
        if len(points) and np.min(points[:, 2]) > max(1.0, pressure_scale * 1e-8):
            # For each linear contact spring, E = p*A*penetration/2.
            # Recover its integration weight and cross-check the independent CF
            # resultant/area. Missing or duplicated point rows cannot hide behind
            # the separately printed native resultant.
            weights = 2 * springs[:, 2] / (points[:, 2] * (-gaps[:, 2]))
            check(
                "contact_point_area_m2",
                abs(weights.sum() - raw["contact_area"]),
                2e-4 * p.width_m * p.height_m,
            )
            check(
                "contact_point_resultant_n",
                abs(points[:, 2] @ weights - cf[0]),
                2e-4 * force_scale,
            )
        check(
            "reference_reaction_n",
            abs(-reaction[end, 0].sum() - reference["force_n"]),
            2e-3 * force_scale,
        )
        check(
            "reference_contact_force_n",
            abs(cf[0] - reference["force_n"]),
            2e-3 * force_scale,
        )
        check(
            "reference_stress_pa",
            maximum(stress[:, :, 0] + reference["pressure_pa"]),
            2e-3 * pressure_scale,
        )
        # Explicit displacement stages avoid the contact ramp interpolation drift
        # seen in CCX 2.23. Compare the physical gap at a motion-scaled tolerance.
        check(
            "reference_gap_m",
            abs(signed_gap - reference["signed_gap_m"]),
            gap_limit,
        )
        check(
            "reference_strain_energy_j",
            abs(energy - reference["strain_energy_j"]),
            2e-3 * energy_scale,
        )
        penalty_energy = float(springs[:, 2].sum())
        check(
            "reference_penalty_energy_j",
            abs(penalty_energy - reference["penalty_energy_j"]),
            2e-3 * energy_scale,
        )
        check("maximum_strain", maximum(strain), 0.01)
        if p.poisson_ratio:
            lateral = p.poisson_ratio * reference["pressure_pa"] / p.left_young_pa
            check(
                "reference_lateral_displacement_m",
                maximum(u[:, 1:] - lateral * x[:, 1:]),
                2e-6 * disp_scale,
            )
            check(
                "reference_transverse_stress_pa",
                maximum(stress[:, :, 1:]),
                2e-3 * pressure_scale,
            )
        rows.append(
            dict(
                step=(raw["step"] - 1) // 10 + 1,
                stage=(raw["step"] - 1) % 10 + 1,
                native_step=raw["step"],
                increment=raw["increment"],
                pseudo_time=raw["time"] / 10,
                approach_m=approach,
                state="closed" if len(points) else "open",
                contact_points=len(points),
                signed_gap_m=signed_gap,
                contact_force_on_right_n=cf.tolist(),
                actuator_force_on_model_n=reaction[end].sum(axis=0).tolist(),
                contact_area_m2=raw["contact_area"],
                strain_energy_j=energy,
                penalty_energy_j=penalty_energy,
                pressure_range_pa=[
                    float(np.min(points[:, 2])) if len(points) else 0.0,
                    float(np.max(points[:, 2])) if len(points) else 0.0,
                ],
                displacement_m=u.tolist(),
                ip_von_mises_pa=stress_invariants(stress)[0].tolist(),
                contact_face_point_values=[
                    dict(
                        element=int(s[0]) - 1,
                        face=int(s[1]),
                        point=i,
                        pressure_pa=float(s[2]),
                        native_gap_m=float(g[2]),
                        spring_energy_j=float(e[2]),
                    )
                    for i, (s, g, e) in enumerate(zip(points, gaps, springs))
                ],
                checks=checks,
                passed=all(v["utilization"] <= 1 for v in checks.values()),
            )
        )
    return dict(
        schema_version="1.0",
        kind="planar_contact_result",
        request_sha256=case_digest(r),
        passed=all(row["passed"] for row in rows),
        frames=rows,
        history=history,
        scope=(
            "Axial equal-modulus elastic blocks with uniform lateral Poisson expansion, planar frictionless finite-penalty contact. No friction, CAD contact, rotation, plasticity or thermal contact. Time is load progression, not physical time."
            if p.poisson_ratio
            else "Axial zero-Poisson elastic blocks, planar frictionless finite-penalty contact. No friction, CAD contact, rotation, plasticity or thermal contact. Time is load progression, not physical time."
        ),
    )
