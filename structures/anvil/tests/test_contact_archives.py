import hashlib
import json
from pathlib import Path
import zipfile
import pytest
from anvil.contact_runs import read_contact_run, ContactReview
from anvil.models import CaseError, SolveError
from anvil.cli import main

FIXTURE = Path(__file__).parent / "fixtures/contact_native/closure_release.zip"


@pytest.fixture
def archive(tmp_path):
    folder = tmp_path / "archive with spaces"
    folder.mkdir()
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(folder)
    return folder


def reseal(folder, name):
    report = json.loads((folder / "run.json").read_text())
    report["files"][name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    (folder / "run.json").write_text(json.dumps(report))


def test_native_cycle_replay_and_exports(archive, tmp_path):
    review = ContactReview(archive)
    a = review.loaded["result"]
    frames = a["frames"]
    assert a["passed"] and len(frames) >= 20
    assert frames[0]["state"] == "open" and frames[-1]["state"] == "open"
    peak = max(frames, key=lambda f: f["contact_force_on_right_n"][0])
    assert peak["contact_force_on_right_n"][0] == pytest.approx(2621.559, rel=2e-3)
    assert peak["pressure_range_pa"][0] > 6e6 and peak["signed_gap_m"] < 0
    assert frames[-1]["signed_gap_m"] == pytest.approx(1e-5)
    out = review.export_csv(tmp_path / "history.csv")
    assert "signed_gap_m" in out.read_text()
    with pytest.raises(FileExistsError):
        review.export_csv(out)
    with pytest.raises(CaseError):
        review.export_csv(archive / "inside.csv")


@pytest.mark.parametrize(
    "mutation",
    [
        "pressure",
        "duplicate_node",
        "missing_force",
        "wrong_face",
        "count",
        "sta",
        "deck",
        "result",
        "unlisted",
        "linked",
        "flag",
    ],
)
def test_fail_closed_for_changed_native_and_derived_data(archive, mutation):
    name = "native/model.dat"
    p = archive / name
    if mutation == "pressure":
        s = p.read_text()
        start = s.index(" contact stress", s.index("time 0.7000000E+01"))
        # First active stress table: change its first pressure while retaining identity and checksum.
        tail = s[start:]
        lines = tail.splitlines(True)
        for i, line in enumerate(lines):
            v = line.split()
            if len(v) == 5 and v[0].isdigit():
                v[2] = "-1.0E+09"
                lines[i] = " ".join(v) + "\n"
                break
        p.write_text(s[:start] + "".join(lines))
    elif mutation == "duplicate_node":
        s = p.read_text()
        s = s.replace("         2 ", "         1 ", 1)
        p.write_text(s)
    elif mutation == "missing_force":
        p.write_text(
            p.read_text().replace("forces (fx,fy,fz)", "removed (fx,fy,fz)", 1)
        )
    elif mutation == "wrong_face":
        s = p.read_text()
        start = s.index("relative contact displacement", s.index("time 0.7000000E+01"))
        lines = s[start:].splitlines(True)
        for i, line in enumerate(lines):
            v = line.split()
            if len(v) == 5 and v[0].isdigit():
                v[1] = "9"
                lines[i] = " ".join(v) + "\n"
                break
        p.write_text(s[:start] + "".join(lines))
    elif mutation == "count":
        p.write_text(
            p.read_text().replace(
                "total number of contact elements", "unknown count", 1
            )
        )
    elif mutation == "sta":
        name = "native/model.sta"
        p = archive / name
        p.write_text("\n".join(p.read_text().splitlines()[:-1]) + "\n")
    elif mutation == "deck":
        name = "native/model.inp"
        p = archive / name
        p.write_text(p.read_text().replace("1.000000000000e+15", "2.000000000000e+15"))
    elif mutation == "result":
        name = "result.json"
        p = archive / name
        d = json.loads(p.read_text())
        d["frames"][0]["signed_gap_m"] += 1e-6
        p.write_text(json.dumps(d))
    elif mutation == "unlisted":
        (archive / "unlisted.txt").write_text("x")
    elif mutation == "linked":
        target = archive / "extra"
        try:
            target.symlink_to(p)
        except OSError:
            pytest.skip("Platform disallows symbolic links")
    elif mutation == "flag":
        p = archive / "run.json"
        d = json.loads(p.read_text())
        d["native_solver_completed"] = False
        p.write_text(json.dumps(d))
    if mutation not in {"unlisted", "linked", "flag"}:
        reseal(archive, name)
    with pytest.raises((CaseError, SolveError, ValueError)):
        read_contact_run(archive)


def test_stale_snapshot_refuses_export(archive, tmp_path):
    review = ContactReview(archive)
    p = archive / "native/model.dat"
    p.write_text(p.read_text() + "\n")
    reseal(archive, "native/model.dat")
    with pytest.raises(CaseError, match="changed"):
        review.export_csv(tmp_path / "stale.csv")
    assert not (tmp_path / "stale.csv").exists()


def test_cli_replay_schema_and_failed_archive(archive, capsys):
    assert main(["inspect-contact-run", str(archive)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"]
    assert main(["contact-schema"]) == 0
    assert (
        json.loads(capsys.readouterr().out)["properties"]["poisson_ratio"]["maximum"]
        == 0.35
    )
    (archive / "native/model.dat").unlink()
    assert main(["inspect-contact-run", str(archive)]) == 2


def test_vtu_preserves_mesh_and_fields(archive, tmp_path):
    pv = pytest.importorskip("pyvista")
    review = ContactReview(archive)
    path = review.export_vtu(tmp_path / "frame.vtu", 9)
    grid = pv.read(path)
    assert grid.n_cells == len(review.loaded["request"].left.tetrahedra) + len(
        review.loaded["request"].right.tetrahedra
    )
    assert "physical_displacement_m" in grid.point_data
    assert "max_unaveraged_ip_von_mises_pa" in grid.cell_data
    with pytest.raises(CaseError):
        review.export_vtu(tmp_path / "bad.vtu", -1)
