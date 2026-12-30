"""Synthetic sealed OpenFOAM histories. No CFD executable or measured data."""
from hashlib import sha256
import json
import numpy as np
import pytest

pytest.importorskip("whisper.pressure_exchange")
from anvil import whisper_guard as guard
from whisper.slipstream.evidence import seal
from whisper.slipstream.layer_evidence import BASIS

WALL = """# vtk DataFile Version 2.0
manufactured pressure gradient
ASCII
DATASET POLYDATA
POINTS 4 float
0 0 0 .01 0 0 0 .01 0 0 0 .01
POLYGONS 4 16
3 0 2 1
3 0 1 3
3 1 2 3
3 2 0 3
POINT_DATA 4
FIELD attributes 1
p 1 4 float
0 -5 0 0
"""


def manufactured(tmp_path, fault="", multiplier=1, *, speed=10., rho=1.2, wall=WALL):
    root = tmp_path/"openfoam"

    def put(name, value):
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf8")

    config = dict(rho=rho, flow_model="incompressible", wind_speed=speed, quality="coarse", mesh_from="fixture")
    put("whisper-inputs/request.json", json.dumps(dict(config=config)))
    coverage = dict(coverage_basis=BASIS, faces=4, coverage_pct=100, layers=3)
    put("whisper-inputs/reused-mesh-evidence.json", json.dumps({"layer_coverage": {"model": coverage}}))
    logs = {"checkMesh": "Mesh OK.\nNumber of regions: 1\nMin volume = 1e-7\nMesh non-orthogonality Max: 12\nMax skewness = 1\n",
            "yPlus": "patch model y+ : min = 40, max = 90, average = 60\n"}
    fields = ("p", "Ux", "Uy", "Uz", "k", "omega")
    iteration = "".join(f"Solving for {f}, Initial residual = 1e-7, Final residual = 0\n" for f in fields)
    logs["simpleFoam"] = (iteration+"continuity errors : sum local = 1e-8, global = 0\n")*40
    for name, body in logs.items():
        put("case/log."+name, body)
    base = "case/postProcessing/"
    put(base+"maxU/0/fieldMinMax.dat", f"40 mag(U) 0 (0 0 0) 0 {speed*1.1} (0 0 0) 0\n")
    times = list(range(1, 41))
    if fault == "duplicate":
        times = [40]*40
    if fault == "restart":
        times[-2] = 1
    cd = 2*multiplier/(rho*speed**2)
    rows = "# Time Cd Cl Cs CmPitch CmRoll CmYaw\n"+"".join(f"{i} {cd} 0 0 0 0 0\n" for i in times)
    put(base+"forceCoeffs1/0/coefficient.dat", rows+("41 0.1\n" if fault == "partial" else ""))
    t = 5 if fault == "stale" else 40
    put(base+"forces1/0/force.dat", f"# Time pressure_x viscous_x\n{t} {multiplier*.0001} 0\n")
    put(base+"surfaces1/40/modelSurface.vtk", wall.replace("0 -5 0 0", f"0 {-6*multiplier/rho} 0 0"))
    model = dict(frontal_area_m2=.0001, bbox_m=[[0., 0., 0.], [.01, .01, .01]])
    stage = dict(command="simpleFoam -parallel", status="completed", return_code=0)
    seal(root, dict(status="done", model=model), [stage],
         dict(identities=["manufactured"], unchanged_at_terminal=True))
    frame = dict(units="m", rotation=np.eye(3).tolist(), translation_m=[0., 0., 0.], gauge_zero_pa=101325,
                 evidence_sha256=sha256((root/"whisper-evidence.json").read_bytes()).hexdigest())
    put("anvil-frame.json", json.dumps(frame))
    return root


@pytest.mark.parametrize("fault", ["duplicate", "restart", "partial", "stale"])
def test_reject_sealed_bad_histories(tmp_path, fault):
    source = manufactured(tmp_path, fault)
    target = tmp_path/"release"
    with pytest.raises(ValueError, match="increasing|incomplete|must agree|history"):
        guard.export_pressure(source, target, marker="modelSurface", reference_pressure_pa=101325.)
    assert not target.exists()


def test_complete_and_replay(tmp_path):
    source = manufactured(tmp_path)
    target = tmp_path/"capture"
    packet = guard.export_pressure(source, target, marker="modelSurface", reference_pressure_pa=101325.)
    assert packet["native_pressure_drag_n"] == pytest.approx(.0001)
    source.rename(tmp_path/"offline")
    assert guard.inspect_pressure(target) == packet


def test_busy_output_is_retried_without_overwriting(tmp_path, monkeypatch):
    target = tmp_path/"capture"
    attempts = []
    def publish():
        attempts.append(1)
        if len(attempts) == 1:
            error = PermissionError("temporarily busy")
            error.winerror = 5
            raise error
        return "done"
    monkeypatch.setattr("anvil.fitted_publish.sleep", lambda seconds: None)
    assert guard.publish_new(publish, target) == "done"
    assert len(attempts) == 2
    attempts.clear()
    target.mkdir()
    with pytest.raises(FileExistsError):
        guard.publish_new(publish, target)
    assert not attempts


def test_vector_history_and_nonfinite():
    header = b"# Time (pressure_x pressure_y pressure_z) viscous_x\n"
    data = header+b"1 (1 0 0) 0\n2 (1 0 0) 0\n"
    assert guard.series(data, "force", {"pressure_x"}) == (2, 2.)
    for tail in [b"3 (1 0 0) nan", b"3 (1 0 0 0", header]:
        with pytest.raises(ValueError):
            guard.series(data+tail, "force", {"pressure_x"})


def installation(root, monkeypatch, order="C3D4", multiplier=1):
    from anvil import fitted_study
    from test_fitted_assembly import fixture, mesh
    root.mkdir(exist_ok=True)
    source = manufactured(root, multiplier=multiplier)
    kit = root/"kit"
    setup = fixture(kit).model_dump(mode="json")
    setup.update(element_type=order, gravity=[0., 0., 0.], forces_n={"A": [0., 0., .001]},
                 flight=dict(markers=["modelSurface"], reference_pa=101325., targets=["A"]))
    monkeypatch.setattr(fitted_study, "generate", mesh)
    path, pin = fitted_study.prepare(kit, setup, root/"output", pressure_source=source)
    source.rename(root/"offline")
    return fitted_study.study(path, solve_pin=pin, include_operators=True)


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_installed_pressure_gradient(tmp_path, monkeypatch, order):
    from anvil.fitted_pressure_review import run
    view = installation(tmp_path, monkeypatch, order)
    audit = run(view, {}, print)
    # -grad(p) = (600,0,0) N/m³ through a 10 mm right tetrahedron.
    assert audit["pressure"]["applied"]["force_n"] == pytest.approx([1.e-4, 0., 0.], abs=1.e-12)
    assert audit["pressure"]["applied"]["moment_nm"] == pytest.approx([0., 2.5e-7, -2.5e-7], abs=1.e-12)
    assert audit["combined"]["reaction"]["force_n"] == pytest.approx([-1.e-4, 0., -.001], abs=1.e-10)
    assert max(audit["relative_errors"].values()) < 1.e-7
