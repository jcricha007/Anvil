from functools import partial
import json
import os
import shutil
from threading import Event
import pytest
from test_forced_dynamics_archives import unpack
from anvil.forced_dynamics import ForcedDynamicsRequest
from anvil.forced_dynamics_native import solve_forced_dynamics
from anvil.forced_dynamics_archives import read_forced_run
from anvil.mystran_native import NativeCheckError
from anvil.cli import main


def test_cli_replay_schema_export(tmp_path, capsys):
    root, p = unpack(tmp_path)
    assert main(["schema", "forced-response"]) == 0
    assert (
        json.loads(capsys.readouterr().out)["properties"]["kind"]["const"]
        == "forced_dynamics"
    )
    assert main(["inspect-forced-response", str(p)]) == 0
    capsys.readouterr()
    assert main(["inspect-forced-mode-study", str(root)]) == 0
    capsys.readouterr()
    assert (
        main(
            [
                "export-forced-input",
                str(p / "request.json"),
                "--output",
                str(tmp_path / "inputs"),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(["export-forced-csv", str(p), "--output", str(tmp_path / "history.csv")])
        == 0
    )
    assert (tmp_path / "history.csv").is_file()


def test_native_short_workspace_preserves_basis_and_outputs(tmp_path, monkeypatch):
    import anvil.forced_dynamics_native as native
    from anvil.native_workspace import native_workspace

    _, fixture = unpack(tmp_path)
    r = ForcedDynamicsRequest.model_validate_json(
        (fixture / "request.json").read_bytes()
    )
    binary = tmp_path / "ccx"
    binary.write_bytes(b"fixture executable identity")
    monkeypatch.setattr(native, "calculix_executable", lambda value: binary)
    monkeypatch.setattr(
        native, "native_workspace", partial(native_workspace, short_path=True)
    )
    monkeypatch.setenv("ANVIL_CALCULIX_WORK_ROOT", str(tmp_path / "short"))
    stages = iter(["native", "matrices", "dynamic"])
    seen = []
    active = None

    def execute(command, work, timeout, label, **kw):
        nonlocal active
        if label == "version":
            active = next(stages)
        source = fixture / active
        seen.append(work)
        if label == "solve":
            if active == "dynamic":
                assert (work / "model.eig").read_bytes() == (
                    fixture / "native/model.eig"
                ).read_bytes()
            kw["on_start"]()
            for file in source.iterdir():
                if file.is_file():
                    shutil.copyfile(file, work / file.name)
        else:
            shutil.copyfile(source / "version.stdout.log", work / "version.stdout.log")
            (work / "version.stderr.log").write_text("")

    monkeypatch.setattr(native, "_execute", execute)
    p = solve_forced_dynamics(
        r, tmp_path / "long output path" / "nested with spaces", executable=binary
    )
    assert read_forced_run(p)["result"]["passed"]
    assert all(not w.exists() for w in seen)
    assert (
        read_forced_run(p)["report"]["dynamic_execution"]["native_work_policy"]
        == "isolated_short_path"
    )


def test_cancellation_is_not_complete(tmp_path, monkeypatch):
    import anvil.forced_dynamics_native as native

    _, fixture = unpack(tmp_path)
    r = ForcedDynamicsRequest.model_validate_json(
        (fixture / "request.json").read_bytes()
    )
    binary = tmp_path / "ccx"
    binary.write_bytes(b"executable")
    monkeypatch.setattr(native, "calculix_executable", lambda value: binary)
    cancel = Event()
    cancel.set()
    with pytest.raises(NativeCheckError) as exc:
        solve_forced_dynamics(r, tmp_path / "cancelled", cancel_event=cancel)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert report["status"] == "cancelled" and not report["passed"]
    with pytest.raises(ValueError):
        read_forced_run(exc.value.directory)


def test_native_forced_acceptance(tmp_path):
    if os.environ.get("ANVIL_FORCED_TEST") != "1" or not os.environ.get(
        "ANVIL_CALCULIX_EXECUTABLE"
    ):
        pytest.skip(
            "Set ANVIL_FORCED_TEST=1 and ANVIL_CALCULIX_EXECUTABLE for fresh forced-response acceptance"
        )
    from anvil.forced_dynamics_acceptance import forced_dynamics_acceptance

    _, report = forced_dynamics_acceptance(
        tmp_path,
        executable=os.environ["ANVIL_CALCULIX_EXECUTABLE"],
        require_native=True,
    )
    assert report["passed"] and len(report["benchmarks"]) == 8
