"""Optional Kratos 10.4.4 native TRI3 backend with independent mechanics audit."""
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path
import numpy as np
from .models import AnalysisCase, AnalysisResult, CaseError, SolveError
from .io import case_digest
from .engineering_runs import new_run, seal_run
from .coupling import runtime_python
from .beam_archives import _bytes, _same
from .mystran_native import _execute, _hash, NativeCheckError, MAX_WORK_BYTES

VERSION = "10.4.4"
TOLERANCE = 1e-7
PACKAGES = {name: VERSION for name in ["KratosMultiphysics", "KratosStructuralMechanicsApplication", "KratosLinearSolversApplication"]}


def validated_case(request):
    c = AnalysisCase.model_validate(request.model_dump() if isinstance(request, AnalysisCase) else request)
    if len(c.nodes) > 2000 or len(c.triangles) > 4000:
        raise CaseError("Kratos skyline reference is bounded to 2000 nodes/4000 triangles.")
    return c


def relative(error, scale):
    error, scale = float(error), float(scale)
    if not math.isfinite(error) or not math.isfinite(scale):
        raise SolveError("Kratos mechanics audit exceeded its numeric range.")
    return error / scale if scale else (0.0 if error == 0 else float("inf"))


def recover_kratos_result(request, native):
    c = validated_case(request)
    if (native.get("backend") != "kratos" or native.get("packages") != PACKAGES
            or native.get("completed") is not True
            or native.get("element_type") != "SmallDisplacementElement2D3N"
            or native.get("constitutive_law") != "LinearElasticPlaneStress2DLaw"
            or native.get("coordinates") != "global_XY" or native.get("strain_shear") != "engineering_gamma_xy"
            or not str(native.get("kernel_version", "")).replace('"', '').startswith("10.4.4-")):
        raise SolveError("Missing qualified Kratos native identity/field evidence.")
    points = np.asarray(c.nodes)
    u, r = np.asarray(native.get("displacement_m"), float), np.asarray(native.get("reaction_n"), float)
    if u.shape != (len(points), 2) or r.shape != u.shape or not np.isfinite([u, r]).all():
        raise SolveError("Invalid Kratos nodal fields.")
    fixed = np.zeros(u.shape, dtype=bool)
    force = np.zeros(u.shape)
    for bc in c.constraints: fixed[bc.node] |= [bc.ux, bc.uy]
    for load in c.loads: force[load.node] += [load.fx_n, load.fy_n]
    E, nu, thickness = c.material.young_modulus_pa, c.material.poisson_ratio, c.thickness_m
    D = E/(1-nu**2)*np.array([[1,nu,0],[nu,1,0],[0,0,(1-nu)/2]])
    internal = np.zeros(u.shape)
    row_scale = np.abs(force)
    strain, stress = [], []
    energy = 0.0
    checks = {"kinematics_relative": 0.0, "constitutive_relative": 0.0, "integration_point_consistency_relative": 0.0}
    raw_e, raw_s = native.get("strain_at_integration_points", []), native.get("stress_at_integration_points_pa", [])
    if len(raw_e) != len(c.triangles) or len(raw_s) != len(c.triangles):
        raise SolveError("Missing Kratos element fields.")
    for j, tri in enumerate(c.triangles):
        ids = list(tri)
        xy = points[ids]
        a, b = xy[1]-xy[0], xy[2]-xy[0]
        area2 = a[0]*b[1]-a[1]*b[0]
        gradients = np.array([[xy[1,1]-xy[2,1], xy[2,1]-xy[0,1], xy[0,1]-xy[1,1]],
                              [xy[2,0]-xy[1,0], xy[0,0]-xy[2,0], xy[1,0]-xy[0,0]]])/area2
        B = np.zeros((3,6))
        B[0,0::2], B[1,1::2] = gradients
        B[2,0::2], B[2,1::2] = gradients[1], gradients[0]
        eps_ip, sig_ip = np.asarray(raw_e[j], float), np.asarray(raw_s[j], float)
        if (eps_ip.ndim != 2 or eps_ip.shape[1] != 3 or not 1 <= len(eps_ip) <= 6
                or sig_ip.shape != eps_ip.shape or not np.isfinite([eps_ip, sig_ip]).all()):
            raise SolveError("Invalid Kratos integration-point fields.")
        eps, sig = eps_ip.mean(axis=0), sig_ip.mean(axis=0)
        expected_eps = B @ u[ids].ravel()
        expected_sig = D @ eps
        checks["kinematics_relative"] = max(checks["kinematics_relative"], relative(np.max(np.abs(eps-expected_eps)), max(np.max(np.abs(eps)),np.max(np.abs(expected_eps)))))
        checks["constitutive_relative"] = max(checks["constitutive_relative"], relative(np.max(np.abs(sig-expected_sig)),max(np.max(np.abs(sig)),np.max(np.abs(expected_sig)))))
        for field, mean in [(eps_ip,eps),(sig_ip,sig)]:
            checks["integration_point_consistency_relative"] = max(checks["integration_point_consistency_relative"], relative(np.max(np.abs(field-mean)),np.max(np.abs(field))))
        volume = area2*thickness/2
        K = volume * B.T @ D @ B
        if not np.isfinite(K).all() or not np.any(K):
            raise SolveError("Kratos element stiffness underflows/overflows the qualified range.")
        internal[ids] += (volume * B.T @ sig).reshape(3,2)
        row_scale[ids] += (np.abs(K) @ np.abs(u[ids].ravel())).reshape(3,2)
        strain.append(eps)
        stress.append(sig)
        energy += float(0.5 * volume * eps @ sig)
    residual = internal - force
    free = ~fixed
    checks["free_equilibrium_relative"] = max((relative(abs(residual[i,j]),row_scale[i,j]) for i,j in zip(*np.where(free))),default=0.0)
    checks["reaction_recovery_relative"] = max(relative(abs(residual[i,j]-r[i,j]),row_scale[i,j]) for i in range(len(points)) for j in range(2))
    checks["fixed_displacement_relative"] = relative(np.max(np.abs(u[fixed]),initial=0),np.max(np.abs(u),initial=0))
    reaction = np.where(fixed,r,0.0)
    total = force+reaction
    load_scale = float(np.linalg.norm(force,axis=1).sum())
    checks["force_balance_relative"] = relative(np.linalg.norm(total.sum(axis=0)),load_scale)
    centre = points-points.mean(axis=0)
    span = float(np.ptp(points,axis=0).max())
    moment = float(np.sum(centre[:,0]*total[:,1]-centre[:,1]*total[:,0]))
    checks["moment_balance_relative"] = relative(abs(moment),span*load_scale)
    work = float(0.5*np.sum(u*force))
    checks["energy_relative"] = relative(abs(energy-work),max(abs(energy),abs(work)))
    if not all(math.isfinite(v) and v <= TOLERANCE for v in checks.values()):
        raise SolveError("Kratos native mechanics checks failed: " + str(checks))
    stress = np.asarray(stress)
    sx,sy,tau = stress.T
    vm = np.sqrt(np.maximum(0,sx*sx-sx*sy+sy*sy+3*tau*tau))
    from . import __version__
    warnings = ["Native Kratos small-displacement plane stress; uniform isotropic material and thickness.",
                "TRI3 stress/strain are native integration-point fields, not smoothed; check mesh convergence."]
    maximum = float(np.linalg.norm(u,axis=1).max())
    if maximum > 0.05*span: warnings.append("Displacement exceeds 5% of model span; linear assumptions may be invalid.")
    result = AnalysisResult(case_sha256=case_digest(c),case_name=c.name,backend="kratos",backend_version=VERSION,
        application_version=__version__,displacement_m=u.tolist(),reaction_n=reaction.tolist(),
        element_strain=np.asarray(strain).tolist(),element_stress_pa=stress.tolist(),element_von_mises_pa=vm.tolist(),
        max_displacement_m=maximum,max_von_mises_pa=float(vm.max()),strain_energy_j=energy,
        free_residual_relative=checks["free_equilibrium_relative"],force_balance_relative=checks["force_balance_relative"],
        moment_balance_relative=checks["moment_balance_relative"],warnings=warnings)
    return result,checks


def run_kratos(request, output="runs", *, python=None, timeout_s=120):
    c = validated_case(request)
    if not math.isfinite(timeout_s) or not 1 <= timeout_s <= 600:
        raise CaseError("Kratos timeout must be 1..600 seconds.")
    executable = runtime_python(python or os.environ.get("ANVIL_KRATOS_PYTHON") or sys.executable)
    folder = new_run(c,output,"kratos-structure")
    shutil.copyfile(Path(__file__).with_name("kratos_worker.py"),folder/"worker.py")
    report = {"kind":"kratos_structure_run","passed":False,"status":"failed","backend_version":VERSION,
        "request_sha256":case_digest(c),"native_solver_executed":False,"native_solver_completed":False,
        "worker_sha256":_hash(folder/"worker.py"),"python_sha256":_hash(executable),"tolerance_relative":TOLERANCE}
    try:
        _execute([str(executable),"-B",str(folder/"worker.py")],folder,timeout_s,"solve",solver_name="Kratos",
                 on_start=lambda: report.update(native_solver_executed=True),env_overrides={"OPENBLAS_NUM_THREADS":"1"})
        report["native_solver_completed"]=True
        result,checks=recover_kratos_result(c,json.loads(_bytes(folder/"native-result.json")))
        (folder/"result.json").write_text(result.model_dump_json(indent=2)+"\n",encoding="utf-8")
        report.update(passed=True,status="checks_passed",checks=checks)
        return folder,result,report
    except Exception as exc:
        report["error"]=str(exc)
        raise NativeCheckError(str(exc),folder) from exc
    finally:
        seal_run(folder,report)


def inspect_kratos_run(directory):
    root=Path(directory)
    report=json.loads(_bytes(root/"run.json",128*1024))
    if (root.is_symlink() or report.get("kind")!="kratos_structure_run" or report.get("passed") is not True
            or report.get("status")!="checks_passed" or report.get("backend_version")!=VERSION
            or report.get("native_solver_executed") is not True or report.get("native_solver_completed") is not True
            or report.get("tolerance_relative")!=TOLERANCE or report.get("oversize_artifacts")!=[]):
        raise CaseError("Select a passing native Kratos archive.")
    files=report.get("files",{})
    if not isinstance(files,dict) or not {"request.json","native-result.json","result.json","worker.py"} <= files.keys() or len(files)>32:
        raise CaseError("Incomplete Kratos archive.")
    total=0
    for name,digest in files.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*",name): raise CaseError("Unsafe Kratos archive path.")
        path=root/name
        raw=_bytes(path)
        total+=len(raw)
        if total>MAX_WORK_BYTES or _hash(path)!=digest: raise CaseError("Kratos checksum/size mismatch.")
    c=validated_case(json.loads(_bytes(root/"request.json")))
    if case_digest(c)!=report.get("request_sha256") or _hash(root/"worker.py")!=report.get("worker_sha256"):
        raise CaseError("Kratos request/source mismatch.")
    result,checks=recover_kratos_result(c,json.loads(_bytes(root/"native-result.json")))
    if (not _same(result.model_dump(),json.loads(_bytes(root/"result.json")),absolute=1e-12)
            or not _same(checks,report.get("checks"),absolute=1e-10)):
        raise CaseError("Kratos archive results do not reproduce.")
    return {"report":report,"result":result}
