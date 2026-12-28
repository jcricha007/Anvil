"""Import limits and real child-process cancellation preserve failed-run evidence."""

import json, subprocess, sys, threading, time
from pathlib import Path
from types import SimpleNamespace
import pytest
from anvil import solid_meshing, mystran_native
from anvil.models import CaseError, SolveError
from anvil.solids import SolidGeometry


@pytest.mark.parametrize("quadratic", [False, True])
@pytest.mark.parametrize(
    "nodes,elements,passes",
    [(30001, 12001, True), (150000, 75000, True), (150001, 1, False), (10, 75001, False)],
)
def test_mesh_budget_before_expensive_postprocessing(
    quadratic, nodes, elements, passes
):
    element_type, width = (11, 10) if quadratic else (4, 4)
    mesh = SimpleNamespace(
        getElements=lambda dim: ([element_type], [], [range(elements * width)]),
        getNodes=lambda: (range(nodes), [], []),
    )
    gmsh = SimpleNamespace(model=SimpleNamespace(mesh=mesh))
    if passes:
        solid_meshing._check_mesh_budget(gmsh, quadratic=quadratic)
    else:
        with pytest.raises(CaseError, match="Increase mesh size"):
            solid_meshing._check_mesh_budget(gmsh, quadratic=quadratic)


def test_mesh_cancel_kills_and_joins_child_and_preserves_archive(tmp_path, monkeypatch):
    cancel = threading.Event()
    processes = []
    original = subprocess.Popen

    def cancel_after_output():
        # Synchronize with the child instead of assuming Python starts within
        # 300 ms on a busy Windows/Linux host. Still bound a failed startup.
        until = time.monotonic() + 10
        while time.monotonic() < until:
            logs = list(tmp_path.rglob("mesh.stdout.log"))
            if any("import started" in p.read_text(encoding="ascii") for p in logs):
                break
            time.sleep(0.01)
        cancel.set()

    timer = threading.Timer(0.01, cancel_after_output)

    def popen(*args, **kwargs):
        process = original(*args, **kwargs)
        processes.append(process)
        return process

    def execute(argv, cwd, timeout_s, label, **options):
        mystran_native._execute(
            [
                sys.executable,
                "-c",
                "import time; print('import started',flush=True); time.sleep(30)",
            ],
            cwd,
            timeout_s,
            label,
            on_start=timer.start,
            **options,
        )

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(solid_meshing, "_execute", execute)
    original_workspace = solid_meshing._mesh_workspace
    monkeypatch.setenv("ANVIL_GMSH_WORK_ROOT", str(tmp_path / "short"))
    monkeypatch.setattr(
        solid_meshing,
        "_mesh_workspace",
        lambda archive, report: original_workspace(archive, report, short_path=True),
    )
    try:
        with pytest.raises(mystran_native.NativeCheckError, match="cancelled") as exc:
            solid_meshing.mesh_solid(
                SolidGeometry(), tmp_path / "runs", cancel_event=cancel
            )
    finally:
        timer.cancel()
        if timer.ident is not None:
            timer.join()
    assert len(processes) == 1 and processes[0].poll() is not None
    folder = exc.value.directory
    assert "import started" in (folder / "mesh.stdout.log").read_text(encoding="ascii")
    report = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert not report["passed"]
    assert "cancelled" in report["error"]
    assert not Path(report["native_work_directory"]).exists()
    assert "mesh.stdout.log" in report["files"]


def test_already_cancelled_job_never_launches(tmp_path, monkeypatch):
    cancel = threading.Event()
    cancel.set()

    def unexpected(*args, **kwargs):
        pytest.fail("A cancelled request must not launch a child process")

    monkeypatch.setattr(subprocess, "Popen", unexpected)
    with pytest.raises(SolveError, match="cancelled"):
        mystran_native._execute([], tmp_path, 120, "mesh", cancel_event=cancel)
