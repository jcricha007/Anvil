import json
from pathlib import Path
import zipfile
import numpy as np
import pytest
from anvil.engineering_runs import seal_run
from anvil.nonlinear_study_archives import seal_study
from anvil.forced_dynamics_archives import (
    read_forced_run,
    export_forced_csv,
    export_forced_vtu,
)
from anvil.forced_dynamics_studies import (
    read_forced_mode_study,
    export_forced_mode_csv,
    ForcedModeStudy,
)
from anvil.io import case_digest


def unpack(tmp_path):
    root = tmp_path / "study"
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/forced_dynamics_native/compact-study.zip"
    ) as z:
        z.extractall(root)
    report = json.loads((root / "run.json").read_bytes())
    return root, root / report["records"][0]


def reseal(path):
    report = json.loads((path / "run.json").read_bytes())
    seal_run(path, report)


def test_recorded_response_and_study_replay_exports(tmp_path):
    root, path = unpack(tmp_path)
    r = read_forced_run(path)
    s = read_forced_mode_study(root)
    assert r["result"]["passed"] and len(r["result"]["frames"]) == 8
    assert len(s["result"]["rows"]) == 3
    assert r["result"]["frames"][-1]["time_s"] == pytest.approx(0.0002)
    export_forced_csv(path, tmp_path / "response.csv", expected_report=r["report"])
    export_forced_mode_csv(root, tmp_path / "study.csv", expected_report=s["report"])
    assert "reference_damping_loss_j" in (tmp_path / "response.csv").read_text()
    assert "stress_relative_limit,criteria_met" in (tmp_path / "study.csv").read_text()
    with pytest.raises(ValueError):
        export_forced_csv(path, path / "unsafe.csv")
    with pytest.raises(ValueError):
        export_forced_csv(path, tmp_path / "response.csv")


@pytest.mark.parametrize(
    "mutation",
    [
        "inventory",
        "missing",
        "linked",
        "input",
        "version",
        "completion",
        "basis",
        "dat_time",
        "dat_order",
        "frd_time",
        "frd_field",
        "stress",
        "result",
        "checks",
        "status",
        "identity",
    ],
)
def test_replay_rejects_corrupt_native_evidence(tmp_path, mutation):
    _, p = unpack(tmp_path)
    if mutation == "inventory":
        (p / "extra.txt").write_text("extra")
        return _reject(p)
    if mutation == "missing":
        (p / "dynamic/model.dat").unlink()
        return _reject(p)
    if mutation == "linked":
        source = p / "dynamic/model.dat"
        payload = source.read_bytes()
        source.unlink()
        target = tmp_path / "outside.dat"
        target.write_bytes(payload)
        try:
            source.symlink_to(target)
        except OSError:
            pytest.skip("Symlink permission unavailable")
        return _reject(p)
    targets = {
        "input": "dynamic/model.inp",
        "version": "native/version.stdout.log",
        "completion": "dynamic/solve.stdout.log",
        "basis": "dynamic/model.eig",
        "dat_time": "dynamic/model.dat",
        "dat_order": "dynamic/model.dat",
        "frd_time": "dynamic/model.frd",
        "frd_field": "dynamic/model.frd",
        "stress": "dynamic/model.dat",
        "result": "result.json",
    }
    if mutation in targets:
        target = p / targets[mutation]
        if mutation == "basis":
            target.write_bytes(target.read_bytes() + b"changed")
        elif mutation == "result":
            d = json.loads(target.read_text())
            d["frames"][0]["kinetic_energy_j"] += 1
            target.write_text(json.dumps(d))
        else:
            text = target.read_text()
            if mutation == "input":
                text = text.replace("*MODAL DAMPING", "*MODAL DAMPING, RAYLEIGH")
            elif mutation == "version":
                text = text.replace("2.23", "2.22")
            elif mutation == "completion":
                text = text.replace("Job finished", "Incomplete")
            elif mutation == "dat_time":
                text = text.replace("0.2500000E-04", "0.7500000E-04", 1)
            elif mutation == "dat_order":
                text = text.replace("displacements (vx,vy,vz)", "removed (vx,vy,vz)", 1)
            elif mutation == "frd_time":
                text = text.replace("2.50000E-05", "7.50000E-05", 1)
            elif mutation == "frd_field":
                text = text.replace(" VELO ", " DISP ", 1)
            elif mutation == "stress":
                lines = text.splitlines()
                start = next(
                    i for i, s in enumerate(lines) if s.strip().startswith("stresses (")
                )
                line = next(
                    i
                    for i in range(start + 1, len(lines))
                    if len(lines[i].split()) == 8
                )
                values = lines[line].split()
                values[2] = "1.000000E+12"
                lines[line] = " ".join(values)
                text = "\n".join(lines) + "\n"
            target.write_text(text)
        reseal(p)
    else:
        target = p / "run.json"
        d = json.loads(target.read_text())
        if mutation == "checks":
            d["frame_checks"][0]["stress_relative"] = 1
        elif mutation == "status":
            d["status"] = "cancelled"
        else:
            d["executable_sha256"] = "invalid"
        target.write_text(json.dumps(d))
    _reject(p)


def _reject(path):
    with pytest.raises((ValueError, RuntimeError)):
        read_forced_run(path)


@pytest.mark.parametrize(
    "mutation",
    ["order", "repeat", "mixed_solver", "request", "comparison", "hidden_child"],
)
def test_study_rejects_substitution(tmp_path, mutation):
    root, _ = unpack(tmp_path)
    report = json.loads((root / "run.json").read_text())
    if mutation == "order":
        report["records"].reverse()
    elif mutation == "repeat":
        report["records"][1] = report["records"][0]
    elif mutation == "mixed_solver":
        p = root / report["records"][1] / "run.json"
        d = json.loads(p.read_text())
        d["executable_sha256"] = "a" * 64
        p.write_text(json.dumps(d))
    elif mutation == "request":
        p = root / "request.json"
        d = json.loads(p.read_text())
        d["response"]["dt_s"] *= 2
        p.write_text(json.dumps(d))
        report["request_sha256"] = case_digest(ForcedModeStudy.model_validate(d))
    elif mutation == "comparison":
        report["results"]["changes"][0]["stress_relative"] += 0.01
    else:
        (root / "solves" / "ignored").mkdir()
    seal_study(root, report)
    with pytest.raises((ValueError, RuntimeError)):
        read_forced_mode_study(root)


def test_complete_unmet_study_and_stale_snapshot(tmp_path):
    root, path = unpack(tmp_path)
    loaded = read_forced_run(path)
    p = root / "request.json"
    d = json.loads(p.read_text())
    d["displacement_relative_limit"] = 1e-12
    d["stress_relative_limit"] = 1e-12
    p.write_text(json.dumps(d))
    report = json.loads((root / "run.json").read_text())
    report["request_sha256"] = case_digest(ForcedModeStudy.model_validate(d))
    report["status"] = "criteria_not_met"
    report["passed"] = False
    report["results"]["criteria_met"] = False
    seal_study(root, report)
    assert not read_forced_mode_study(root)["result"]["criteria_met"]
    export_forced_mode_csv(root, tmp_path / "unmet.csv")
    report = json.loads((path / "run.json").read_text())
    report["application_version"] = "changed"
    (path / "run.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="changed since review"):
        export_forced_csv(
            path, tmp_path / "stale.csv", expected_report=loaded["report"]
        )


def test_selected_time_vtu(tmp_path):
    pytest.importorskip("pyvista")
    import pyvista as pv

    _, path = unpack(tmp_path)
    data = read_forced_run(path)
    out = export_forced_vtu(path, tmp_path / "step.vtu", 2)
    grid = pv.read(out)
    assert grid.field_data["physical_time_s"][0] == pytest.approx(
        data["result"]["frames"][1]["time_s"]
    )
    np.testing.assert_allclose(
        grid["velocity_m_s"], data["result"]["frames"][1]["velocity_m_s"]
    )
    assert grid.cell_data["native_ip_stress_pa_xx_yy_zz_xy_yz_zx"].shape[1] == 24
    with pytest.raises(ValueError):
        export_forced_vtu(path, tmp_path / "bad.vtu", True)


def test_force_quadrature_roundoff_and_command_binding(tmp_path):
    from anvil.forced_dynamics_archives import same_forced_deck

    _, p = unpack(tmp_path)
    raw = (p / "dynamic/model.inp").read_bytes()
    marker = b"*CLOAD, AMPLITUDE=HISTORY\n"
    head, _, tail = raw.partition(marker)
    loads, _, end = tail.partition(b"*NODE FILE")
    lines = loads.splitlines()
    values = lines[0].split(b",")
    values[2] = b"4.857225732735e-17"
    lines[0] = b",".join(values)
    changed = head + marker + b"\n".join(lines) + b"\n*NODE FILE" + end
    assert same_forced_deck(changed, raw, "dynamic")
    assert not same_forced_deck(changed, raw, "native")
    assert not same_forced_deck(
        changed.replace(b"4.857225732735e-17", b"1e-7"), raw, "dynamic"
    )
    assert not same_forced_deck(
        changed.replace(b"*MODAL DAMPING", b"*MODAL DAMPING, RAYLEIGH"), raw, "dynamic"
    )
    assert not same_forced_deck(
        head + marker + b"\n".join(lines[::-1]) + b"\n*NODE FILE" + end, raw, "dynamic"
    )
    assert not same_forced_deck(
        head + marker + loads + b"999999,3,0\n*NODE FILE" + end, raw, "dynamic"
    )


def test_stress_subtraction_replay_uses_verified_operand_scale(tmp_path):
    from copy import deepcopy
    from anvil.forced_dynamics_archives import same_forced_result

    _, p = unpack(tmp_path)
    loaded = read_forced_run(p)
    result, case = loaded["result"], loaded["case"]
    stored = deepcopy(result)
    stored["frames"][5]["maximum_stress_difference_pa"] += 6.5e-10
    assert same_forced_result(stored, result, case)
    stored["frames"][5]["maximum_stress_difference_pa"] += 1e-3
    assert not same_forced_result(stored, result, case)
    stored = deepcopy(result)
    stored["frames"][5]["ip_stress_pa"][0][0][0] += 1
    assert not same_forced_result(stored, result, case)
