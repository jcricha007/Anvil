"""Compare face coverage and quadrature independently of tetrahedral refinement."""
import argparse
import json
from pathlib import Path

import numpy as np

from . import wing_fixture, wing_series
from .wing_reference import reference, solve


def section(view, name):
    """Integrate the outward (+Y) stress trace from the outboard elements at Y = 2 mm."""
    from .fitted_elasticity import gradients, lame
    from .solids import shape

    b = next(b for b in view["preview"]["data"]["bodies"] if b["name"] == name)
    ids = view["cells"][b["first"]:b["stop"]]
    x, u = view["x"], view["u"]
    y = x[ids[:, :4], 1]-.002
    mask = (np.sum(abs(y) < 1.e-11, axis=1) == 3) & (np.max(y, axis=1) > 1.e-11)
    ids, y = ids[mask], y[mask]
    g, _ = gradients(x, ids[:, :4])
    origin, size = np.asarray(wing_fixture.BLOCKS[name], float)*.001
    w, _, h = size
    centre = origin+size/2
    centre[1] = .002
    lam, mu = lame(view["operators"][0][name])
    force, moment, area = np.zeros(3), np.zeros(3), 0.
    for i in range(4):
        cells = ids[y[:, i] > 1.e-11]
        if not len(cells):
            continue
        linear = g[y[:, i] > 1.e-11]
        face = np.delete(np.arange(4), i)
        tri = x[cells[:, face]]
        a = .5*np.linalg.norm(np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0]), axis=1)
        area += float(a.sum())
        for rule in np.eye(3)/2+1/6:
            p = np.insert(rule, i, 0.)
            grad = shape(p)[1]@linear[:, 1:] if cells.shape[1] == 10 else linear
            d = u[cells].transpose(0, 2, 1)@grad
            traction = mu*(d[:, :, 1]+d[:, 1, :])
            traction[:, 1] += lam*np.trace(d, axis1=1, axis2=2)
            df = traction*(a/3)[:, None]
            force += df.sum(axis=0)
            moment += np.cross(rule@tri-centre, df).sum(axis=0)
    if not np.isclose(area, w*h, rtol=1.e-9, atol=1.e-14):
        raise ValueError("Section requires a complete, aligned plane at Y = 2 mm.")
    membrane = force[1]/area
    bending = 6*(abs(moment[0])/h+abs(moment[2])/w)/area
    return dict(area_mm2=area*1.e6, force_n=force.tolist(), moment_nm=moment.tolist(),
                membrane_pa=float(membrane), max_abs_linearized_pa=float(abs(membrane)+bending))


def patches(n):
    return {
        "Skin|Root": dict(centre_mm=[0., 0., 3.], normal_a="-Y", rectangle_mm=[8., 2.], divisions=n),
        "Spar|Root #1": dict(centre_mm=[0., 0., 0.], normal_a="-Y", radii_mm=[.5, .95], divisions=n),
        "Skin|Spar": dict(centre_mm=[0., 6., 2.], normal_a="-Z", rectangle_mm=[2., 12.], divisions=n),
        "Rib|Skin": dict(centre_mm=[0., 13., 2.], normal_a="+Z", rectangle_mm=[8., 2.], divisions=n),
    }


def run(root, case):
    root.mkdir(parents=True)
    pin = wing_fixture.kit(root/"kit")
    result = dict(case=case, strength="unqualified", orders={})
    for order in ("C3D4", "C3D10"):
        def trial(level, n):
            cfg = reference(pin, case, order, level)
            cfg["face_patches"] = patches(n)
            view = solve(root/"kit", root/order/f"L{level}-N{n}", cfg)
            return dict(wing_series.observe(view), sections={k: section(view, k) for k in ("Skin", "Spar")})
        rows = [trial(level, 16) for level in (1, 2, 3)]
        denser = trial(3, 32)
        if rows[-1]["mesh_sha256"] != denser["mesh_sha256"]:
            raise ValueError("Integration comparison requires a fixed mesh.")
        sensitivity = {}
        for key, entry in denser["sites"].items():
            previous = rows[-1]["sites"][key]["peak_pa"]
            sensitivity[key] = abs(entry["peak_pa"]/previous-1.) if previous else None
        result["orders"][order] = dict(levels=rows, diagnostics=wing_series.classify(rows),
                                       denser=denser, quadrature_change=sensitivity)
    (root/"faces.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--case", choices=["shear", "couple"], default="shear")
    args = parser.parse_args()
    for order, result in run(args.directory, args.case)["orders"].items():
        print(order, result["quadrature_change"])


if __name__ == "__main__":
    main()
