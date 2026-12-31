"""Surface-native evidence and explicit external notebook execution contracts."""

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path
import numpy as np
import pytest
from anvil.interchange import InterchangeRequest, import_interchange, read_interchange
from anvil.models import CaseError
from anvil.mystran_native import NativeCheckError


@pytest.mark.skipif(
    os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_GMSH_TEST=1 for native surface volume meshing",
)
@pytest.mark.parametrize("suffix", ["stl", "obj", "ply", "3mf"])
def test_native_closed_surface_to_volume_and_reopen(tmp_path, suffix):
    trimesh = pytest.importorskip("trimesh")
    box = trimesh.creation.box(extents=[300, 50, 50])
    box.apply_translation([150, 25, 25])
    box.units = "mm"
    source = tmp_path / ("box." + suffix)
    if suffix == "3mf":
        source.write_bytes(trimesh.exchange.threemf.export_3MF(trimesh.Scene(box)))
    else:
        box.export(source)
    folder = import_interchange(
        InterchangeRequest(
            mode="surface-volume", source=str(source), units="mm", mesh_size_m=0.04
        ),
        tmp_path / "imports",
    )
    loaded = read_interchange(folder)
    mesh = loaded["value"]
    np.testing.assert_allclose(np.ptp(mesh.nodes, axis=0), [0.3, 0.05, 0.05], atol=1e-7)
    assert "xmin" in mesh.face_regions and "xmax" in mesh.face_regions
    assert mesh.provenance["surface_volume_meshed"]
    assert mesh.provenance["mesh_volume_m3"] == pytest.approx(0.00075, rel=2e-6)
    assert loaded["artifact"].kind == "volume_mesh"
    if suffix == "stl" and os.environ.get("ANVIL_CALCULIX_EXECUTABLE"):
        from anvil.solids import solid_preset
        from anvil.calculix import solve_solid
        from anvil.solid_archives import read_solid_run

        result = read_solid_run(
            solve_solid(solid_preset(mesh, "tension", 1000), tmp_path / "solves")
        )
        assert result["result"]["passed"]
        expected = 1000 * 0.3 / (70e9 * 0.05 * 0.05)
        assert max(v[0] for v in result["result"]["displacement_m"]) == pytest.approx(
            expected, rel=0.02
        )


@pytest.mark.parametrize("defect", ["open", "multiple", "inverted", "duplicate"])
def test_invalid_surface_rejected_before_volume_meshing(tmp_path, defect):
    trimesh = pytest.importorskip("trimesh")
    mesh = trimesh.creation.box()
    if defect == "open":
        mesh.update_faces(np.arange(len(mesh.faces) - 1))
    elif defect == "multiple":
        other = mesh.copy()
        other.apply_translation([3, 0, 0])
        mesh = trimesh.util.concatenate([mesh, other])
    elif defect == "inverted":
        mesh.invert()
    else:
        mesh = trimesh.Trimesh(
            vertices=mesh.vertices,
            faces=np.vstack([mesh.faces, mesh.faces[0]]),
            process=False,
        )
    source = tmp_path / "bad.obj"
    mesh.export(source)
    with pytest.raises(NativeCheckError, match="watertight"):
        import_interchange(
            InterchangeRequest(mode="surface-volume", source=str(source)),
            tmp_path / "imports",
        )


def notebook(tmp_path, **options):
    source = tmp_path / "model.ntop"
    source.write_bytes(b"ANVIL test placeholder; not a vendor notebook")
    return InterchangeRequest(mode="ntop", source=str(source), **options)


def fake_runtime(tmp_path, monkeypatch, *, mode="success"):
    from anvil import mystran_native

    binary = tmp_path / "ntopcl.exe"
    binary.write_bytes(b"stand-in; no licensed runtime qualification")
    calls = []

    def execute(argv, cwd, timeout_s, label, **options):
        calls.append(argv)
        assert argv[1] == "-j" and argv[3] == "-o" and len(argv) == 6
        inputs = json.loads(Path(argv[2]).read_text())
        target = next(
            v["value"] for v in inputs["inputs"] if v["name"] == "ANVIL export path"
        )
        assert Path(target).parent == cwd
        if mode == "fail":
            raise RuntimeError("license unavailable")
        if mode != "missing":
            from test_interchange import inp_file

            inp_file(Path(target))
        Path(argv[4]).write_text('{"outputs": []}')
        if mode == "mutated":
            Path(argv[5]).write_bytes(b"changed notebook")

    monkeypatch.setattr(mystran_native, "_execute", execute)
    return binary, calls


@pytest.mark.parametrize("short", [False, True])
def test_prepared_notebook_contract_source_copy_and_import(
    tmp_path, monkeypatch, short
):
    from anvil import ntop_bridge, native_workspace

    binary, calls = fake_runtime(tmp_path, monkeypatch)
    original = native_workspace.native_workspace
    monkeypatch.setenv("ANVIL_NTOP_WORK_ROOT", str(tmp_path / "short"))
    monkeypatch.setattr(
        native_workspace,
        "native_workspace",
        lambda *a, **kw: original(*a, **kw, short_path=short),
    )
    request = notebook(tmp_path, ntop_executable=str(binary))
    folder = import_interchange(request, tmp_path / "exports")
    assert len(calls) == 1
    assert (folder / "source.ntop").read_bytes() == Path(request.source).read_bytes()
    report = json.loads((folder / "run.json").read_text())
    assert report["passed"] and report["source_unchanged"]
    assert "export.inp" in report["files"]
    loaded = read_interchange(
        import_interchange(
            InterchangeRequest(source=str(folder / "export.inp")), tmp_path / "imports"
        )
    )
    assert "BASE_FACE" in loaded["value"].face_regions


@pytest.mark.parametrize("mode", ["fail", "missing", "mutated"])
def test_notebook_runtime_failure_is_preserved_and_source_unchanged(
    tmp_path, monkeypatch, mode
):
    binary, calls = fake_runtime(tmp_path, monkeypatch, mode=mode)
    request = notebook(tmp_path, ntop_executable=str(binary))
    original = Path(request.source).read_bytes()
    with pytest.raises(NativeCheckError) as err:
        import_interchange(request, tmp_path / "exports")
    assert not json.loads((err.value.directory / "run.json").read_text())["passed"]
    assert Path(request.source).read_bytes() == original


@pytest.mark.parametrize(
    "name", ["../escape.inp", "C:\\escape.inp", "export.ntop", "bad name.inp"]
)
def test_notebook_export_path_rejected_before_launch(tmp_path, name):
    with pytest.raises(CaseError, match="filename"):
        import_interchange(
            notebook(tmp_path, ntop_export_name=name), tmp_path / "exports"
        )
    assert not (tmp_path / "exports").exists()


def test_notebook_parameters_preserved_and_export_path_overridden(tmp_path):
    from anvil.ntop_bridge import _inputs

    value = {
        "inputs": [
            {"name": "ANVIL export path", "type": "text", "value": "old.inp"},
            {"name": "Length", "type": "scalar", "values": 12, "units": "mm"},
        ]
    }
    path = tmp_path / "parameters.json"
    path.write_text(json.dumps(value))
    request = notebook(tmp_path, ntop_input_json=str(path))
    assert _inputs(request) == value
    value["inputs"].append(value["inputs"][0])
    path.write_text(json.dumps(value))
    with pytest.raises(CaseError, match="Duplicate"):
        _inputs(request)


def test_notebook_cancellation_joins_process_and_retains_logs(tmp_path, monkeypatch):
    from anvil import mystran_native

    original = mystran_native._execute
    binary = Path(sys.executable).resolve()
    cancel = threading.Event()
    ready = tmp_path / "notebook-ready"

    def cancel_after_start():
        # Cold Python startup can exceed 300 ms. Wait for the child's flushed
        # diagnostic before testing cancellation, even on a busy machine.
        deadline = time.monotonic() + 10
        while not ready.is_file() and time.monotonic() < deadline:
            if cancel.wait(0.02):
                return
        cancel.set()

    watcher = threading.Thread(target=cancel_after_start)

    def execute(argv, work, timeout, label, **options):
        return original(
            [
                sys.executable,
                "-c",
                "import pathlib, sys, time\n"
                "print('notebook started', flush=True)\n"
                "pathlib.Path(sys.argv[1]).touch()\n"
                "time.sleep(30)",
                str(ready),
            ],
            work,
            timeout,
            label,
            on_start=watcher.start,
            **options
        )

    monkeypatch.setattr(mystran_native, "_execute", execute)
    try:
        with pytest.raises(NativeCheckError, match="cancelled") as err:
            import_interchange(
                notebook(tmp_path, ntop_executable=str(binary)),
                tmp_path / "exports",
                cancel_event=cancel,
            )
    finally:
        cancel.set()
        if watcher.ident is not None:
            watcher.join()
    assert ready.is_file()
    assert "notebook started" in (err.value.directory / "ntop.stdout.log").read_text()
    assert not json.loads((err.value.directory / "run.json").read_text())["passed"]


def test_worker_routes_ntop_fe_export_through_validated_mesh_import(
    tmp_path, monkeypatch
):
    from anvil.solid_jobs import solid_worker

    binary, calls = fake_runtime(tmp_path, monkeypatch)
    messages = queue.Queue()
    solid_worker(
        messages,
        "import",
        notebook(tmp_path, ntop_executable=str(binary)),
        tmp_path / "exports",
        {},
    )
    action, path, value, error = messages.get_nowait()
    assert error is None, str(error)
    assert value["kind"] == "volume" and "BASE_FACE" in value["value"].face_regions
    assert read_interchange(path)["artifact"].kind == "volume_mesh"


def test_cli_exposes_surface_meshing_and_notebook_runtime_options(tmp_path, capsys):
    from anvil.cli import main

    assert main(["mesh-surface", str(tmp_path / "missing.stl")]) == 2
    assert (
        main(
            [
                "import-ntop",
                str(tmp_path / "missing.ntop"),
                "--export-name",
                "../escape.inp",
            ]
        )
        == 2
    )
    errors = capsys.readouterr().err
    assert "filename" in errors and "supported regular import" in errors


@pytest.mark.skipif(
    os.environ.get("ANVIL_NTOP_TEST") != "1",
    reason="Set ANVIL_NTOP_TEST=1 with a licensed prepared export notebook",
)
def test_native_prepared_ntop_notebook_exports_valid_fe_mesh(tmp_path):
    request = InterchangeRequest(
        mode="ntop",
        source=os.environ["ANVIL_NTOP_NOTEBOOK"],
        ntop_input_json=os.environ.get("ANVIL_NTOP_INPUT_JSON"),
        ntop_export_input=os.environ.get(
            "ANVIL_NTOP_EXPORT_INPUT", "ANVIL export path"
        ),
        ntop_export_name="export.inp",
        timeout_s=300,
    )
    folder = import_interchange(request, tmp_path / "exports")
    loaded = read_interchange(
        import_interchange(
            InterchangeRequest(
                source=str(folder / "export.inp"),
                units=os.environ.get("ANVIL_NTOP_MESH_UNITS", "mm"),
            ),
            tmp_path / "imports",
        )
    )
    assert loaded["value"].tetrahedra
