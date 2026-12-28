"""Exercise Windows launch constraints without requiring a Windows host."""

import hashlib, json
from pathlib import Path
import pytest
from anvil import solid_meshing
from anvil.solids import SolidGeometry
from anvil.mystran_native import NativeCheckError


@pytest.mark.parametrize("mode", ["box", "step", "failure"])
def test_deep_archive_never_becomes_native_cwd(tmp_path, monkeypatch, mode):
    archive = tmp_path / ("archive-" + "x" * 80) / ("nested-" + "y" * 80)
    runtime = tmp_path / "gmsh"
    monkeypatch.setenv("ANVIL_GMSH_WORK_ROOT", str(runtime))
    original = solid_meshing._mesh_workspace
    monkeypatch.setattr(
        solid_meshing,
        "_mesh_workspace",
        lambda archive, report: original(archive, report, short_path=True),
    )
    source = tmp_path / "import.step"
    source.write_bytes(b"ISO-10303-21;\nunit-test STEP placeholder\n")
    called = []

    def execute(argv, cwd, timeout, label, **kwargs):
        # Reproduce CreateProcess's failure if an archive path leaks into cwd
        # or into the Gmsh worker's input/output argument.
        if len(str(cwd)) >= 260 or len(argv[-1]) >= 260:
            raise OSError(267, "The directory name is invalid")
        assert cwd.parent == runtime
        assert Path(argv[-1]) == cwd
        assert (cwd / "request.json").is_file()
        if mode == "step":
            assert (cwd / "source.step").read_bytes() == source.read_bytes()
        (cwd / "mesh.stdout.log").write_bytes(b"mesher started\n")
        (cwd / "mesh.stderr.log").write_bytes(
            b"unit failure\n" if mode == "failure" else b""
        )
        called.append(cwd)
        if mode == "failure":
            raise RuntimeError("mesher failed")
        # This fixture substitutes only for the worker in the launch-policy test.
        fixture = Path(__file__).parent / "fixtures/solid_native/request.json"
        mesh = json.loads(fixture.read_text(encoding="utf-8"))["mesh"]
        (cwd / "mesh.json").write_text(json.dumps(mesh), encoding="utf-8")

    monkeypatch.setattr(solid_meshing, "_execute", execute)
    request = SolidGeometry(shape="step" if mode == "step" else "box")
    if mode == "failure":
        with pytest.raises(NativeCheckError, match="mesher failed") as exc:
            solid_meshing.mesh_solid(request, archive)
        folder = exc.value.directory
    else:
        folder = solid_meshing.mesh_solid(
            request,
            archive,
            step_file=source if mode == "step" else None,
        )
        assert (folder / "mesh.json").is_file()
    assert len(str(folder)) >= 260
    assert len(called) == 1 and not called[0].exists()
    report = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert report["passed"] == (mode != "failure")
    assert report["native_work_policy"] == "isolated_short_path"
    assert report["native_work_skipped_artifacts"] == []
    for name, sha in report["files"].items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == sha
    assert (folder / "mesh.stdout.log").read_bytes() == b"mesher started\n"
    if mode == "step":
        assert (folder / "source.step").read_bytes() == source.read_bytes()
    if mode == "failure":
        assert (folder / "mesh.stderr.log").read_bytes() == b"unit failure\n"
