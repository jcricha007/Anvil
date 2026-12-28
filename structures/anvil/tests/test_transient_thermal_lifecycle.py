import json
import os
from pathlib import Path
from threading import Event
import shutil
import pytest
from anvil.cli import main
from anvil.models import CaseError
from anvil.mystran_native import NativeCheckError
from anvil.transient_thermal import TransientThermalCase
from anvil.transient_thermal_native import (
    solve_transient_thermal,
    transient_input_files,
)
from anvil.transient_thermal_archives import read_transient_run
from anvil.transient_thermal_studies import (
    TransientThermalStudy,
    run_timestep_study,
    read_timestep_study,
)
from test_transient_thermal_archives import unpack


def test_headless_cli_schema_input_replay_and_export(tmp_path, capsys):
    root, path = unpack(tmp_path)
    for kind in ("transient-thermal", "transient-bar", "thermal-timestep-study"):
        assert main(["schema", kind]) == 0
        assert "$defs" in json.loads(capsys.readouterr().out)
    assert main(["inspect-transient-run", str(path)]) == 0
    capsys.readouterr()
    assert main(["inspect-thermal-timestep-study", str(root)]) == 0
    capsys.readouterr()
    assert (
        main(["export-transient-csv", str(path), "--output", str(tmp_path / "out.csv")])
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            [
                "export-transient-input",
                str(path / "request.json"),
                "--output",
                str(tmp_path / "inputs"),
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)["directory"]
    with pytest.raises(CaseError):
        read_transient_run(output)


def test_native_workspace_staging_preserves_exact_input_and_outputs(
    tmp_path, monkeypatch
):
    import anvil.transient_thermal_native as native

    root, source = unpack(tmp_path)
    case = TransientThermalCase.model_validate_json(
        (source / "request.json").read_bytes()
    )
    monkeypatch.setenv("ANVIL_ELMER_WORK_ROOT", str(tmp_path / "execution-root"))
    from anvil.native_workspace import native_workspace
    from functools import partial

    monkeypatch.setattr(
        native, "native_workspace", partial(native_workspace, short_path=True)
    )
    binary = Path(os.sys.executable)
    calls = []

    def execute(argv, cwd, timeout, stem, **kwargs):
        calls.append((argv[1], cwd))
        if stem == "version":
            (cwd / "version.stdout.log").write_bytes(
                (source / "native/version.stdout.log").read_bytes()
            )
        else:
            for name, text in transient_input_files(case).items():
                assert (cwd / name).read_bytes() == text.encode("ascii")
            kwargs["on_start"]()
            for p in (source / "native").rglob("*"):
                if p.is_file() and p.relative_to(
                    source / "native"
                ).as_posix() not in transient_input_files(case):
                    dest = cwd / p.relative_to(source / "native")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, dest)

    monkeypatch.setattr(native.native, "_execute", execute)
    path = solve_transient_thermal(case, tmp_path / "retained", executable=binary)
    assert read_transient_run(path)["result"]["passed"]
    assert calls[0][0] == "--version" and calls[1][0] == "case.sif"
    assert str(calls[0][1]).startswith(str(tmp_path / "execution-root"))


def test_failure_and_cancellation_do_not_promote_partial_evidence(
    tmp_path, monkeypatch
):
    import anvil.transient_thermal_native as native

    _, source = unpack(tmp_path)
    case = TransientThermalCase.model_validate_json(
        (source / "request.json").read_bytes()
    )
    cancel = Event()
    cancel.set()

    def fail(*args, **kwargs):
        raise ValueError("cancelled before native solve")

    monkeypatch.setattr(native.native, "_execute", fail)
    with pytest.raises(NativeCheckError):
        solve_transient_thermal(
            case, tmp_path / "runs", executable=os.sys.executable, cancel_event=cancel
        )
    folder = next((tmp_path / "runs").iterdir())
    report = json.loads((folder / "run.json").read_bytes())
    assert (
        report["status"] == "cancelled"
        and not report["passed"]
        and not report["native_solver_completed"]
    )
    with pytest.raises(CaseError):
        read_transient_run(folder)


def test_study_cancellation_retains_incomplete_evidence(tmp_path):
    cancel = Event()
    cancel.set()
    with pytest.raises(NativeCheckError):
        run_timestep_study(TransientThermalStudy(), tmp_path, cancel_event=cancel)
    folder = next(tmp_path.iterdir())
    assert json.loads((folder / "run.json").read_bytes())["status"] == "cancelled"
    with pytest.raises(CaseError):
        read_timestep_study(folder)


def test_native_acceptance_when_explicitly_enabled(tmp_path):
    if os.environ.get("ANVIL_GMSH_TEST") != "1" or not os.environ.get(
        "ANVIL_ELMER_EXECUTABLE"
    ):
        pytest.skip(
            "Set ANVIL_GMSH_TEST=1 and ANVIL_ELMER_EXECUTABLE for fresh transient qualification"
        )
    from anvil.transient_thermal_acceptance import transient_acceptance

    _, r = transient_acceptance(
        tmp_path, executable=os.environ["ANVIL_ELMER_EXECUTABLE"]
    )
    assert r["passed"], r
    assert len(r["benchmarks"]) == 10 and r["temporal_error_reduction"]
