"""Protocol mathematics, lifecycle/supervisor checks; no native coupling claim."""

import json, sys, copy, runpy, types
from pathlib import Path
import numpy as np
import pytest
from anvil.coupling import (
    CouplingReference,
    expected_reference,
    coupling_configuration,
    validate_coupling_result,
    _paired,
    run_coupling_reference,
    read_coupling_run,
)
from anvil.models import CaseError, SolveError


def reference_outputs(c):
    u, f = expected_reference(c)
    vertices = np.array([[0.0, 0, 0], [0, 1, 0], [0, 0, 1]])
    values = []
    for name in ["Loading", "Compliance"]:
        order = [0, 1, 2] if name == "Loading" else [2, 1, 0]
        values.append(
            {
                "participant": name,
                "core_version": "3.4.0",
                "bindings_version": "3.4.0",
                "finalized": True,
                "vertices_m": vertices[order].tolist(),
                "checkpoints": c.windows,
                "rollbacks": c.windows,
                "history": [
                    {
                        "time_s": i * c.time_window_s,
                        "displacement_m": u[order].tolist(),
                        "force_n": f[order].tolist(),
                    }
                    for i in range(1, c.windows + 1)
                ],
            }
        )
    return values


def test_reference_math_and_implicit_configuration():
    c = CouplingReference()
    u, f = expected_reference(c)
    np.testing.assert_allclose(u[:, 0], [0.01, 0.0125, 0.015] * np.array([2 / 7] * 3))
    np.testing.assert_allclose(f[:, 0], 1000 * u[:, 0])
    text = coupling_configuration(c)
    assert (
        "serial-implicit" in text
        and 'constraint="conservative"' in text
        and 'constraint="consistent"' in text
    )
    result = validate_coupling_result(c, *reference_outputs(c))
    assert result["passed"]
    assert result["scope"].endswith("reference_only")


@pytest.mark.parametrize(
    "mutation", ["force", "coordinates", "rollback", "time", "version", "finalize"]
)
def test_bad_or_incomplete_exchange_rejected(mutation):
    c = CouplingReference()
    loading, solid = reference_outputs(c)
    if mutation == "force":
        solid["history"][0]["force_n"][0][0] *= 1.1
    elif mutation == "coordinates":
        solid["vertices_m"][0][0] = 2.0
    elif mutation == "rollback":
        solid["rollbacks"] = 0
    elif mutation == "time":
        solid["history"][0]["time_s"] = 5.0
    elif mutation == "version":
        solid["core_version"] = "3.4.1"
    else:
        solid["finalized"] = False
    if mutation == "force":
        assert not validate_coupling_result(c, loading, solid)["passed"]
    else:
        with pytest.raises(CaseError):
            validate_coupling_result(c, loading, solid)


def test_supervisor_kills_peer_and_retains_logs(tmp_path):
    with pytest.raises(SolveError, match="exit codes"):
        _paired(
            [
                ("good", [sys.executable, "-c", "import time;time.sleep(10)"]),
                ("bad", [sys.executable, "-c", "raise SystemExit(7)"]),
            ],
            tmp_path,
            2,
        )
    assert (tmp_path / "bad.stderr.log").exists()


def test_supervisor_timeout_is_bounded(tmp_path):
    with pytest.raises(SolveError, match="timed out"):
        _paired(
            [("slow", [sys.executable, "-c", "import time;time.sleep(10)"])],
            tmp_path,
            0.15,
        )


@pytest.mark.parametrize("name", ["Loading", "Compliance"])
def test_worker_checkpoint_restore_and_finalization(tmp_path, monkeypatch, name):
    c = CouplingReference()
    (tmp_path / "request.json").write_text(c.model_dump_json())
    monkeypatch.chdir(tmp_path)
    import importlib.metadata, socket

    class Participant:
        instances = []

        def __init__(self, participant, config, rank, size):
            self.name = participant
            self.iteration = 0
            self.finalized = False
            self.writes = []
            self.instances.append(self)

        def set_mesh_vertices(self, mesh, vertices):
            self.vertices = vertices
            return np.array([10, 20, 30], dtype=np.int32)

        def requires_initial_data(self):
            return True

        def initialize(self):
            self.initialized = True

        def is_coupling_ongoing(self):
            return self.iteration < c.windows * 2

        def requires_writing_checkpoint(self):
            return self.iteration % 2 == 0

        def requires_reading_checkpoint(self):
            return self.iteration % 2 == 1

        def is_time_window_complete(self):
            return self.iteration % 2 == 0

        def get_max_time_step_size(self):
            return c.time_window_s

        def read_data(self, mesh, field, ids, dt):
            u, f = expected_reference(c)
            if self.name == "Compliance":
                u = u[::-1]
                f = f[::-1]
            return u if field == "Displacement" else f

        def write_data(self, mesh, field, ids, value):
            self.writes.append((field, np.array(value)))

        def advance(self, dt):
            self.iteration += 1

        def finalize(self):
            self.finalized = True

    fake = types.ModuleType("precice")
    fake.Participant = Participant
    fake.get_version_information = lambda: b"3.4.0;unit-test-spy"
    monkeypatch.setitem(sys.modules, "precice", fake)
    monkeypatch.setattr(importlib.metadata, "version", lambda package: "3.4.0")
    monkeypatch.setattr(socket, "if_nameindex", lambda: [(1, "lo")])
    from anvil import coupling

    worker = Path(coupling.__file__).with_name("coupling_participant.py")
    scope = runpy.run_path(str(worker))
    scope["main"](name)
    data = json.loads((tmp_path / (name + ".json")).read_text())
    assert data["finalized"]
    assert data["rollbacks"] == 3
    assert len(data["history"]) == 3
    assert data["checkpoints"] == 3
    assert Participant.instances[0].finalized
    assert len(Participant.instances[0].writes) == 7


def test_coupling_archive_reproduces_math_and_rejects_resealed_config(tmp_path):
    from anvil.engineering_runs import seal_run
    from anvil.io import case_digest
    from anvil.mystran_native import _hash
    from anvil import coupling

    c = CouplingReference()
    root = tmp_path / "reference"
    native = root / "native"
    native.mkdir(parents=True)
    loading, solid = reference_outputs(c)
    result = validate_coupling_result(c, loading, solid)
    for p, value in [
        ("request.json", c.model_dump()),
        ("native/request.json", c.model_dump()),
        ("result.json", result),
        ("native/Loading.json", loading),
        ("native/Compliance.json", solid),
    ]:
        (root / p).write_text(json.dumps(value), encoding="utf-8")
    (native / "precice-config.xml").write_text(
        coupling_configuration(c), encoding="utf-8"
    )
    (native / "participant.py").write_bytes(
        Path(coupling.__file__).with_name("coupling_participant.py").read_bytes()
    )
    report = {
        "schema_version": "1.0",
        "kind": "precice_reference_run",
        "core_version": "3.4.0",
        "bindings_version": "3.4.0",
        "native_participants_executed": True,
        "passed": True,
        "status": "protocol_checks_passed",
        "tolerance_relative": 2e-7,
        "request_sha256": case_digest(c),
        "worker_sha256": _hash(native / "participant.py"),
        "checks": result["checks"],
    }
    seal_run(root, report)
    assert read_coupling_run(root)["result"]["passed"]
    (native / "precice-config.xml").write_text(
        coupling_configuration(c).replace("serial-implicit", "serial-explicit")
    )
    seal_run(root, report)
    with pytest.raises(CaseError, match="configuration"):
        read_coupling_run(root)


def test_coupling_input_export_is_not_an_execution(tmp_path, capsys):
    from anvil.cli import main

    assert main(["export-coupling-reference", "--output", str(tmp_path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "export_only"
    assert (Path(data["directory"]) / "precice-config.xml").exists()


def test_acceptance_cli_forwards_custom_request(tmp_path, monkeypatch, capsys):
    from anvil.cli import main
    from anvil import coupling_cli
    request = CouplingReference(loading_stiffness_n_m=125, windows=4)
    path = tmp_path / "custom.json"
    path.write_text(request.model_dump_json())
    seen = {}

    def run(**kwargs):
        seen.update(kwargs)
        return tmp_path, {"passed": True}

    monkeypatch.setattr(coupling_cli, "run_coupling_reference", run)
    assert main(["acceptance-coupling", "--request", str(path)]) == 0
    assert seen["request"] == request
    assert json.loads(capsys.readouterr().out)["passed"]


def test_resealed_native_request_is_rejected(tmp_path, monkeypatch):
    # Reuse the complete archive fixture generated by the existing regression,
    # then restore its configuration and change only the executed input.
    from anvil.engineering_runs import seal_run
    test_coupling_archive_reproduces_math_and_rejects_resealed_config(tmp_path)
    root = tmp_path / "reference"
    (root / "native/precice-config.xml").write_text(coupling_configuration(CouplingReference()))
    (root / "native/request.json").write_text(CouplingReference(windows=4).model_dump_json())
    report = json.loads((root / "run.json").read_text())
    seal_run(root, report)
    with pytest.raises(CaseError, match="Native coupling request"):
        read_coupling_run(root)
