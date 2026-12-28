"""Strict source-format fixtures and process faults; not native solver acceptance."""

import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
import pytest

from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.models import CaseError, SolveError
from anvil import mystran_native as native
from anvil.service import solve_case


def punch_text(u, r, *, reverse=False):
    """Synthetic fixture using upstream 19.0.0 formats 9003/9006/9011/9902/9903."""
    rows, sequence = [], 0
    def append(text):
        nonlocal sequence
        sequence += 1
        rows.append(text.ljust(72) + f"{sequence:8d}")
    for name, values in (("DISPLACEMENT OUTPUT", u), ("SPCF OUTPUT", r)):
        append("$TITLE   = ANVIL source-format test fixture")
        append("$" + name)
        append("$REAL OUTPUT")
        append(f"$SUBCASE ID = {1:11d}")
        indices = list(range(len(values)))
        if reverse:
            indices.reverse()
        for i in indices:
            append(f"{i+1:10d}" + " "*7 + "G" + "".join(f"{v:18.6E}" for v in values[i][:3]))
            append("-CONT-" + " "*12 + "".join(f"{v:18.6E}" for v in values[i][3:]))
    return "\n".join(rows) + "\n"


def f06_text(u, r):
    """Synthetic 19.0.0 printed report, including suppressed zero SPC rows."""
    rows = []
    for title, values in (("D I S P L A C E M E N T S", u), ("S P C   F O R C E S", r)):
        rows.extend([" OUTPUT FOR SUBCASE        1", " " + title,
                     " (in global coordinate system at each grid)",
                     "           GRID     COORD      T1            T2            T3            R1            R2            R3",
                     "                     SYS"])
        for i, vector in enumerate(values):
            if title.startswith("S P C") and not np.any(vector):
                continue
            rows.append(" "*7 + f"{i+1:8d} {0:8d}" + "".join(f"{v:14.6E}" if v else "  0.0         " for v in vector))
        rows.append("                         ------------- -------------")
    return "\n".join(rows) + "\n* * * END OF JOB * * *\n"


def arrays(result):
    u, r = np.zeros((len(result.displacement_m), 6)), np.zeros((len(result.reaction_n), 6))
    u[:, :2], r[:, :2] = result.displacement_m, result.reaction_n
    return u, r


@pytest.fixture
def case():
    return rectangular_case(nx=2, ny=1, mode="tension", force_n=1000)


def test_pch_reader_maps_reordered_grids_and_ignores_sequence_fields(tmp_path):
    u = np.arange(24).reshape(4, 6)*1e-6
    r = -np.arange(24).reshape(4, 6)*12.5
    path = tmp_path/"result.PCH"
    text = punch_text(u, r, reverse=True)
    text += "$TITLE   = Other output\n$ELEMENT STRESSES\nnot a nodal row\n"
    path.write_text(text, encoding="ascii")
    parsed = native.read_nodal_punch(path, 4)
    np.testing.assert_allclose(parsed["displacement_6dof"], u, rtol=1e-6)
    np.testing.assert_array_equal(parsed["spc_force_6dof"], r)


@pytest.mark.parametrize("corruption", ["missing_section", "wrong_subcase", "duplicate_section", "missing_grid",
    "duplicate_grid", "unknown_grid", "scalar", "nonfinite", "truncated", "no_real", "complex", "bad_sequence"])
def test_pch_rejects_unsupported_or_incomplete_output(tmp_path, corruption):
    text = punch_text(np.zeros((3, 6)), np.zeros((3, 6)))
    rows = text.splitlines()
    if corruption == "missing_section":
        text = "\n".join(rows[:10])
    elif corruption == "wrong_subcase":
        text = text.replace("$SUBCASE ID =           1", "$SUBCASE ID =           2")
    elif corruption == "duplicate_section":
        text += text
    elif corruption == "missing_grid":
        del rows[4:6]
        text = "\n".join(rows)
    elif corruption in {"duplicate_grid", "unknown_grid"}:
        rows[6] = f"{1 if corruption == 'duplicate_grid' else 99:10d}" + rows[6][10:]
        text = "\n".join(rows)
    elif corruption == "scalar":
        rows[4] = rows[4][:17] + "S" + rows[4][18:]
        text = "\n".join(rows)
    elif corruption == "nonfinite":
        rows[4] = rows[4][:18] + "NaN".rjust(18) + rows[4][36:]
        text = "\n".join(rows)
    elif corruption == "truncated":
        text = "\n".join(rows[:-1])
    elif corruption == "no_real":
        text = text.replace("$REAL OUTPUT", "$MISSING REAL")
    elif corruption == "complex":
        text = text.replace("$REAL OUTPUT", "$COMPLEX OUTPUT")
    else:
        rows[4] = rows[4][:72] + " BAD SEQ"
        text = "\n".join(rows)
    path = tmp_path/"bad.pch"
    path.write_text(text, encoding="ascii")
    with pytest.raises(SolveError):
        native.read_nodal_punch(path, 3)


def fake_execution(monkeypatch, case, *, mode="ok", u_multiplier=1):
    """Mock native execution only; never present this as a real MYSTRAN solve."""
    pytest.importorskip("solidspy")
    result = solve_case(case)
    u, r = arrays(result)
    u *= u_multiplier
    def execute(argv, cwd, timeout_s, label, *, on_start=None):
        (cwd/f"{label}.stderr.log").write_text("", encoding="ascii")
        (cwd/f"{label}.stdout.log").write_text("MYSTRAN Version " + ("18.0.0" if mode == "version" else "19.0.0"), encoding="ascii")
        if label == "version":
            return
        if mode == "launch":
            raise OSError("Cannot launch executable")
        if on_start is not None:
            on_start()
        if mode == "exit":
            raise SolveError("MYSTRAN solve exited with status 4.")
        (cwd/"model.F06").write_text("not completed" if mode == "incomplete" else
                                   f06_text(u, r) + ("\n*ERROR 1000: failed" if mode == "fatal" else ""), encoding="ascii")
        if mode != "no_pch":
            (cwd/"model.PCH").write_text(punch_text(u*1.2 if mode == "punch_disagreement" else u, r), encoding="ascii")
    monkeypatch.setattr(native, "_execute", execute)
    return result


def test_mocked_check_retains_provenance_and_complete_metrics(monkeypatch, tmp_path, case):
    fake_execution(monkeypatch, case)
    checked = native.check_mystran(case, tmp_path, executable=sys.executable)
    report = checked.report
    assert report["status"] == "nodal_check_passed" and report["passed"]
    assert report["scope"] == "nodal_displacement_and_spc_force_only"
    assert all(v <= native.CHECK_TOLERANCE for v in report["checks"].values())
    assert (checked.directory/"native-nodal.json").is_file()
    assert not (checked.directory/"result.json").exists()
    for name, digest in report["files"].items():
        assert hashlib.sha256((checked.directory/name).read_bytes()).hexdigest() == digest
    assert len(list((checked.directory/"inputs").glob("*/manifest.json"))) == 1
    assert json.loads((checked.directory/"native-check.json").read_text(encoding="utf-8")) == report


@pytest.mark.parametrize("mode", ["version", "incomplete", "fatal", "exit", "launch", "punch_disagreement"])
def test_mocked_failed_native_runs_keep_diagnostics(monkeypatch, tmp_path, case, mode):
    fake_execution(monkeypatch, case, mode=mode)
    with pytest.raises(native.NativeCheckError) as failure:
        native.check_mystran(case, tmp_path, executable=sys.executable)
    report = json.loads((failure.value.directory/"native-check.json").read_text(encoding="utf-8"))
    assert not report["passed"] and report["status"] == "failed"
    assert report["error"] and (failure.value.directory/"native/version.stdout.log").exists()
    assert not (failure.value.directory/"native-nodal.json").exists()
    assert report["native_solver_executed"] == (mode not in {"version", "launch"})
    assert not report["native_solver_completed"]


def test_comparison_failure_is_not_a_successful_cli_exit(monkeypatch, tmp_path, case, capsys):
    fake_execution(monkeypatch, case, u_multiplier=1.2)
    source = tmp_path/"case.json"
    source.write_text(case.model_dump_json(), encoding="utf-8")
    code = main(["check-mystran", str(source), "--executable", sys.executable, "--output", str(tmp_path/"runs")])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2 and not payload["passed"] and payload["status"] == "comparison_failed"
    assert payload["checks"]["displacement_relative"] > .19


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 3601])
def test_invalid_timeout_does_not_create_or_launch(monkeypatch, tmp_path, case, timeout):
    def forbidden(*a, **k):
        raise AssertionError("Must not launch")
    monkeypatch.setattr(native, "_execute", forbidden)
    with pytest.raises(CaseError, match="timeout"):
        native.check_mystran(case, tmp_path, timeout_s=timeout)
    assert not list(tmp_path.iterdir())


def test_missing_binary_zero_load_and_stale_project_are_rejected(monkeypatch, tmp_path, case):
    monkeypatch.delenv("ANVIL_MYSTRAN_EXECUTABLE", raising=False)
    with pytest.raises(CaseError, match="Select MYSTRAN"):
        native.check_mystran(case, tmp_path)
    zero = rectangular_case(nx=1, ny=1, force_n=0)
    with pytest.raises(CaseError, match="nonzero"):
        native.check_mystran(zero, tmp_path, executable=sys.executable)
    pytest.importorskip("solidspy")
    from anvil.regions import read_mesh_project
    project = read_mesh_project(Path(__file__).resolve().parents[1]/"examples/tension-mesh-project.json")
    with pytest.raises(CaseError, match="do not match"):
        native.check_mystran(case, tmp_path, executable=sys.executable, mesh_project=project)
    assert not list(tmp_path.iterdir())


def test_process_is_noninteractive_and_isolates_ini_and_logs(monkeypatch, tmp_path):
    monkeypatch.setenv("MYSTRAN_directory", "do not inherit")
    code = "import os,sys; print(os.environ['MYSTRAN_directory']); print(repr(sys.stdin.read())); print('err',file=sys.stderr)"
    native._execute([sys.executable, "-c", code], tmp_path, 10, "probe")
    assert (tmp_path/"probe.stdout.log").read_text().splitlines() == [str(tmp_path), "''"]
    assert (tmp_path/"probe.stderr.log").read_text().strip() == "err"


def test_process_nonzero_exit_and_timeout_are_failures(tmp_path):
    with pytest.raises(SolveError, match="status 7"):
        native._execute([sys.executable, "-c", "raise SystemExit(7)"], tmp_path, 10, "exit")
    started = time.monotonic()
    with pytest.raises(SolveError, match="timed out"):
        native._execute([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, .1, "timeout")
    assert time.monotonic() - started < 5


def test_process_output_limit_is_enforced(monkeypatch, tmp_path):
    monkeypatch.setattr(native, "MAX_FILE_BYTES", 1024)
    with pytest.raises(SolveError, match="size limit"):
        native._execute([sys.executable, "-c", "print('x'*2048)"], tmp_path, 10, "large")


def test_project_cli_uses_compiled_case(monkeypatch, tmp_path, capsys):
    from anvil.regions import read_mesh_project, build_region_case
    source = Path(__file__).resolve().parents[1]/"examples/tension-mesh-project.json"
    case = build_region_case(read_mesh_project(source))
    fake_execution(monkeypatch, case)
    assert main(["check-mystran-project", str(source), "--executable", sys.executable, "--output", str(tmp_path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"]
    assert len(list(Path(payload["check_directory"]).glob("inputs/*/mesh-project.json"))) == 1


def test_f06_and_native_check_accept_deleted_punch(monkeypatch, tmp_path, case):
    result = fake_execution(monkeypatch, case, mode="no_pch")
    checked = native.check_mystran(case, tmp_path, executable=sys.executable)
    assert checked.report["passed"] and checked.report["nodal_source"] == "F06"
    assert not (checked.directory/"native/model.PCH").exists()
    data = native.read_nodal_f06(checked.directory/"native/model.F06", len(case.nodes))
    np.testing.assert_allclose(np.asarray(data["displacement_6dof"])[:, :2], result.displacement_m, rtol=1e-6, atol=1e-15)


@pytest.mark.parametrize("corruption", ["missing_grid", "duplicate_grid", "unknown_grid", "bad_frame",
                                      "nonfinite", "incomplete", "wrong_subcase", "duplicate_table"])
def test_f06_rejects_bad_nodal_output(tmp_path, corruption):
    u, r = np.zeros((3, 6)), np.zeros((3, 6))
    r[0, 0] = -100
    text = f06_text(u, r)
    rows = text.splitlines()
    index = next(i for i, line in enumerate(rows) if len(line) == 108 and line[7:15].strip() == "2")
    if corruption == "missing_grid":
        del rows[index]
    elif corruption == "duplicate_grid":
        rows[index] = rows[index][:7] + f"{1:8d}" + rows[index][15:]
    elif corruption == "unknown_grid":
        rows[index] = rows[index][:7] + f"{99:8d}" + rows[index][15:]
    elif corruption == "bad_frame":
        rows[index] = rows[index][:16] + f"{3:8d}" + rows[index][24:]
    elif corruption == "nonfinite":
        rows[index] = rows[index][:24] + "NaN".rjust(14) + rows[index][38:]
    elif corruption == "incomplete":
        rows = rows[:-1]
    elif corruption == "wrong_subcase":
        rows = [row.replace("SUBCASE        1", "SUBCASE        2") for row in rows]
    else:
        rows += rows
    path = tmp_path/"bad.F06"
    path.write_text("\n".join(rows), encoding="ascii")
    with pytest.raises(SolveError):
        native.read_nodal_f06(path, 3)
