"""Traditional FEM reference assemblies and source-format fixtures, no native claim."""

import json, sys
import numpy as np
import pytest
from anvil import mystran_native as native
from anvil.beams import BeamCantilever
from anvil.beam_elements import parse_beam_elements, recover_beam_elements
from anvil.engineering_examples import (
    portal_frame,
    shell_plate,
    thermal_plate,
    rectangle_mesh,
)
from anvil.structural import (
    StructuralCase,
    StructuralLoad,
    StructuralSupport,
    FrameMember,
    render_structural_deck,
)
from anvil.structural_results import structural_result, parse_shell_nodal_forces
from anvil.thermal import (
    validate_thermal_result,
    write_elmer_input,
    read_thermal_vtu,
    solve_thermal,
)
from anvil.transfer import PressureSurface, transfer_pressure
from anvil.engineering_runs import (
    solve_structural,
    read_engineering_run,
    copy_engineering_run,
)
from anvil.models import CaseError, SolveError
from test_mystran_native import f06_text


def frame_reference(c):
    """Test-only standard 6x6 Euler-Bernoulli/Timoshenko frame stiffness."""
    n = len(c.nodes)
    K = np.zeros((3 * n, 3 * n))
    F = np.zeros(3 * n)
    members = []
    for l in c.loads:
        F[3 * l.node : 3 * l.node + 3] += [l.force_n[0], l.force_n[1], l.moment_nm[2]]
    for m in c.members:
        ia, ib = m.nodes
        delta = np.subtract(c.nodes[ib], c.nodes[ia])
        L = np.linalg.norm(delta)
        co, si = delta / L
        E = c.material.young_modulus_pa
        A = m.section.area_m2
        I = m.section.bending_inertia_m4
        phi = (
            12
            * E
            * I
            / (m.shear_factor * (E / (2 * (1 + c.material.poisson_ratio))) * A * L**2)
            if m.shear_factor
            else 0
        )
        a = E * A / L
        b = 12 * E * I / ((1 + phi) * L**3)
        d = 6 * E * I / ((1 + phi) * L**2)
        e = (4 + phi) * E * I / ((1 + phi) * L)
        g = (2 - phi) * E * I / ((1 + phi) * L)
        k = np.array(
            [
                [a, 0, 0, -a, 0, 0],
                [0, b, d, 0, -b, d],
                [0, d, e, 0, -d, g],
                [-a, 0, 0, a, 0, 0],
                [0, -b, -d, 0, b, -d],
                [0, d, g, 0, -d, e],
            ]
        )
        Q = np.array([[co, si, 0], [-si, co, 0], [0, 0, 1]])
        T = np.zeros((6, 6))
        T[:3, :3] = T[3:, 3:] = Q
        ids = np.array([3 * ia, 3 * ia + 1, 3 * ia + 2, 3 * ib, 3 * ib + 1, 3 * ib + 2])
        temp = (
            (
                (c.temperatures_k[ia] + c.temperatures_k[ib]) / 2
                - c.reference_temperature_k
            )
            if c.temperatures_k is not None
            else 0
        )
        thermal = (
            E * A * c.thermal_expansion_per_k * temp * np.array([-1, 0, 0, 1, 0, 0])
        )
        K[np.ix_(ids, ids)] += T.T @ k @ T
        F[ids] += T.T @ thermal
        members.append((ids, T, k, thermal))
    fixed = [3 * s.node + {1: 0, 2: 1, 6: 2}[d] for s in c.supports for d in s.dofs]
    free = np.setdiff1d(np.arange(3 * n), fixed)
    u = np.zeros(3 * n)
    u[free] = np.linalg.solve(K[np.ix_(free, free)], F[free])
    r = K @ u - F
    U = np.zeros((n, 6))
    R = U.copy()
    U[:, [0, 1, 5]] = u.reshape(n, 3)
    R[:, [0, 1, 5]] = r.reshape(n, 3)
    force = []
    for ids, T, k, thermal in members:
        q = k @ (T @ u[ids]) - thermal
        force.append([-q[2], 0, q[5], 0, -q[1], 0, q[3], 0])
    return U, R, np.array(force)


def bar_text(c, forces):
    lines = [
        "OUTPUT FOR SUBCASE 1",
        "ELEMENT ENGINEERING FORCES",
        "FOR ELEMENT TYPE BAR",
    ]
    for i, f in enumerate(forces, 1):
        lines.append(" " * 16 + f"{i:8d}" + "".join(f"{v:14.6E}" for v in f))
    lines += [
        "-------------------",
        "ELEMENT STRESSES IN LOCAL ELEMENT COORDINATE SYSTEM",
        "FOR ELEMENT TYPE BAR",
    ]
    for i, (m, f) in enumerate(zip(c.members, forces), 1):
        y = np.array([1, 1, -1, -1]) * m.section.height_m / 2
        axial = f[6] / m.section.area_m2
        sig = -f[[0, 2], None] * y / m.section.bending_inertia_m4
        a = [*sig[0], axial, float(sig[0].max() + axial), float(sig[0].min() + axial)]
        b = [*sig[1], float(sig[1].max() + axial), float(sig[1].min() + axial)]
        lines += [
            " " + f"{i:8d}" + "".join(f"{v:14.6E}" for v in a) + " " * 26,
            " " * 9
            + "".join(f"{v:14.6E}" for v in b[:4])
            + " " * 14
            + "".join(f"{v:14.6E}" for v in b[4:])
            + " " * 26,
            "",
        ]
    return "\n".join(lines + ["-------------------", "* * * END OF JOB * * *"])


@pytest.mark.parametrize("shear", [0, 5 / 6])
@pytest.mark.parametrize("thermal", [False, True])
def test_general_portal_frame_against_traditional_matrix(tmp_path, shear, thermal):
    c = portal_frame()
    data = c.model_dump()
    for m in data["members"]:
        m["shear_factor"] = shear
    if thermal:
        data.update(temperatures_k=[343.15] * 4, thermal_expansion_per_k=23e-6)
    c = StructuralCase.model_validate(data)
    u, r, f = frame_reference(c)
    path = tmp_path / "model.F06"
    path.write_text(bar_text(c, f), encoding="ascii")
    result = structural_result(c, {"displacement_6dof": u, "spc_force_6dof": r}, path)
    assert max(result["checks"].values()) < 1e-6
    assert result["strain_energy_j"] > 0
    assert (
        "TEMP(LOAD) = 5" in render_structural_deck(c)
        if thermal
        else "CBAR*" in render_structural_deck(c)
    )
    wrong = f.copy()
    wrong[1, 0] += 100
    path.write_text(bar_text(c, wrong), encoding="ascii")
    assert (
        max(
            structural_result(c, {"displacement_6dof": u, "spc_force_6dof": r}, path)[
                "checks"
            ].values()
        )
        > 5e-5
    )


def test_cantilever_element_forces_energy_and_signed_corner_stress(tmp_path):
    b = BeamCantilever(axial_force_n=700, end_moment_nm=12, shear_factor=5 / 6)
    c = StructuralCase(
        nodes=b.nodes_m(),
        members=[
            FrameMember(
                nodes=(i, i + 1), section=b.section, shear_factor=b.shear_factor
            )
            for i in range(b.elements)
        ],
        supports=[StructuralSupport(node=0, dofs=[1, 2, 6])],
        loads=[
            StructuralLoad(
                node=b.elements,
                force_n=(b.axial_force_n, b.transverse_force_n, 0),
                moment_nm=(0, 0, b.end_moment_nm),
            )
        ],
    )
    u, r, f = frame_reference(c)
    fields = parse_beam_elements(bar_text(c, f), b.elements)
    recovered, checks = recover_beam_elements(b, fields)
    assert max(checks.values()) < 1e-6
    assert np.array(recovered["normal_stress_pa"]).shape == (b.elements, 2, 4)
    for bad in [
        bar_text(c, f).replace("END OF JOB", "BAD"),
        bar_text(c, f).replace("FOR ELEMENT TYPE BAR", "FOR ELEMENT TYPE BEAM"),
        bar_text(c, f) + "\nOUTPUT FOR SUBCASE 2",
    ]:
        with pytest.raises(SolveError):
            parse_beam_elements(bad, b.elements)


def test_structural_native_pipeline_and_solver_free_archives(tmp_path, monkeypatch):
    c = portal_frame()
    u, r, f = frame_reference(c)

    def execute(argv, cwd, timeout_s, label, *, on_start=None, **kw):
        (cwd / f"{label}.stdout.log").write_text(
            "MYSTRAN Version 19.0.0", encoding="ascii"
        )
        (cwd / f"{label}.stderr.log").write_text("", encoding="ascii")
        if label == "solve":
            on_start()
            (cwd / "model.F06").write_text(
                f06_text(u, r).replace("* * * END OF JOB * * *", "") + bar_text(c, f),
                encoding="ascii",
            )

    monkeypatch.setattr(native, "_execute", execute)
    folder = solve_structural(c, tmp_path, executable=sys.executable)
    loaded = read_engineering_run(folder)
    assert loaded["report"]["passed"]
    copied = copy_engineering_run(folder, tmp_path / "copy")
    assert read_engineering_run(copied)["request"] == c
    data = json.loads((copied / "result.json").read_text())
    data["normal_stress_pa"][0][0][0] += 1e7
    (copied / "result.json").write_text(json.dumps(data), encoding="utf-8")
    from anvil.engineering_runs import seal_run

    seal_run(copied, loaded["report"])
    with pytest.raises(CaseError):
        read_engineering_run(copied)


def vtu_text(c, T, u=None):
    xyz = " ".join(str(v) for x, y in c.mesh.nodes for v in [x, y, 0])
    tris = " ".join(str(i) for tri in c.mesh.triangles for i in tri)
    nt = len(c.mesh.triangles)
    displacement = (
        ""
        if u is None
        else '<DataArray Name="displacement" NumberOfComponents="2" format="ascii">'
        + " ".join(str(v) for row in u for v in row)
        + "</DataArray>"
    )
    return (
        f'<VTKFile><UnstructuredGrid><Piece><Points><DataArray format="ascii">{xyz}</DataArray></Points><Cells><DataArray Name="connectivity">{tris}</DataArray><DataArray Name="offsets">'
        + " ".join(str(3 * i) for i in range(1, nt + 1))
        + '</DataArray><DataArray Name="types">'
        + " ".join(["5"] * nt)
        + f'</DataArray></Cells><PointData><DataArray Name="temperature">'
        + " ".join(map(str, T))
        + f"</DataArray>{displacement}</PointData></Piece></UnstructuredGrid></VTKFile>"
    )


def test_steady_conduction_matches_fourier_and_free_expansion(tmp_path):
    c = thermal_plate(4, 2)
    T = 293.15 + 50 * np.array(c.mesh.nodes)[:, 0]
    data = validate_thermal_result(c, {"temperature_k": T})
    assert max(data["checks"].values()) < 1e-12
    np.testing.assert_allclose(
        data["element_heat_flux_w_m2"],
        np.tile([-205 * 50, 0], (len(c.mesh.triangles), 1)),
        atol=1e-9,
    )
    write_elmer_input(c, tmp_path / "input")
    assert "HeatSolver" in (tmp_path / "input/case.sif").read_text()
    c = thermal_plate(4, 2, True)
    d = c.model_dump()
    for bc in d["temperatures"]:
        bc["temperature_k"] = 343.15
    c = type(c).model_validate(d)
    T = np.full(len(c.mesh.nodes), 343.15)
    u = c.expansion_per_k * 50 * np.array(c.mesh.nodes)
    path = tmp_path / "solution.vtu"
    path.write_text(vtu_text(c, T, u), encoding="ascii")
    raw = read_thermal_vtu(path, c.mesh, mechanical=True)
    result = validate_thermal_result(c, raw)
    assert max(result["checks"].values()) < 1e-12
    np.testing.assert_allclose(result["element_stress_pa"], 0, atol=1e-6)
    u[5, 0] += 0.001
    assert (
        validate_thermal_result(c, {"temperature_k": T, "displacement_m": u})["checks"][
            "free_mechanical_residual_relative"
        ]
        > 1e-4
    )


@pytest.mark.parametrize("source_newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_native_thermal_pipeline_reopens_bound_vtu(
    tmp_path, monkeypatch, source_newline
):
    c = thermal_plate(2, 1)
    T = 293.15 + 50 * np.array(c.mesh.nodes)[:, 0]

    def execute(argv, cwd, timeout_s, label, *, on_start=None, **kw):
        (cwd / f"{label}.stdout.log").write_text(
            "MAIN: Version: 26.2-release", encoding="ascii"
        )
        (cwd / f"{label}.stderr.log").write_text("", encoding="ascii")
        if label == "solve":
            on_start()
            (cwd / "solution.vtu").write_text(vtu_text(c, T), encoding="ascii")

    monkeypatch.setattr(native, "_execute", execute)
    folder = solve_thermal(c, tmp_path, executable=sys.executable)
    # Reproduce both platforms' actual on-disk result bytes on any test host.
    # The archive manifest hashes those bytes, including their line endings.
    result_path = folder / "result.json"
    result_text = result_path.read_text(encoding="utf-8")
    result_path.write_bytes(result_text.replace("\n", source_newline).encode("utf-8"))
    from anvil.engineering_runs import seal_run

    seal_run(folder, json.loads((folder / "run.json").read_text(encoding="utf-8")))
    assert read_engineering_run(folder)["report"]["passed"]
    from anvil.transfer import transfer_temperature

    frame = StructuralCase(
        nodes=[(0, 0), (0.5, 0), (1, 0)],
        members=[FrameMember(nodes=(0, 1)), FrameMember(nodes=(1, 2))],
        supports=[StructuralSupport(node=0, dofs=[1, 2, 6])],
    )
    mapped, audit = transfer_temperature(folder, frame)
    np.testing.assert_allclose(mapped.temperatures_k, [293.15, 318.15, 343.15])
    from anvil.transfer import validate_transfer_audit

    assert validate_transfer_audit(audit, mapped) == audit
    import copy
    import hashlib

    assert (
        audit["source_result_sha256"]
        == hashlib.sha256(result_path.read_bytes()).hexdigest()
    )
    bad_hash = copy.deepcopy(audit)
    bad_hash["source_result_sha256"] = "0" * 64
    with pytest.raises(CaseError, match="checksum"):
        validate_transfer_audit(bad_hash, mapped)
    bad_field = copy.deepcopy(audit)
    bad_field["source_result"]["element_heat_flux_w_m2"][0][0] += 1
    # A matching hash must not bypass independent field recovery.
    bad_bytes = (
        (json.dumps(bad_field["source_result"], indent=2) + "\n")
        .replace("\n", source_newline)
        .encode("utf-8")
    )
    bad_field["source_result_sha256"] = hashlib.sha256(bad_bytes).hexdigest()
    with pytest.raises(CaseError, match="Invalid source thermal field"):
        validate_transfer_audit(bad_field, mapped)
    u, r, f = frame_reference(mapped)

    def structural_execute(argv, cwd, timeout_s, label, *, on_start=None, **kw):
        (cwd / f"{label}.stdout.log").write_text(
            "MYSTRAN Version 19.0.0", encoding="ascii"
        )
        (cwd / f"{label}.stderr.log").write_text("", encoding="ascii")
        if label == "solve":
            on_start()
            (cwd / "model.F06").write_text(
                f06_text(u, r).replace("* * * END OF JOB * * *", "")
                + bar_text(mapped, f),
                encoding="ascii",
            )

    monkeypatch.setattr(native, "_execute", structural_execute)
    coupled = solve_structural(
        mapped, tmp_path, executable=sys.executable, transfer_audit=audit
    )
    assert "transfer-audit.json" in read_engineering_run(coupled)["report"]["files"]
    portable = copy_engineering_run(coupled, tmp_path / "portable")
    assert read_engineering_run(portable)["transfer_audit"] == audit

    data = json.loads((folder / "result.json").read_text())
    data["temperature_k"][1] += 1
    (folder / "result.json").write_text(json.dumps(data), encoding="utf-8")
    from anvil.engineering_runs import seal_run

    seal_run(folder, json.loads((folder / "run.json").read_text()))
    with pytest.raises(CaseError):
        read_engineering_run(folder)


def test_pressure_transfer_force_moment_and_rigid_virtual_work():
    c = shell_plate(2, 1, 0)
    s = PressureSurface(
        points_m=[(0, 0, 0.01), (1, 0, 0.01), (0.3, 0.5, 0.01)],
        triangles=[(0, 1, 2)],
        pressure_pa=[1000],
        max_offset_m=0.02,
    )
    loaded, audit = transfer_pressure(s, c)
    assert max(audit["checks"].values()) < 1e-12
    # Rigid virtual motion v=t+omega cross x; moment couples must do work too.
    translation = np.array([0.1, 0.2, 0.3])
    omega = np.array([0.4, 0.5, 0.6])
    work = 0.0
    for l in loaded.loads:
        x = np.array([*c.nodes[l.node], 0])
        work += np.dot(l.force_n, translation + np.cross(omega, x)) + np.dot(
            l.moment_nm, omega
        )
    expected = np.dot(audit["source_force_n"], translation) + np.dot(
        audit["source_moment_nm"], omega
    )
    assert work == pytest.approx(expected, abs=1e-12)
    np.testing.assert_allclose(audit["source_force_n"], [0, 0, -250])
    with pytest.raises(CaseError):
        transfer_pressure(s.model_copy(update={"translation_m": (2, 0, 0)}), c)
    with pytest.raises(ValueError):
        PressureSurface.model_validate(
            {**s.model_dump(), "rotation": [(1, 0, 0), (0, 1, 0), (0, 0, -1)]}
        )


def test_shell_force_table_parses_fixed_columns_and_binds_ids():
    c = shell_plate(1, 1)
    lines = [
        "OUTPUT FOR SUBCASE 1",
        "ELEM NODAL FORCES IN BASIC COORDS",
        "FOR ELEMENT TYPE TRIA3",
    ]
    expected = np.zeros((len(c.nodes), 6))
    for eid, tri in enumerate(c.triangles, 1):
        for j, node in enumerate(tri):
            f = np.arange(6) + eid + node
            expected[node] += f
            lines.append(
                (" " * 7 + f"{eid:8d}" + " " if j == 0 else " " * 16)
                + f"{node+1:8d}"
                + "".join(f"{v:14.6E}" for v in f)
            )
    text = "\n".join(lines + ["-------------------", "* * * END OF JOB * * *"])
    internal, els = parse_shell_nodal_forces(text, c.triangles, len(c.nodes))
    np.testing.assert_allclose(internal, expected)
    with pytest.raises(SolveError):
        parse_shell_nodal_forces(
            text.replace("BASIC", "LOCAL"), c.triangles, len(c.nodes)
        )


def test_flat_shell_membrane_and_rotation_gradient_recovery(tmp_path):
    from types import SimpleNamespace
    from test_mystran_elements import element_text

    c = shell_plate(2, 1, 0)
    xy = np.array(c.nodes)
    u = np.zeros((len(xy), 6))
    u[:, 0] = 1e-5 * xy[:, 0]
    u[:, 1] = -c.material.poisson_ratio * 1e-5 * xy[:, 1]
    # This is a constitutive/kinematic patch, with supports/loads matching its
    # assembled constant-stress element end forces.
    E = c.material.young_modulus_pa
    stress = np.tile([E * 1e-5, 0, 0], (len(c.triangles), 1))
    strain = np.tile([1e-5, -c.material.poisson_ratio * 1e-5, 0], (len(c.triangles), 1))
    internal = np.zeros_like(u)
    lines = [
        "OUTPUT FOR SUBCASE 1",
        "ELEM NODAL FORCES IN BASIC COORDS",
        "FOR ELEMENT TYPE TRIA3",
    ]
    for eid, tri in enumerate(c.triangles, 1):
        p = xy[list(tri)]
        area = np.linalg.det(np.column_stack([p[1] - p[0], p[2] - p[0]])) / 2
        grad = np.array(
            [
                [p[1, 1] - p[2, 1], p[2, 1] - p[0, 1], p[0, 1] - p[1, 1]],
                [p[2, 0] - p[1, 0], p[0, 0] - p[2, 0], p[1, 0] - p[0, 0]],
            ]
        ) / (2 * area)
        for j, node in enumerate(tri):
            f = np.zeros(6)
            f[0] = grad[0, j] * stress[eid - 1, 0] * area * c.thickness_m
            internal[node] += f
            lines.append(
                (" " * 7 + f"{eid:8d}" + " " if j == 0 else " " * 16)
                + f"{node+1:8d}"
                + "".join(f"{v:14.6E}" for v in f)
            )
    d = c.model_dump()
    d["supports"] = [
        {"node": 0, "dofs": [1, 2, 3, 4, 5]},
        {"node": 2, "dofs": [2, 3, 4, 5]},
        {"node": 3, "dofs": [3, 4, 5]},
    ]
    d["loads"] = [
        {"node": i, "force_n": f[:3].tolist(), "moment_nm": f[3:].tolist()}
        for i, f in enumerate(internal)
    ]
    c = StructuralCase.model_validate(d)
    r = np.zeros_like(u)
    path = tmp_path / "model.F06"
    path.write_text(
        "\n".join(lines + ["-------------------"])
        + "\n"
        + element_text(
            c, SimpleNamespace(element_stress_pa=stress, element_strain=strain)
        ),
        encoding="ascii",
    )
    result = structural_result(c, {"displacement_6dof": u, "spc_force_6dof": r}, path)
    assert max(result["checks"].values()) < 1e-6
    u[4, 4] = 0.1
    assert (
        structural_result(c, {"displacement_6dof": u, "spc_force_6dof": r}, path)[
            "checks"
        ]["fiber_kinematic_excess_relative"]
        > 1e-4
    )


def test_beam_element_archive_and_csv_recompute(tmp_path, monkeypatch):
    from anvil.mystran_beams import check_mystran_beam
    from anvil.beam_archives import read_beam_run, export_beam_elements_csv
    from test_mystran_beams import fake_beam_execution

    b = BeamCantilever(axial_force_n=700, end_moment_nm=12)
    c = StructuralCase(
        nodes=b.nodes_m(),
        members=[
            FrameMember(nodes=(i, i + 1), section=b.section) for i in range(b.elements)
        ],
        supports=[StructuralSupport(node=0, dofs=[1, 2, 6])],
        loads=[
            StructuralLoad(
                node=b.elements,
                force_n=(b.axial_force_n, b.transverse_force_n, 0),
                moment_nm=(0, 0, b.end_moment_nm),
            )
        ],
    )
    _, _, f = frame_reference(c)
    fake_beam_execution(monkeypatch, b)
    original = native._execute

    def execute(*args, **kw):
        original(*args, **kw)
        if args[3] == "solve":
            path = args[1] / "model.F06"
            path.write_text(
                path.read_text().replace("* * * END OF JOB * * *", "") + bar_text(c, f),
                encoding="ascii",
            )

    monkeypatch.setattr(native, "_execute", execute)
    checked = check_mystran_beam(
        b, tmp_path, executable=sys.executable, include_elements=True
    )
    loaded = read_beam_run(checked.directory)
    assert loaded.elements and max(loaded.report["element_checks"].values()) < 5e-5
    assert export_beam_elements_csv(loaded, tmp_path / "sections.csv").is_file()


def test_batch_cli_examples_schemas_exports_and_missing_native(
    tmp_path, capsys, monkeypatch
):
    from anvil.cli import main

    for kind in ["frame", "shell", "thermal", "thermal-expansion"]:
        path = tmp_path / (kind + ".json")
        assert main(["engineering-demo", kind, str(path)]) == 0
        capsys.readouterr()
        assert path.exists()
        command = "export-structure" if kind in ["frame", "shell"] else "export-thermal"
        assert main([command, str(path), "--output", str(tmp_path / "exports")]) == 0
        assert json.loads(capsys.readouterr().out)["native_solver_executed"] is False
    for kind in ["structure", "thermal", "pressure"]:
        assert main(["schema", kind]) == 0
        assert json.loads(capsys.readouterr().out)["properties"]["schema_version"]
    monkeypatch.delenv("ANVIL_MYSTRAN_EXECUTABLE", raising=False)
    monkeypatch.delenv("ANVIL_ELMER_EXECUTABLE", raising=False)
    assert (
        main(["acceptance", "--require-native", "--output", str(tmp_path / "accept")])
        == 2
    )
    assert json.loads(capsys.readouterr().out)["full_native_acceptance"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"rotation": [(2, 0, 0), (0, 1, 0), (0, 0, 1)]},
        {"triangles": [(0, 0, 2)]},
        {"pressure_pa": [1, 2]},
    ],
)
def test_transfer_contract_rejects_inconsistent_inputs(change):
    with pytest.raises(ValueError):
        PressureSurface.model_validate(
            {
                "points_m": [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                "triangles": [(0, 1, 2)],
                "pressure_pa": [1],
                **change,
            }
        )


def test_transfer_audits_bind_saved_inputs_and_reject_stale_models():
    import copy
    from anvil.transfer import validate_transfer_audit

    c = shell_plate(2, 2, 0)
    s = PressureSurface(
        points_m=[(0, 0, 0), (1, 0, 0), (0, 0.5, 0)],
        triangles=[(0, 1, 2)],
        pressure_pa=[100],
    )
    mapped, audit = transfer_pressure(s, c)
    assert validate_transfer_audit(audit, mapped) == audit
    changed = copy.deepcopy(audit)
    changed["source_force_n"][2] += 1
    with pytest.raises(CaseError):
        validate_transfer_audit(changed, mapped)
    d = mapped.model_dump()
    d["loads"].append({"node": 0, "force_n": [1, 0, 0]})
    with pytest.raises(CaseError):
        validate_transfer_audit(audit, StructuralCase.model_validate(d))


def test_thermal_executable_directory_rejected_before_creating_run(tmp_path):
    runs = tmp_path / "runs"
    with pytest.raises(CaseError, match="path points to a folder"):
        solve_thermal(thermal_plate(), runs, executable=tmp_path)
    assert not runs.exists()
