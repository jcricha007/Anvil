import hashlib
import json

import pytest

from anvil.precice_refinement import main, review


def write(path, data):
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def records(tmp_path):
    path = tmp_path / "plan.json"
    root = tmp_path / "summaries"
    root.mkdir()
    conditions = write(root / "conditions.json", {"case": "generic patch"})
    monitors = write(root / "monitor-definition.json", {"sampling": "fixed definitions, SI"})

    def level(index, tight=False):
        name = "tighter-tolerance.json" if tight else f"level-{index:02}.json"
        passed = write(root / name, {
            "format": "anvil-fsi-run", "schema_version": 1, "passed": True,
            "status": "equilibrium_checks_passed", "native_pair_qualification": "experimental",
            "checks": dict(passed=True, displacement_mismatch_m=index * 1e-10,
                           force_mismatch_n=0, displacement_limit_m=1e-9, force_limit_n=1e-6),
            "wall_seconds": index + int(tight),
        })
        factor = 0.5 if tight else 1
        return dict(conditions_sha256=conditions, monitor_definition_sha256=monitors,
                    run_summary_sha256=passed,
                    resolution=dict(fluid_h_m=2**-index, solid_h_m=2**-index,
                                    fluid_cells=8**index, solid_cells=8**index,
                                    fluid_mesh_sha256=str(index) * 64,
                                    solid_mesh_sha256=str(index + 3) * 64),
                    coupling_tolerance=dict(relative=1e-5 * factor,
                                            absolute_displacement_m=1e-9 * factor,
                                            absolute_force_n=1e-6 * factor),
                    monitors=dict(maximum_displacement_m=0.1 + 0.001 / index,
                                  net_force_n=[1, 0, 0], net_moment_nm=[0, 0, 0]))
    limits = dict(displacement_m=0.001, force_n=0.1, moment_nm=0.05)
    plan = dict(format="anvil-precice-refinement-review", schema_version="1.0",
                minimum_h_ratio=1.4, mesh_drift_limits=limits,
                tolerance_drift_limits=limits, levels=[level(i) for i in (1, 2, 3)],
                tighter_tolerance=level(3, True))
    write(path, plan)
    return path, root, plan


def test_two_independent_checks(records, capsys):
    path, root, _ = records
    before = {file: file.read_bytes() for file in [path, *root.iterdir()]}
    assert main([str(path), str(root)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "within_declared_limits"
    assert report["native_archive_replay"] == "not_performed"
    assert report["engineering_qualification"] == "not_assessed"
    assert len(report["mesh_steps"]) == 2
    assert report["tolerance_step"]["force_n"]["observed"] == 0
    assert all(file.read_bytes() == raw for file, raw in before.items())


@pytest.mark.parametrize("mesh_step", [True, False])
def test_drift_refuses_even_if_other_study_passes(records, capsys, mesh_step):
    path, root, plan = records
    level = plan["levels"][0] if mesh_step else plan["tighter_tolerance"]
    level["monitors"]["net_force_n"] = [-1, 0, 0]  # same norm, different vector
    write(path, plan)
    assert main([str(path), str(root)]) == 1
    report = json.loads(capsys.readouterr().out)
    key = report["mesh_steps"][0] if mesh_step else report["tolerance_step"]
    assert key["force_n"]["observed"] == 2
    assert key["force_n"]["within_limit"] is False


@pytest.mark.parametrize("change,message", [
    (lambda p: p["levels"].pop(), "at least 3"),
    (lambda p: p["levels"][1].update(conditions_sha256="a" * 64), "Changed physical"),
    (lambda p: p["levels"][1]["resolution"].update(solid_h_m=1), "Both meshes must refine"),
    (lambda p: p["levels"][1]["resolution"].update(fluid_cells=8), "increase cell counts"),
    (lambda p: p["levels"][1]["resolution"].update(solid_mesh_sha256="4" * 64), "identities must change"),
    (lambda p: p["levels"][1]["coupling_tolerance"].update(relative=1e-4), "same coupling"),
    (lambda p: p["tighter_tolerance"]["resolution"].update(solid_cells=9), "exact finest"),
    (lambda p: p["tighter_tolerance"]["coupling_tolerance"].update(relative=1e-5), "tighten all"),
    (lambda p: p["mesh_drift_limits"].update(force_n=0), "greater than 0"),
])
def test_invalid_plans_are_refused(records, change, message):
    path, root, plan = records
    change(plan)
    write(path, plan)
    with pytest.raises(ValueError, match=message):
        review(path, root)


@pytest.mark.parametrize("filename,message", [
    ("level-01.json", "Summary digest mismatch"),
    ("conditions.json", "matching declaration"),
    ("monitor-definition.json", "matching declaration"),
])
def test_declared_digests_bind_retained_bytes(records, filename, message):
    path, root, _ = records
    (root / filename).write_text("{}")
    with pytest.raises(ValueError, match=message):
        review(path, root)


def test_matching_digest_alone_does_not_admit_failed_report(records):
    path, root, plan = records
    first = root / "level-01.json"
    source = json.loads(first.read_text())
    source["checks"]["force_mismatch_n"] = 1
    plan["levels"][0]["run_summary_sha256"] = write(first, source)
    write(path, plan)
    with pytest.raises(ValueError, match="exceeds its recorded limit"):
        review(path, root)


def test_failed_native_status_is_refused_even_with_matching_digest(records):
    path, root, plan = records
    first = root / "level-01.json"
    source = json.loads(first.read_text())
    source["status"] = "failed"
    plan["levels"][0]["run_summary_sha256"] = write(first, source)
    write(path, plan)
    with pytest.raises(ValueError, match="Expected a passed experimental equilibrium summary"):
        review(path, root)


@pytest.mark.parametrize("changed_control", [None, "native executable digests", "CFD solver recipe",
                                            "non-tolerance coupling settings"])
def test_archive_mode_replays_each_bound_summary(records, tmp_path, monkeypatch, changed_control):
    from anvil import fsi_coupling, precice_refinement

    plan, root, _ = records
    archives = tmp_path / "full"
    archives.mkdir()
    order = ["level-01", "level-02", "level-03", "tighter-tolerance"]
    for name in order:
        path = archives / name
        path.mkdir()
        (path / "run.json").write_bytes((root / f"{name}.json").read_bytes())
    seen = []
    matched = []

    def replay(path):
        seen.append(path.name)
        return json.loads((path / "run.json").read_bytes())

    monkeypatch.setattr(fsi_coupling, "read_fsi_run", replay)
    def verify(path, level):
        matched.append((path.name, level.coupling_tolerance.relative))
        controls = {"native executable digests": 1, "CFD solver recipe": 2,
                    "non-tolerance coupling settings": 3}
        if changed_control and path.name == "tighter-tolerance":
            controls[changed_control] = 4
        return controls

    monkeypatch.setattr(precice_refinement, "_verify_archive_parameters", verify)
    if changed_control:
        with pytest.raises(ValueError, match=f"Archive changed {changed_control}: tighter-tolerance"):
            review(plan, root, archive_directory=archives)
        return
    result = review(plan, root, archive_directory=archives)
    assert result["native_archive_replay"] == "passed"
    assert result["engineering_qualification"] == "not_assessed"
    assert seen == order and [name for name, _ in matched] == order
    assert matched[-1][1] < matched[-2][1]

    (archives / "level-01/run.json").write_text("{}")
    seen.clear()
    with pytest.raises(ValueError, match="Full archive does not match summary"):
        review(plan, root, archive_directory=archives)
    assert not seen


def test_archive_settings_and_mesh_census_are_checked(records, tmp_path):
    from anvil import precice_refinement
    from anvil.io import case_digest
    from anvil.solids import EDGES, SolidCase, SolidMesh, SolidSupport

    _, _, plan = records
    archive = tmp_path / "full"
    mesh_path = archive / "cfd/source/inputs/mesh.su2"
    mesh_path.parent.mkdir(parents=True)
    mesh_path.write_text("NDIME= 3\nNELEM= 1\n10 0 1 2 3\nNPOIN= 4\n0 0 0\n1 0 0\n0 1 0\n0 0 1\n")
    (archive / "settings.json").write_text('{"region":"wall"}')
    write(archive / "runtime-pins.json", {"su2_cfd": "a"*64, "su2_def": "b"*64, "calculix": "c"*64})
    write(archive / "recipe.json", {"iterations": 60})
    corners = [(0., 0, 0), (1., 0, 0), (0., 1, 0), (0., 0, 1)]
    nodes = corners + [tuple((x+y)/2 for x,y in zip(corners[a],corners[b])) for a,b in EDGES]
    mesh = SolidMesh(nodes=nodes, tetrahedra=[tuple(range(10))], face_regions={"wall": [(0, 1)]})
    solid = SolidCase(mesh=mesh, supports=[SolidSupport(node=i) for i in mesh.region_nodes("wall")])
    (archive / "solid-case.json").write_text(solid.model_dump_json())
    level = plan["levels"][0]
    level["resolution"].update(fluid_mesh_sha256=hashlib.sha256(mesh_path.read_bytes()).hexdigest(),
        fluid_cells=1, solid_mesh_sha256=case_digest(solid.mesh), solid_cells=len(solid.mesh.tetrahedra))
    declared = precice_refinement.Level.model_validate(level)
    controls = precice_refinement._verify_archive_parameters(archive, declared)
    assert controls["CFD solver recipe"] == {"iterations": 60}
    assert controls["native executable digests"]["calculix"] == "c"*64
    assert controls["non-tolerance coupling settings"]["region"] == "wall"
    assert set(controls["non-tolerance coupling settings"]).isdisjoint(
        {"relative_tolerance", "displacement_absolute_m", "force_absolute_n"})
    write(archive / "runtime-pins.json", {"calculix": "c"*64})
    with pytest.raises(ValueError, match="native executable digests"):
        precice_refinement._verify_archive_parameters(archive, declared)
    changed = declared.model_copy(update={"resolution": declared.resolution.model_copy(update={"fluid_cells": 2})})
    with pytest.raises(ValueError, match="mesh identities or cell counts"):
        precice_refinement._verify_archive_parameters(archive, changed)
    (archive / "settings.json").write_text('{"region":"wall","relative_tolerance":0.0001}')
    with pytest.raises(ValueError, match="coupling tolerances differ"):
        precice_refinement._verify_archive_parameters(archive, declared)
