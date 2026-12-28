"""Synthetic native fiber records plus independent tensor/CST checks; no native solve."""

import json
import math
from pathlib import Path
import sys

import numpy as np
import pytest

from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.io import case_digest
from anvil.models import SolveError
from anvil.mystran_elements import read_element_f06, recover_element_result, to_global, ELEMENT_TOLERANCE
from anvil import mystran_native as native
from anvil.service import solve_case
from test_mystran_native import arrays, f06_text


def element_text(case, reference, *, modify=None):
    """Explicit source-format 1703/1704 fixture, using inverse tensor rotation."""
    out = []
    for name, source in (("STRESSES", reference.element_stress_pa), ("STRAINS", reference.element_strain)):
        out += [" OUTPUT FOR SUBCASE        1", " E L E M E N T   " + " ".join(name) +
            "   I N   L O C A L   E L E M E N T   C O O R D I N A T E   S Y S T E M",
            " F O R   E L E M E N T   T Y P E   T R I A 3",
            "  Element Location Fiber " + name + " In Element Coord System Principal " + name,
            " ID Distance Normal-X Normal-Y Shear-XY Angle Major Minor von Mises Shear-XZ Shear-YZ"]
        for j, tri in enumerate(case.triangles):
            a, b = np.asarray(case.nodes)[list(tri)[:2]]
            c, s = (b-a)/np.linalg.norm(b-a)
            Q = np.array([[c, -s], [s, c]])
            x, y, shear = source[j]
            T = np.array([[x, shear/2 if name == "STRAINS" else shear],
                          [shear/2 if name == "STRAINS" else shear, y]])
            local = Q.T @ T @ Q
            x, y = local[0, 0], local[1, 1]
            shear = local[0, 1]*(2 if name == "STRAINS" else 1)
            major, minor = np.linalg.eigvalsh(local)[::-1]
            vm = math.sqrt(max(0, x*x-x*y+y*y+3*shear*shear)) if name == "STRESSES" else math.sqrt(4/9*(x*x-x*y+y*y)+shear*shear/3)
            pair = [[-case.thickness_m/2, x, y, shear, 0., major, minor, vm, 0., 0.],
                    [case.thickness_m/2, x, y, shear, 0., major, minor, vm]]
            if modify:
                modify(name, j, pair)
            def numbers(v):
                return "".join(f"{value:13.5E}" for value in v[:4]) + f"{v[4]:9.3f}" + "".join(f"{value:13.5E}" for value in v[5:])
            out += [f" {j+1:8d}    Anywhere  " + numbers(pair[0]), " "*13 + "in elem" + " "*3 + numbers(pair[1])]
        out += ["                                     ------------ ------------"]
    return "\n".join(out) + "\n* * * END OF JOB * * *\n"


@pytest.fixture
def model():
    pytest.importorskip("solidspy")
    case = rectangular_case(nx=2, ny=1, mode="tension", force_n=1000)
    return case, solve_case(case)


def test_engineering_shear_rotation_has_correct_factor_and_sign():
    c = math.sqrt(.5)
    np.testing.assert_allclose(to_global([0, 0, 20], c, c), [-20, 20, 0], atol=1e-14)
    np.testing.assert_allclose(to_global([0, 0, .02], c, c, engineering_strain=True), [-.01, .01, 0], atol=1e-17)
    np.testing.assert_allclose(to_global([100, 0, 0], 0, 1), [0, 100, 0], atol=1e-14)


@pytest.mark.parametrize("cyclic", [False, True])
def test_fiber_recovery_is_independent_of_local_triangle_axes(tmp_path, model, cyclic):
    case, reference = model
    if cyclic:
        case.triangles = [tri[1:] + tri[:1] for tri in case.triangles]
        reference = solve_case(case)
    path = tmp_path/"model.F06"
    path.write_text(element_text(case, reference), encoding="ascii")
    fields = read_element_f06(path, len(case.triangles))
    u, r = arrays(reference)
    result, checks = recover_element_result(case, {"displacement_6dof": u, "spc_force_6dof": r}, fields, reference)
    assert all(v <= ELEMENT_TOLERANCE for v in checks.values()), checks
    np.testing.assert_allclose(result.element_stress_pa, reference.element_stress_pa, rtol=1e-5, atol=2e-6*np.max(np.abs(reference.element_stress_pa)))
    assert result.strain_energy_j == pytest.approx(reference.strain_energy_j, rel=1e-5)
    assert result.backend == "mystran-experimental"
    assert result.case_sha256 == case_digest(case)


@pytest.mark.parametrize("fault", ["subcase", "material_frame", "quad", "missing_strain", "duplicate_table",
    "missing_element", "duplicate_element", "unknown_id", "missing_second", "width", "nonfinite", "curvature", "no_vm", "unfinished"])
def test_element_reader_rejects_bad_tables(tmp_path, model, fault):
    case, reference = model
    text = element_text(case, reference)
    rows = text.splitlines()
    index = next(i for i, row in enumerate(rows) if "Anywhere" in row)
    if fault == "subcase":
        text = text.replace("SUBCASE        1", "SUBCASE        2")
    elif fault == "material_frame":
        text = text.replace("L O C A L   E L E M E N T", "M A T E R I A L")
    elif fault == "quad":
        text = text.replace("T Y P E   T R I A 3", "T Y P E   Q U A D 4")
    elif fault == "missing_strain":
        text = text[:text.index(" OUTPUT FOR SUBCASE", 5)] + "\n* * * END OF JOB * * *\n"
    elif fault == "duplicate_table":
        text += text
    elif fault == "curvature":
        text = text.replace("Element Location Fiber", "Element Location Strain Curvature")
    elif fault == "no_vm":
        text = text.replace("von Mises", "Max Shear")
    elif fault == "unfinished":
        text = text.replace("* * * END OF JOB * * *", "")
    else:
        if fault == "missing_element":
            del rows[index:index+2]
        elif fault == "duplicate_element":
            rows[index+2] = " " + f"{1:8d}" + rows[index+2][9:]
        elif fault == "unknown_id":
            rows[index] = " " + f"{999:8d}" + rows[index][9:]
        elif fault == "missing_second":
            del rows[index+1]
        elif fault == "width":
            rows[index] = rows[index][:-1]
        elif fault == "nonfinite":
            rows[index] = rows[index][:36] + "NaN".rjust(13) + rows[index][49:]
        text = "\n".join(rows)
    path = tmp_path/"bad.F06"
    path.write_text(text, encoding="ascii")
    with pytest.raises(SolveError):
        read_element_f06(path, len(case.triangles))


def fake_element_execution(monkeypatch, case, *, modify=None):
    reference = solve_case(case)
    u, r = arrays(reference)
    def execute(argv, cwd, timeout_s, label, *, on_start=None):
        (cwd/f"{label}.stdout.log").write_text("MYSTRAN Version 19.0.0\n", encoding="ascii")
        (cwd/f"{label}.stderr.log").write_text("", encoding="ascii")
        if label == "solve":
            on_start()
            (cwd/"model.F06").write_text(f06_text(u, r).replace("* * * END OF JOB * * *", "") +
                                        element_text(case, reference, modify=modify), encoding="ascii")
    monkeypatch.setattr(native, "_execute", execute)
    return reference


def test_element_cli_archives_reopenable_native_contours(monkeypatch, tmp_path, model, capsys):
    from anvil.archives import read_run
    case, reference = model
    fake_element_execution(monkeypatch, case)
    path = tmp_path/"case.json"
    path.write_text(case.model_dump_json(), encoding="utf-8")
    assert main(["check-mystran", str(path), "--elements", "--executable", sys.executable,
                 "--output", str(tmp_path/"runs")]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "element_check_passed"
    loaded = read_run(payload["review_run_directory"])
    assert loaded.result.backend == "mystran-experimental"
    np.testing.assert_allclose(loaded.result.element_stress_pa, reference.element_stress_pa, atol=2e-6*np.max(np.abs(reference.element_stress_pa)), rtol=1e-5)
    report = json.loads((Path(payload["check_directory"])/"native-check.json").read_text(encoding="utf-8"))
    assert report["kind"] == "mystran_element_check" and report["passed"]
    assert "native-elements.json" in report["files"]


@pytest.mark.parametrize("bad", ["face", "strain", "transverse", "vm"])
def test_bad_element_physics_never_creates_a_review_run(monkeypatch, tmp_path, model, bad):
    case, _ = model
    def modify(name, j, pair):
        if j == 0 and name == "STRESSES":
            if bad == "face": pair[1][1] += 1e6
            if bad == "transverse": pair[0][8] = 1e6
            if bad == "vm": pair[0][7] *= 2
        if j == 0 and name == "STRAINS" and bad == "strain":
            pair[0][1] *= 2
            pair[1][1] *= 2
    fake_element_execution(monkeypatch, case, modify=modify)
    checked = native.check_mystran(case, tmp_path, executable=sys.executable, include_elements=True)
    assert checked.report["status"] == "comparison_failed" and not checked.report["passed"]
    assert "review_run_directory" not in checked.report
    assert not (checked.directory/"review-runs").exists()
    assert (checked.directory/"native-elements.json").is_file()


def test_exact_shear_boundary_traction_fixture_and_recovery(monkeypatch, tmp_path):
    pytest.importorskip("solidspy")
    from test_mystran_element_acceptance import pure_shear_case
    case, gamma, tau = pure_shear_case()
    reference = fake_element_execution(monkeypatch, case)
    np.testing.assert_allclose(reference.element_strain, np.tile([0, 0, gamma], (2, 1)), atol=1e-14)
    np.testing.assert_allclose(reference.element_stress_pa, np.tile([0, 0, tau], (2, 1)), atol=1e-6)
    checked = native.check_mystran(case, tmp_path, executable=sys.executable, include_elements=True)
    assert checked.report["passed"], checked.report


def test_malformed_elements_cannot_leave_a_passing_report(monkeypatch, tmp_path, model):
    case, reference = model
    from test_mystran_native import fake_execution
    fake_execution(monkeypatch, case)  # Deliberately supplies no element tables.
    with pytest.raises(native.NativeCheckError) as failure:
        native.check_mystran(case, tmp_path, executable=sys.executable, include_elements=True)
    report = json.loads((failure.value.directory/"native-check.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed" and not report["passed"]
    assert "review_run_directory" not in report


def test_print_rounding_bounds_follow_format_and_engineering_tensor_rotation():
    from anvil.mystran_elements import printed_roundoff
    np.testing.assert_allclose(printed_roundoff([0, 1.234567e-4, -9.999999e-5, 1e-4], 6),
                               [0, 5e-11, 5e-12, 5e-11], rtol=1e-14, atol=0)
    np.testing.assert_allclose(printed_roundoff([1.23456e-4], 5), [5e-10])
    # Engineering strain transformation has 2*c*s in the gamma row.
    c, s = .6, .8
    transform = np.column_stack([to_global(v, c, s, engineering_strain=True) for v in np.eye(3)])
    bound = np.array([2e-9, 3e-9, 5e-9])
    for a in (-1, 1):
        for b in (-1, 1):
            for d in (-1, 1):
                assert np.all(np.abs(transform @ (bound*[a, b, d])) <= np.abs(transform) @ bound + 1e-23)


def test_fine_cantilever_kinematics_accounts_for_print_rounding_but_rejects_bad_motion(tmp_path):
    pytest.importorskip('solidspy')
    case = rectangular_case(nx=96, ny=24)
    reference = solve_case(case)
    u, r = arrays(reference)
    path = tmp_path/'fine.F06'
    path.write_text(f06_text(u, r).replace('* * * END OF JOB * * *', '') + element_text(case, reference), encoding='ascii')
    nodal = native.read_nodal_f06(path, len(case.nodes))
    fields = read_element_f06(path, len(case.triangles))
    rounding = {}
    result, checks = recover_element_result(case, nodal, fields, rounding_diagnostics=rounding)
    assert rounding['kinematic_raw_relative'] > ELEMENT_TOLERANCE
    assert rounding['kinematic_print_bound_relative'] >= rounding['kinematic_raw_relative']
    assert checks['kinematic_excess_relative'] <= ELEMENT_TOLERANCE
    assert all(value <= ELEMENT_TOLERANCE for value in checks.values()), checks
    # Native fields survive without reconstruction, smoothing or replacement.
    assert result.element_stress_pa != []
    nodal['displacement_6dof'][-1][0] += 1e-6
    _, bad = recover_element_result(case, nodal, fields)
    assert bad['kinematic_excess_relative'] > ELEMENT_TOLERANCE
