import json
import shutil
import numpy as np
import pytest
from anvil.models import CaseError, SolveError
from anvil.prestressed_archives import read_prestressed_run
from anvil.eigen_archives import (
    read_eigen_run,
    export_eigen_csv,
    export_eigen_vtu,
    eigen_grid,
    copy_eigen_run,
)
from anvil.nonlinear_study_archives import seal_study
from prestressed_test_support import extract_prestressed

pytest.importorskip("scipy")


def seal(folder):
    report = json.loads((folder / "run.json").read_text())
    seal_study(folder, report)


def test_native_replay_portable_copy_and_exports(tmp_path):
    folder = extract_prestressed(tmp_path)
    loaded = read_eigen_run(folder)
    assert loaded["result"]["passed"] and loaded["participation"]["passed"]
    assert loaded["result"]["tangent_checks"]["minimum_scaled_cholesky_pivot"] > 1e-10
    copied = copy_eigen_run(folder, tmp_path / "copies")
    assert read_prestressed_run(copied)["result"] == loaded["result"]
    out = export_eigen_csv(folder, tmp_path / "csv")
    assert {
        "modes.csv",
        "shapes.csv",
        "participation.csv",
        "preload_nodes.csv",
        "preload_checks.json",
    } <= {p.name for p in out.iterdir()}
    with pytest.raises(CaseError, match="outside"):
        export_eigen_csv(folder, folder / "exports")
    pytest.importorskip("pyvista")
    grid = eigen_grid(loaded, 2)
    xyz = np.asarray(loaded["case"].mesh.nodes)
    u = np.asarray(loaded["result"]["preload_displacement_m"])
    np.testing.assert_allclose(grid.points, xyz + u, atol=1e-14)
    np.testing.assert_array_equal(grid["preload_displacement_m"], u)
    assert np.max(np.abs(u)) > 0
    path = export_eigen_vtu(folder, tmp_path / "mode2.vtu", mode=2)
    assert path.is_file()


@pytest.mark.parametrize(
    "change",
    [
        "deck",
        "result",
        "preload_geometry",
        "stiffness",
        "source_identity",
        "unlisted",
        "missing",
        "status",
        "path",
    ],
)
def test_resealed_corruption_is_refused(tmp_path, change):
    folder = extract_prestressed(tmp_path)
    report = json.loads((folder / "run.json").read_text())
    if change == "deck":
        p = folder / "native/model.inp"
        p.write_bytes(p.read_bytes().replace(b"*STEP, PERTURBATION", b"*STEP"))
    elif change in ("result", "preload_geometry"):
        p = folder / "result.json"
        result = json.loads(p.read_text())
        if change == "result":
            result["modes"][0]["frequency_hz"] *= 1.01
        else:
            result["preload_displacement_m"][-1][0] += 0.01
        p.write_text(json.dumps(result))
    elif change == "stiffness":
        p = folder / "matrices/model.sti"
        rows = np.loadtxt(p)
        rows[:, 2] *= 1.1
        np.savetxt(p, rows, fmt=["%d", "%d", "%.15e"])
    elif change == "source_identity":
        p = folder / report["preload_directory"] / "run.json"
        pre = json.loads(p.read_text())
        pre["executable_sha256"] = "0" * 64
        p.write_text(json.dumps(pre))
        import hashlib

        report["preload_manifest_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    elif change == "unlisted":
        (folder / "unexpected.txt").write_text("extra")
    elif change == "missing":
        (folder / "native/model.dat").unlink()
    elif change == "status":
        report["status"] = "failed"
    elif change == "path":
        report["preload_directory"] = "../other"
    if change != "unlisted":
        seal_study(folder, report)
    with pytest.raises((CaseError, SolveError, ValueError)):
        read_prestressed_run(folder)


def test_changed_snapshot_and_symlink_refused(tmp_path):
    folder = extract_prestressed(tmp_path)
    loaded = read_prestressed_run(folder)
    report = dict(loaded["report"], application_version="changed")
    (folder / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="changed since review"):
        read_prestressed_run(folder, expected_report=loaded["report"])
    p = folder / "native/model.dat"
    other = tmp_path / "native.dat"
    shutil.copyfile(p, other)
    p.unlink()
    try:
        p.symlink_to(other)
    except OSError:
        pytest.skip("Platform disallows symbolic links")
    with pytest.raises(CaseError, match="Linked|linked"):
        read_prestressed_run(folder)
