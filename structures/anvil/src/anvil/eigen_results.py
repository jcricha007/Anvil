"""Native eigenpair audit using sparse exported matrices, never an eigensolver."""

import re
from pathlib import Path
import numpy as np
from .models import SolveError
from .mystran_native import _text
from .io import case_digest


def _rows(lines, start):
    rows = []
    for line in lines[start:]:
        if re.match(r"^\s*\d+\s+", line):
            try:
                rows.append([float(v.replace("D", "E")) for v in line.split()])
            except ValueError as exc:
                raise SolveError("Invalid native DAT number.") from exc
        elif rows:
            break
    try:
        a = np.asarray(rows, float)
    except ValueError as exc:
        raise SolveError("Inconsistent native DAT rows.") from exc
    if not np.isfinite(a).all():
        raise SolveError("Nonfinite native DAT output.")
    return a


def read_dat(r, path):
    return read_dat_lines(r, _text(path).splitlines())


def read_dat_lines(r, lines):
    """Parse one native eigen table and its ordered displacement blocks."""
    compact = [re.sub(r"\s+", "", s) for s in lines]
    heading = "EIGENVALUEOUTPUT" if r.analysis == "modal" else "BUCKLINGFACTOROUTPUT"
    headers = [i for i, s in enumerate(compact) if s == heading]
    if len(headers) != 1:
        raise SolveError("Expected one native eigenvalue table.")
    table = _rows(lines, headers[0] + 1)
    width = 5 if r.analysis == "modal" else 2
    if table.shape != (r.modes, width) or not np.array_equal(
        table[:, 0], np.arange(1, r.modes + 1)
    ):
        raise SolveError("Incomplete/duplicate native eigenvalue IDs.")
    modeids = [
        int(s[len("EIGENVALUENUMBER") :])
        for s in compact
        if re.fullmatch(r"EIGENVALUENUMBER\d+", s)
    ]
    if modeids != list(range(1, r.modes + 1)):
        raise SolveError("Incomplete/duplicate native mode shape headers.")
    blocks = [
        _rows(lines, i + 1)
        for i, s in enumerate(lines)
        if s.strip().startswith("displacements (vx,vy,vz) for set ALLN and time")
    ]
    extra = int(r.analysis == "buckling")
    n = len(r.case.mesh.nodes)
    if len(blocks) != r.modes + extra or any(
        b.shape != (n, 4) or not np.array_equal(b[:, 0], np.arange(1, n + 1))
        for b in blocks
    ):
        raise SolveError("Incomplete/duplicate native displacement tables.")
    # Bind each displacement block to its immediately preceding mode header.
    active, seen = 0, []
    for s in compact:
        if re.fullmatch(r"EIGENVALUENUMBER\d+", s):
            active = int(s[len("EIGENVALUENUMBER") :])
        if s.startswith("displacements(vx,vy,vz)forsetALLNandtime"):
            seen.append(active)
    if seen != ([0] if extra else []) + modeids:
        raise SolveError("Native displacement/mode header mapping mismatch.")
    return (
        table,
        [b[:, 1:] for b in blocks[extra:]],
        blocks[0][:, 1:] if extra else None,
    )


def check_frd(r, path, shapes, preload, *, prefix_vectors=(), field_names=None, times=None):
    lines = _text(path).splitlines()
    if not lines or lines[-1].strip() != "9999":
        raise SolveError("Incomplete native eigen FRD.")
    nodes, elements, disps = [], [], []
    active = None
    fields, field_times = [], []
    current_time = None
    for line in lines:
        if line.startswith("    2C"):
            if nodes:
                raise SolveError("Duplicate FRD geometry.")
            active = "nodes"
        elif line.startswith("    3C"):
            active = "elements"
        elif line.startswith("  100CL"):
            try:
                current_time = float(line[12:24])
            except ValueError as exc:
                raise SolveError("Invalid FRD field time.") from exc
        elif line.startswith(" -4"):
            field = line.split()[1]
            if field not in ({"DISP"} if field_names is None else set(field_names)):
                raise SolveError("Unsupported eigen FRD field.")
            fields.append(field)
            field_times.append(current_time)
            active = "disp"
            disps.append([])
        elif line.startswith(" -3"):
            active = None
        elif line.startswith(" -1"):
            if active in {"nodes", "disp"}:
                try:
                    row = [
                        int(line[3:13]),
                        *[float(line[i : i + 12]) for i in (13, 25, 37)],
                    ]
                except ValueError as exc:
                    raise SolveError("Invalid FRD vector.") from exc
                (nodes if active == "nodes" else disps[-1]).append(row)
            elif active == "elements":
                values = list(map(int, line.split()))
                if values[2] != 6:
                    raise SolveError("Expected native C3D10 topology.")
                elements.append([values[1]])
        elif line.startswith(" -2") and active == "elements":
            elements[-1].extend(map(int, line.split()[1:]))
    n = len(r.case.mesh.nodes)
    xyz = np.asarray(nodes)
    if (
        xyz.shape != (n, 4)
        or not np.array_equal(xyz[:, 0], np.arange(1, n + 1))
        or not np.allclose(xyz[:, 1:], r.case.mesh.nodes, rtol=6e-6, atol=0)
    ):
        raise SolveError("FRD geometry/input mismatch.")
    expected = np.column_stack(
        [
            np.arange(1, len(r.case.mesh.tetrahedra) + 1),
            np.asarray(r.case.mesh.tetrahedra) + 1,
        ]
    )
    if not np.array_equal(elements, expected):
        raise SolveError("FRD topology/input mismatch.")
    vectors = list(prefix_vectors) + ([preload] if preload is not None else []) + shapes
    if field_names is not None and fields != list(field_names):
        raise SolveError("Native FRD field order/count mismatch.")
    if times is not None and (len(field_times) != len(times)
            or any(t is None or not np.isfinite(t) or abs(t-want) > 6e-6*max(abs(want), 1e-12)
                   for t, want in zip(field_times, times))):
        raise SolveError("Native FRD physical times differ from the requested history.")
    if len(disps) != len(vectors):
        raise SolveError("FRD mode count mismatch.")
    for raw, vector in zip(disps, vectors):
        a = np.asarray(raw)
        if (
            a.shape != (n, 4)
            or not np.array_equal(a[:, 0], np.arange(1, n + 1))
            or not np.isfinite(a).all()
            or np.max(np.abs(a[:, 1:] - vector)) > 1e-5 * np.max(np.abs(vector))
        ):
            raise SolveError("FRD/DAT mode shape mismatch.")


class UpperMatrix:
    """Bounded symmetric upper-triangle coordinate matrix with O(nnz) products."""

    def __init__(self, path, n):
        try:
            values = np.array(
                [
                    [float(v) for v in line.split()]
                    for line in _text(path).splitlines()
                    if line.strip()
                ]
            )
        except ValueError as exc:
            raise SolveError("Invalid native matrix.") from exc
        if values.ndim != 2 or values.shape[1] != 3 or not np.isfinite(values).all():
            raise SolveError("Invalid native matrix dimensions/values.")
        i, j = values[:, :2].T
        if (
            np.any(i != np.floor(i))
            or np.any(j != np.floor(j))
            or np.any(i < 1)
            or np.any(j > n)
            or np.any(i > j)
        ):
            raise SolveError("Invalid native matrix indices.")
        self.i, self.j, self.v, self.n = (
            i.astype(int) - 1,
            j.astype(int) - 1,
            values[:, 2],
            n,
        )
        keys = self.i * n + self.j
        if len(np.unique(keys)) != len(keys) or not np.array_equal(
            np.sort(self.i[self.i == self.j]), np.arange(n)
        ):
            raise SolveError("Duplicate matrix entry or incomplete diagonal.")
        self.off = self.i != self.j
        sums = np.bincount(self.i, weights=np.abs(self.v), minlength=n) + np.bincount(
            self.j[self.off], weights=np.abs(self.v[self.off]), minlength=n
        )
        self.norm = float(sums.max())

    def dot(self, x):
        return np.bincount(
            self.i, weights=self.v * x[self.j], minlength=self.n
        ) + np.bincount(
            self.j[self.off],
            weights=self.v[self.off] * x[self.i[self.off]],
            minlength=self.n,
        )


def eigen_result(r, directory):
    root = Path(directory)
    table, shapes, preload = read_dat(r, root / "native/model.dat")
    check_frd(r, root / "native/model.frd", shapes, preload)
    return audit_eigenpairs(r, root, table, shapes, preload)


def audit_eigenpairs(r, root, table, shapes, preload=None):
    """Audit already parsed native vectors against the exported native matrices."""
    from .solid_eigen import EIGEN_TOLERANCE, BACKWARD_TOLERANCE

    root = Path(root)
    fixed = {(s.node + 1, d) for s in r.case.supports for d in s.dofs}
    expected = {
        (i + 1, d) for i in range(len(r.case.mesh.nodes)) for d in (1, 2, 3)
    } - fixed
    dofs = []
    for line in _text(root / "matrices/model.dof").splitlines():
        m = re.fullmatch(r"(\d+)\.([123])", line.strip())
        if not m:
            raise SolveError("Invalid native free-DOF map.")
        dofs.append(tuple(map(int, m.groups())))
    if len(dofs) != len(expected) or set(dofs) != expected:
        raise SolveError("Native free-DOF map differs from supports.")
    n = len(dofs)
    k = UpperMatrix(root / "matrices/model.sti", n)
    b = UpperMatrix(
        root
        / ("matrices/model.mas" if r.analysis == "modal" else "matrices/model.str"),
        n,
    )
    indices = np.array([(node - 1) * 3 + d - 1 for node, d in dofs])
    fixed_indices = np.array([(node - 1) * 3 + d - 1 for node, d in sorted(fixed)])
    checks = dict(
        backward_error=0.0,
        rayleigh_relative=0.0,
        fixed_dof_relative=0.0,
        metric_orthogonality=0.0,
        frequency_identity_relative=0.0,
        reference_displacement_relative=0.0,
    )
    modes = []
    vectors = []
    metric = []
    for row, shape in zip(table, shapes):
        value = float(row[1])
        peak = float(np.linalg.norm(shape, axis=1).max())
        if (
            not np.isfinite(value)
            or value == 0
            or peak <= 0
            or (
                r.analysis == "modal"
                and (value <= 0 or row[2] <= 0 or row[3] <= 0 or row[4] != 0)
            )
        ):
            raise SolveError(
                "Unsupported zero/complex/nonpositive modal eigenvalue or empty shape."
            )
        flat = shape.ravel()
        x = flat[indices]
        kx = k.dot(x)
        bx = b.dot(x)
        energy = float(x @ kx)
        generalized = float(x @ bx)
        if (
            energy <= 0
            or generalized == 0
            or (r.analysis == "modal" and generalized <= 0)
        ):
            raise SolveError("Invalid native eigenvector metric.")
        backward = float(
            np.max(np.abs(kx - value * bx))
            / max((k.norm + abs(value) * b.norm) * np.max(np.abs(x)), 1e-300)
        )
        rayleigh = energy / generalized
        checks["backward_error"] = max(checks["backward_error"], backward)
        checks["rayleigh_relative"] = max(
            checks["rayleigh_relative"], abs(rayleigh / value - 1)
        )
        checks["fixed_dof_relative"] = max(
            checks["fixed_dof_relative"],
            float(np.max(np.abs(flat[fixed_indices])) / peak),
        )
        if r.analysis == "modal":
            checks["frequency_identity_relative"] = max(
                checks["frequency_identity_relative"],
                abs(row[2] ** 2 / value - 1),
                abs(row[3] * 2 * np.pi / row[2] - 1),
            )
        vectors.append(x)
        metric.append(bx if r.analysis == "modal" else kx)
        modes.append(
            dict(
                mode=int(row[0]),
                eigenvalue=value,
                frequency_hz=float(row[3]) if r.analysis == "modal" else None,
                buckling_factor=value if r.analysis == "buckling" else None,
                shape_unit_peak=(shape / peak).tolist(),
                native_shape_peak=peak,
                generalized_metric=generalized,
                rayleigh_value=rayleigh,
                backward_error=backward,
            )
        )
    for i in range(r.modes):
        for j in range(i):
            corr = abs(float(vectors[i] @ metric[j])) / np.sqrt(
                abs(float(vectors[i] @ metric[i]) * float(vectors[j] @ metric[j]))
            )
            checks["metric_orthogonality"] = max(
                checks["metric_orthogonality"], float(corr)
            )
    if r.analysis == "buckling":
        from .solid_archives import read_solid_run
        from .beam_archives import _json, _bytes

        report = (
            _json(_bytes(root / "run.json"), "run.json")
            if (root / "run.json").exists()
            else None
        )
        paths = list((root / "preload").glob("solid-*"))
        if len(paths) != 1:
            raise SolveError("Expected one checked reference-static archive.")
        loaded = read_solid_run(paths[0])
        if case_digest(loaded["case"]) != case_digest(r.case):
            raise SolveError("Buckling reference case mismatch.")
        if (
            report
            and report.get("preload_directory") != paths[0].relative_to(root).as_posix()
        ):
            raise SolveError("Buckling reference archive mismatch.")
        u = np.asarray(loaded["result"]["displacement_m"])
        checks["reference_displacement_relative"] = float(
            np.max(np.abs(preload - u)) / max(np.max(np.abs(u)), 1e-300)
        )
    mass = None
    if r.analysis == "modal":
        from .solids import GAUSS, gradients

        nodes = np.asarray(r.case.mesh.nodes)
        volume = sum(
            gradients(nodes[list(t)], q)[2] / 24
            for t in r.case.mesh.tetrahedra
            for q in GAUSS
        )
        mass = float(volume * r.density_kg_m3)
    passed = all(
        v <= (BACKWARD_TOLERANCE if key == "backward_error" else EIGEN_TOLERANCE)
        for key, v in checks.items()
    )
    return dict(
        schema_version="1.0",
        kind="solid_eigen_result",
        analysis=r.analysis,
        request_sha256=case_digest(r),
        modes=modes,
        mass_kg=mass,
        checks=checks,
        passed=passed,
        warnings=[
            "Normalized mode vectors are dimensionless with arbitrary sign/amplitude, not predicted displacements.",
            "Repeated modes can rotate within their eigenspace.",
            "Native matrix checks establish algebraic consistency, not independent FE accuracy.",
            (
                "Unloaded undamped constrained modes only."
                if r.analysis == "modal"
                else "Signed factors scale the complete reference force pattern; they are not safety factors or nonlinear collapse loads."
            ),
        ],
    )
