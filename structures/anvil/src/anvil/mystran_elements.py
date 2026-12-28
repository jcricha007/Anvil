"""MYSTRAN 19 TRI3 printed fiber fields and independently checked XY recovery.

This module does no FE solve. It parses native stresses/strains, rotates tensors
and checks their kinematics, constitutive relation, internal forces and energy.
"""

import math
from pathlib import Path
import re

import numpy as np

from .io import case_digest
from .models import AnalysisCase, AnalysisResult, SolveError

ELEMENT_TOLERANCE = 5e-5  # ES13.5 element output has six significant figures.


def read_element_f06(path: str | Path, element_count: int) -> dict:
    """Read complete paired TRI3 fiber rows; reject other frames/types/subcases."""
    from .mystran_native import _text
    if type(element_count) is not int or not 1 <= element_count <= 40000:
        raise SolveError("Element count must match the supported ANVIL TRI3 mesh.")
    text = _text(Path(path))
    if "* * * END OF JOB * * *" not in text:
        raise SolveError("Element reader requires a completed MYSTRAN F06 report.")
    rows = text.splitlines()
    sections, ready, current, subcase = {}, {}, None, None
    titles = {"ELEMENTSTRESSESINLOCALELEMENTCOORDINATESYSTEM": "stress_fibers",
              "ELEMENTSTRAINSINLOCALELEMENTCOORDINATESYSTEM": "strain_fibers"}
    i = 0
    while i < len(rows):
        line = rows[i]
        i += 1
        compact = "".join(line.upper().split())
        if line.strip().startswith("OUTPUT FOR SUBCASE"):
            match = re.fullmatch(r"OUTPUT FOR SUBCASE\s+(\d+)", line.strip())
            if not match or int(match[1]) != 1:
                raise SolveError("Element reader supports only static subcase 1.")
            subcase, current = 1, None
            continue
        if line.strip().startswith("OUTPUT FOR EIGENVECTOR"):
            raise SolveError("Eigenvector element output is unsupported.")
        if compact.startswith("ELEMENTSTRESSESIN") or compact.startswith("ELEMENTSTRAINSIN"):
            if compact not in titles or subcase != 1:
                raise SolveError("Expected local-element stress/strain output in subcase 1.")
            current = titles[compact]
            if current in sections:
                raise SolveError("Duplicate native element table.")
            sections[current], ready[current] = {}, set()
            continue
        if current is None:
            continue
        if compact.startswith("FORELEMENTTYPE"):
            if compact != "FORELEMENTTYPETRIA3":
                raise SolveError("Only the exported TRI3 element table is supported.")
            ready[current].add("type")
        if "ELEMENTLOCATIONFIBER" in compact and "INELEMENTCOORDSYSTEM" in compact:
            ready[current].add("fiber")
        if "NORMAL-XNORMAL-YSHEAR-XY" in compact:
            ready[current].add("columns")
        if "VONMISES" in compact:
            ready[current].add("vm")
        if "------------" in line:
            current = None
            continue
        if line[13:20] == "in elem":
            raise SolveError("Orphan native element continuation row.")
        candidate = "Anywhere" in line or (len(line) >= 9 and re.fullmatch(r"\s*\d+", line[1:9]))
        if not candidate:
            continue
        if ready[current] != {"type", "fiber", "columns", "vm"} or i >= len(rows):
            raise SolveError("Missing native element column/fiber/type header or continuation.")
        second = rows[i]
        i += 1
        try:
            if len(line) != 149 or line[0] != " " or line[9:23] != " "*4 + "Anywhere" + " "*2:
                raise ValueError("Invalid first fiber row width or location")
            if len(second) != 123 or second[:23] != " "*13 + "in elem" + " "*3:
                raise ValueError("Invalid second fiber row width or location")
            element = int(line[1:9])
            if not 1 <= element <= element_count or element in sections[current]:
                raise ValueError("Unknown or duplicate element ID")
            def fields(row):
                values = [float(row[j:j+13].replace("D", "E")) for j in (23, 36, 49, 62)]
                values.append(float(row[75:84]))
                values.extend(float(row[j:j+13].replace("D", "E")) for j in range(84, len(row), 13))
                if not all(math.isfinite(v) for v in values):
                    raise ValueError("Nonfinite fiber field")
                return values
            pair = [fields(line), fields(second)]
        except ValueError as exc:
            raise SolveError(f"Invalid native element record: {exc}") from exc
        sections[current][element] = pair
    if set(sections) != set(titles.values()) or any(len(v) != element_count for v in sections.values()):
        raise SolveError("Native F06 must contain both fiber pairs for every element in both tables.")
    return {name: [elements[j] for j in range(1, element_count+1)] for name, elements in sections.items()}


def to_global(values, cosine, sine, *, engineering_strain=False):
    """Rotate local symmetric tensor to XY; engineering gamma = 2 epsilon_xy."""
    x, y, shear = values
    off = shear/2 if engineering_strain else shear
    Q = np.array([[cosine, -sine], [sine, cosine]])
    global_tensor = Q @ np.array([[x, off], [off, y]]) @ Q.T
    return np.array([global_tensor[0, 0], global_tensor[1, 1],
                     global_tensor[0, 1]*(2 if engineering_strain else 1)])


def printed_roundoff(values, decimal_places):
    """Half an ES-format final digit, zero for native exact-zero substitution.

    Use the decimal exponent of the printed number, including a carry across a
    decade. Formatting an already parsed ES number recovers that exponent.
    This covers output quantization, not solver or modeling error.
    """
    values = np.asarray(values, dtype=float)
    bounds = np.array([0.0 if value == 0 else .5*10.0**(
        int(format(abs(value), f".{decimal_places}E").split("E")[1])-decimal_places)
        for value in values.ravel()]).reshape(values.shape)
    return bounds


def recover_element_result(case: AnalysisCase, nodal: dict, fields: dict, reference: AnalysisResult | None = None,
                           *, rounding_diagnostics: dict | None = None):
    """Build native result and comparison metrics; caller archives only on pass.

    An optional SolidsPy reference adds cross-solver comparisons.
    Kinematics gates componentwise excess beyond propagated native print rounding.
    Uses native averaged equal-face fields, not reference or reconstructed fields
    in the returned result. The textbook B operator is used only for checks.
    """
    from . import __version__
    case = AnalysisCase.model_validate(case.model_dump())
    if reference is not None and reference.case_sha256 != case_digest(case):
        raise SolveError("Native element reference belongs to a different case.")
    xy = np.asarray(case.nodes)
    u6, r6 = np.asarray(nodal["displacement_6dof"]), np.asarray(nodal["spc_force_6dof"])
    if u6.shape != (len(xy), 6) or r6.shape != u6.shape or not np.isfinite([u6, r6]).all():
        raise SolveError("Native nodal arrays do not match the case.")
    if set(fields) != {"stress_fibers", "strain_fibers"} or any(len(v) != len(case.triangles) for v in fields.values()):
        raise SolveError("Native element arrays do not match the case.")
    E, nu, t = case.material.young_modulus_pa, case.material.poisson_ratio, case.thickness_m
    D = E/(1-nu**2)*np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1-nu)/2]])
    stress, strain, kinematic, areas, operators = [], [], [], [], []
    kinematic_roundoff = []
    displacement_roundoff = printed_roundoff(u6[:, :2], 6)
    differences = {"stress_face_difference": [], "strain_face_difference": [],
                   "transverse_stress": [], "transverse_strain": [], "von_mises": []}
    fiber_error = 0.0
    for j, tri in enumerate(case.triangles):
        pair_s, pair_e = fields["stress_fibers"][j], fields["strain_fibers"][j]
        if [len(v) for v in pair_s] != [10, 8] or [len(v) for v in pair_e] != [10, 8]:
            raise SolveError("Expected native upper/lower fiber record shapes.")
        if not all(math.isfinite(v) for pair in (pair_s, pair_e) for row in pair for v in row):
            raise SolveError("Nonfinite native element field.")
        for pair in (pair_s, pair_e):
            distances = sorted(row[0] for row in pair)
            fiber_error = max(fiber_error, max(abs(distances[0]+t/2), abs(distances[1]-t/2))/t)
        p = xy[list(tri)]
        edge = p[1] - p[0]
        c, s = edge/np.linalg.norm(edge)
        sigmas = [to_global(v[1:4], c, s) for v in pair_s]
        epsilons = [to_global(v[1:4], c, s, engineering_strain=True) for v in pair_e]
        sigma, epsilon = np.mean(sigmas, axis=0), np.mean(epsilons, axis=0)
        stress.append(sigma); strain.append(epsilon)
        differences["stress_face_difference"].append(sigmas[0] - sigmas[1])
        differences["strain_face_difference"].append(epsilons[0] - epsilons[1])
        differences["transverse_stress"].extend(pair_s[0][8:10])
        differences["transverse_strain"].extend(pair_e[0][8:10])
        for v in pair_s:
            sx, sy, tau = v[1:4]
            vm = math.sqrt(max(0, sx*sx - sx*sy + sy*sy + 3*tau*tau))
            differences["von_mises"].append(v[7] - vm)
        # Translation-invariant textbook CST operator using local node differences.
        a, b = p[1]-p[0], p[2]-p[0]
        twice_area = a[0]*b[1] - a[1]*b[0]
        bx = np.array([a[1]-b[1], b[1], -a[1]])/twice_area
        by = np.array([b[0]-a[0], -b[0], a[0]])/twice_area
        B = np.zeros((3, 6))
        B[0, 0::2], B[1, 1::2], B[2, 0::2], B[2, 1::2] = bx, by, by, bx
        element_u = u6[list(tri), :2].ravel()
        kinematic.append(B @ element_u)
        # |B| delta_u + |T_gamma| delta_e bounds independently rounded F06
        # displacements (ES14.6) and native local fiber strain (ES13.5).
        cs = abs(c*s)
        abs_rotation = np.array([[c*c, s*s, cs], [s*s, c*c, cs],
                                 [2*cs, 2*cs, abs(c*c-s*s)]])
        local_roundoff = np.mean([printed_roundoff(v[1:4], 5) for v in pair_e], axis=0)
        bound = np.abs(B) @ displacement_roundoff[list(tri)].ravel() + abs_rotation @ local_roundoff
        # Floating-point arithmetic in the small matrix products is distinct
        # from the printed-decimal bound and contributes only machine precision.
        bound += 64*np.finfo(float).eps*(np.abs(B) @ np.abs(element_u) + np.abs(epsilon))
        kinematic_roundoff.append(bound)
        areas.append(twice_area/2); operators.append(B)
    stress, strain = np.asarray(stress), np.asarray(strain)
    tiny = np.finfo(float).tiny
    s_scale = max(float(np.max(np.abs(reference.element_stress_pa if reference is not None else stress))), tiny)
    e_scale = max(float(np.max(np.abs(reference.element_strain if reference is not None else strain))), tiny)
    def discrepancy(a, b, scale):
        return float(np.max(np.abs(np.asarray(a)-np.asarray(b)))/scale)
    from .mystran_native import _loads
    force = _loads(case)
    f_scale = max(float(np.linalg.norm(force, axis=1).sum()), tiny)
    fixed = np.zeros_like(force, dtype=bool)
    for bc in case.constraints:
        fixed[bc.node] |= (bc.ux, bc.uy)
    internal = np.zeros_like(force)
    for tri, area, B, sigma in zip(case.triangles, areas, operators, stress):
        np.add.at(internal, list(tri), (t*area*(B.T @ sigma)).reshape(3, 2))
    residual = internal-force
    free_residual = float(np.linalg.norm(residual[~fixed])/f_scale)
    energy = float(.5*t*np.sum(np.asarray(areas)*np.einsum("ij,ij->i", stress, strain)))
    work = float(.5*np.sum(force*u6[:, :2]))
    energy_scale = max(abs(reference.strain_energy_j if reference is not None else energy), abs(work), tiny)
    raw_kinematic = np.abs(strain-np.asarray(kinematic))
    roundoff = np.asarray(kinematic_roundoff)
    excess_kinematic = np.maximum(raw_kinematic-roundoff, 0)
    precision = {"kinematic_raw_relative": float(raw_kinematic.max()/e_scale),
                 "kinematic_print_bound_relative": float(roundoff.max()/e_scale),
                 "nodal_format": "ES14.6", "element_strain_format": "ES13.5",
                 "kinematic_acceptance": "componentwise excess beyond propagated print rounding"}
    if rounding_diagnostics is not None:
        rounding_diagnostics.update(precision)
    checks = {"constitutive_relative": discrepancy(stress, strain @ D.T, s_scale),
              "kinematic_excess_relative": float(excess_kinematic.max()/e_scale),
              "stress_face_difference_relative": discrepancy(differences["stress_face_difference"], 0, s_scale),
              "strain_face_difference_relative": discrepancy(differences["strain_face_difference"], 0, e_scale),
              "transverse_stress_relative": discrepancy(differences["transverse_stress"], 0, s_scale),
              "transverse_strain_relative": discrepancy(differences["transverse_strain"], 0, e_scale),
              "native_von_mises_relative": discrepancy(differences["von_mises"], 0, s_scale),
              "fiber_distance_relative": fiber_error,
              "free_internal_residual_relative": free_residual,
              "reaction_from_stress_relative": discrepancy(residual[fixed], r6[:, :2][fixed], f_scale),
              "integrated_energy_work_relative": abs(energy-work)/energy_scale}
    if reference is not None:
        checks.update(stress_reference_relative=discrepancy(stress, reference.element_stress_pa, s_scale),
                      strain_reference_relative=discrepancy(strain, reference.element_strain, e_scale),
                      integrated_energy_reference_relative=abs(energy-reference.strain_energy_j)/energy_scale)
    if energy < 0 or not all(math.isfinite(v) for v in [energy, *checks.values()]):
        raise SolveError("Nonfinite or negative native element energy/check metrics.")
    sx, sy, shear = stress.T
    vm = np.sqrt(np.maximum(0, sx*sx - sx*sy + sy*sy + 3*shear*shear))
    reaction = np.where(fixed, r6[:, :2], 0)
    total = force + reaction
    center = xy - xy.mean(axis=0)
    length = float(np.ptp(xy, axis=0).max())
    result = AnalysisResult(case_sha256=case_digest(case), case_name=case.name,
        backend="mystran-experimental" if reference is not None else "mystran", backend_version="19.0.0", application_version=__version__,
        displacement_m=u6[:, :2].tolist(), reaction_n=reaction.tolist(),
        element_strain=strain.tolist(), element_stress_pa=stress.tolist(), element_von_mises_pa=vm.tolist(),
        max_displacement_m=float(np.linalg.norm(u6[:, :2], axis=1).max()), max_von_mises_pa=float(vm.max()),
        strain_energy_j=energy, free_residual_relative=free_residual,
        force_balance_relative=float(np.linalg.norm(total.sum(axis=0))/f_scale),
        moment_balance_relative=float(abs(np.sum(center[:, 0]*total[:, 1]-center[:, 1]*total[:, 0]))/(length*f_scale)),
        warnings=["Native MYSTRAN 19 TRI3 membrane result; linear static plane stress only.",
                  "Native stress/strain text has six significant figures; fields use global XY and engineering shear strain.",
                  "Kinematic checks propagate native print rounding through B; raw discrepancy is retained in diagnostics.",
                  "Physical consistency checks use rounded native text; passing is not a mesh convergence or solution error bound."])
    return result, checks
