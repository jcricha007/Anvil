"""Independent 1D solutions and exact-mesh checks for the 10 mm film slab."""
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from .beam_archives import _bytes, _json
from .fitted_environment import Environment, solve


def prepared(directory, expected):
    """Validate the exported recipe and compare every native input to a fresh rendering."""
    from .io import case_digest
    from .thermal_solids import SolidThermalCase
    from .thermal_solid_meshing import validate_thermal_bar_case
    from .thermal_solid_native import elmer_solid_input_files
    from .fitted_thermal_check import elmer_request
    root = Path(directory)
    if root.is_symlink() or not root.is_dir() or root.is_junction():
        raise ValueError("Select a regular prepared slab folder.")
    inventory = set()
    for p in root.rglob("*"):
        if p.is_symlink() or p.is_junction():
            raise ValueError("Linked prepared input.")
        if p.is_dir() and p.relative_to(root).as_posix() not in ("native", "native/mesh"):
            raise ValueError("Unexpected prepared subdirectory.")
        if p.is_file():
            inventory.add(p.relative_to(root).as_posix())
    report = _json(_bytes(root/"run.json", 65536), "run.json")
    request = _bytes(root/"request.json", 4*1024**2)
    case = SolidThermalCase.model_validate_json(request)
    if (case_digest(case) != expected or report.get("request_sha256") != expected
            or report.get("kind") != "steady_thermal_solid_input" or report.get("status") != "export_only"
            or report.get("passed") is not False or report.get("native_solver_executed") is not False
            or report.get("oversize_artifacts") != []):
        raise ValueError("Prepared slab identity or status changed.")
    validate_thermal_bar_case(elmer_request(), case)
    files = {"request.json": sha256(request).hexdigest()}
    for key, value in elmer_solid_input_files(case).items():
        name = "native/"+key
        raw = _bytes(root/name, 4*1024**2)
        if raw != value.encode("ascii"):
            raise ValueError("Native input differs from the prepared slab recipe.")
        files[name] = sha256(raw).hexdigest()
    if files != report.get("files") or inventory != set(files) | {"run.json"}:
        raise ValueError("Prepared slab inventory changed.")
    return case


def transient(x_m, seconds, *, increments=None):
    """Fourier expansion about 315 + 5s, s in [-1,1]. Equal films, unequal ambients."""
    if not .25 <= seconds <= 10.:
        raise ValueError("Compare this truncated series between 0.25 and 10 seconds.")
    s = (np.asarray(x_m)-.005)/.005
    result = 315.+5.*s
    if increments is not None and increments < 4:
        raise ValueError("Use at least four backward Euler steps.")

    def decay(beta):
        a = .8*seconds*beta**2
        return np.exp(-a) if increments is None else np.exp(-increments*np.log1p(a/increments))

    # k=20, rho*cp=1e6, h=2000. Bi = 0.5 and Fo = 0.8 t for the half thickness.
    for i in range(24):
        a, b, c = np.pi*i, np.pi*(i+.5), np.pi*(i+1)
        even = brentq(lambda v: v*np.sin(v)-.5*np.cos(v), a, b)
        odd = brentq(lambda v: v*np.cos(v)+.5*np.sin(v), b, c)
        u = -30.*np.sin(even)/even/(1.+np.sinc(2.*even/np.pi))
        v = -10.*(np.sin(odd)-odd*np.cos(odd))/odd**2/(1.-np.sinc(2.*odd/np.pi))
        result += u*np.cos(even*s)*decay(even)
        result += v*np.sin(odd*s)*decay(odd)
    return result


def radiating(x_m):
    """Independent scalar boundary balance with a linear temperature through the wall."""
    def loss(t, air):
        return 2000.*(t-air)+.8*5.670374419e-8*(t**4-air**4)
    def imbalance(cold):
        q = loss(cold, 300.)
        return q+loss(cold+q*.01/20., 330.)
    left = brentq(imbalance, 300., 330.)
    return left+loss(left, 300.)*np.asarray(x_m)/20.


def benchmarks():
    from .fitted_thermal_check import slab, inputs
    records = {}
    for order in (4, 10):
        view = slab(order, 2)
        x = view["x"][:, 0]
        cfg = inputs()
        for face in cfg["surfaces"]:
            face["emissivity"] = .8
        field, _, _, steady = next(solve(view, Environment.model_validate(cfg), lambda _: None))
        radiation = float(np.max(abs(field-radiating(x))))
        if not radiation < 1.e-6:
            raise ValueError("Radiating slab differs from the scalar boundary solution.")
        errors = []
        for steps in (4, 8, 16, 32):
            cfg = Environment.model_validate(dict(inputs(), steps=steps, step_s=1./steps))
            closure = 0.
            for field, _, _, audit in solve(view, cfg, lambda _: None):
                closure = max(closure, abs(audit["closure_w"]))
            continuum = transient(x, 1.)
            discrete = transient(x, 1., increments=steps)
            errors.append(dict(steps=steps, step_s=cfg.step_s, max_closure_w=closure,
                               temporal_error_k=float(np.max(abs(discrete-continuum))),
                               max_error_k=float(np.max(abs(field-continuum)))))
        spatial = []
        for divisions in ((2, 4, 8) if order == 4 else (1, 2, 4)):
            if divisions == 2:
                grid, values = view, field
            else:
                grid = slab(order, divisions)
                for values, _, _, _ in solve(grid, cfg, lambda _: None):
                    pass
            positions = grid["x"][:, 0]
            error = float(np.max(abs(values-transient(positions, 1.))))
            space = float(np.max(abs(values-transient(positions, 1., increments=cfg.steps))))
            spatial.append(dict(divisions=divisions, nodes=len(positions), spatial_error_k=space, max_error_k=error))
        records[f"C3D{order}"] = dict(radiation_max_error_k=radiation, steady_closure_w=steady["closure_w"],
                                     transient_one_second=errors, fixed_32_steps=spatial)
    return records
