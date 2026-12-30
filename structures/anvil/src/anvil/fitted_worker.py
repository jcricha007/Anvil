"""Use a fresh interpreter for OCC, Gmsh and sparse factorization."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .beam_archives import _bytes
from .mystran_native import _execute


def _resolution(view):
    data = view["preview"]["data"]
    return (data["audit"]["tetrahedra"], data["setup"].get("element_type") == "C3D10")


def compare(a, b):
    from .fitted_verification import refinement_step
    a, b = sorted((a, b), key=_resolution)
    left, right = a["preview"]["data"], b["preview"]["data"]
    x, y = dict(left["setup"]), dict(right["setup"])
    step = refinement_step(x, y)
    for key in ("size_mm", "element_type", "refinement", "skin_probe", "case_name", "focus"):
        x.pop(key, None)
        y.pop(key, None)
    # Earlier mechanical-only previews predate the optional flight field.
    x.setdefault("flight", None)
    y.setdefault("flight", None)
    for key in ("distributed_bearing", "distributed_bond"):
        x.setdefault(key, False)
        y.setdefault(key, False)

    def pressure(data):
        return [m["packet_sha256"] for m in data["audit"]["sources"].get("whisper", [])]

    if (x != y or pressure(left) != pressure(right)
            or "report" not in a or "report" not in b):
        raise ValueError("Compare two solved meshes of the same STEP, materials, connections and load case.")
    counts = [s["preview"]["data"]["audit"]["tetrahedra"] for s in (a, b)]
    if (counts[0] == counts[1]) != (step == "order"):
        raise ValueError("The smaller target size did not increase the tetrahedron count.")
    result = dict(cells=counts, step=step)
    for k in ("max_displacement_m", "peak_von_mises_pa"):
        values = [max(p[k] for p in s["report"]["parts"].values()) for s in (a, b)]
        result[k] = dict(coarse=values[0], fine=values[1],
                         change_over_fine=abs(values[1]-values[0])/values[1] if values[1] else None)
    return result


def execute(request, progress):
    from .fitted_study import prepare, study
    mode = request["mode"]
    if mode == "rebuild":
        from .fitted_identity import rebuild
        result = rebuild(request["directory"], request["output"], request["documents"],
                         pin=request["pin"], report=request["report"], progress=progress)
        return execute(dict(mode="review", directory=str(result["root"])), progress)
    if mode in ("save_study", "open_study"):
        from .valinor_study import save, restore
        options = {k: v for k, v in request.items() if k != "mode"}
        return (save if mode == "save_study" else restore)(**options)
    if mode == "preview":
        path, pin = prepare(request["kit"], request["setup"], request["output"], pressure_source=request.get("pressure_source"), progress=progress)
        return dict(directory=str(path), pin=pin)
    if mode == "refine_peak":
        from .fitted_adaptive import run
        return run(request, progress)
    if mode == "member_trends":
        from .fitted_strength import replay_three
        return dict(member_trends=replay_three(request, progress), pin=request["pin"], report=request["report"])
    if mode not in ("solve", "review", "compare", "verify", "crosscheck", "sensitivity", "contact", "program"):
        raise ValueError("Unknown fitted assembly operation.")
    root = Path(request["directory"])
    pin = request.get("pin")
    if mode == "solve" and not pin:
        raise ValueError("Review this load preview first.")
    verify = mode in ("verify", "crosscheck", "sensitivity", "contact", "program")
    value = study(root, solve_pin=pin if mode == "solve" else None, progress=progress,
                  include_operators=verify or mode == "compare")
    result = dict(directory=str(root), pin=value["preview"]["sha256"])
    if "report" in value:
        from .fitted_case import digest
        result["report"] = digest(json.loads(_bytes(root/"solution"/"report.json", 32*1024**2)))
    if verify or mode == "compare":
        if "report" not in value or (pin and result["pin"] != pin):
            raise ValueError("Select the original solved study to verify.")
        if request.get("report") and request["report"] != result["report"]:
            raise ValueError("Solution changed. Reopen before verifying.")
        from .fitted_verification import inspect, successive
        if mode == "program":
            from .fitted_program import run
            result["program"] = run(value, request, progress)
        elif mode == "compare":
            other = study(request["other"], progress=progress, include_operators=True)
            comp = result["comparison"] = compare(value, other)
            coarse, fine = sorted((value, other), key=_resolution)
            left = inspect(coarse)
            right = inspect(fine, {k: v["probe_m"] for k, v in left["members"].items()})
            comp["change"] = successive(left, right)
            comp["levels"] = [left, right]
        else:
            result["verification"] = inspect(value)
            if mode == "crosscheck":
                from .fitted_crosscheck import run
                result["crosscheck"] = run(value)
            if mode == "contact":
                from .fitted_contact import trial
                result["contact"] = trial(value, progress)
            if mode == "sensitivity":
                from .fitted_sensitivity import inspect as vary
                result["sensitivity"] = vary(value, progress=progress)
    return result


def isolated(request, cancel, *, runtime=None):
    with TemporaryDirectory(prefix="anvil-installed-") as tmp:
        folder = Path(tmp)
        (folder/"job.json").write_text(json.dumps(request, allow_nan=False), encoding="utf-8")
        env = {"OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS", "1")}
        if runtime:
            # Only the live UI may select a library. Never read a path from a retained case.
            env["ANVIL_MKL_RT"] = runtime
        _execute([sys.executable, "-m", "anvil.fitted_worker"], folder, 1200, "installed",
                 solver_name="ANVIL", cancel_event=cancel,
                 env_overrides=env)
        record = json.loads(_bytes(folder/"receipt.json"))
        if "error" in record:
            raise ValueError(record["error"])
        return record


if __name__ == "__main__":
    try:
        import gmsh  # Load the Gmsh runtime before OCC on Windows.
        answer = execute(json.loads(_bytes(Path("job.json"), 4*1024**2)), print)
    except Exception as exc:
        answer = dict(error=f"{type(exc).__name__} / {exc}")
    Path("receipt.json").write_text(json.dumps(answer, allow_nan=False), encoding="utf-8")
