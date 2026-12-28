"""Installed-frame accelerations and an independent force and moment budget."""
import numpy as np

STANDARD_G = 9.80665


def acceleration(vector):
    xyz = np.asarray(vector, dtype=float)
    if xyz.shape != (3,) or not np.isfinite(xyz).all():
        raise ValueError("Enter three finite acceleration components.")
    return xyz


def vertical_frame(gravity, frame, factor):
    """Positive n means apparent loading along installed -Z. Keep X and Y."""
    if not np.isfinite(factor):
        raise ValueError("Enter a finite vertical load factor.")
    x, y, _ = acceleration(frame)
    return float(x), float(y), float(acceleration(gravity)[2] + STANDARD_G*factor)


def budget(setup, masses, centres, sources, total):
    """Integrate each source about the selected origin before nodal assembly."""
    rows = []
    gravity = acceleration(setup.gravity)
    frame = acceleration(setup.frame)
    origin = np.asarray(setup.origin_m)

    def distributed(label, items):
        force, moment = np.zeros(3), np.zeros(3)
        for cg, f in items:
            force += f
            moment += np.cross(cg-origin, f)
        rows.append(dict(label=label, force_n=force.tolist(), moment_nm=moment.tolist()))

    distributed("Structure gravity", ((centres[k], m*gravity) for k, m in masses.items()))
    distributed("Structure inertia", ((centres[k], -m*frame) for k, m in masses.items()))
    for key, force in setup.forces_n.items():
        distributed("Member / "+key, [(centres[key], force)])
    for item in sources.get("equipment", {}).get("applied", []):
        distributed("Equipment / "+item["name"],
                    [(np.asarray(item["cg_m"]), item["mass_kg"]*(gravity-frame))])
    for wall in sources.get("whisper", []):
        rows.append(dict(label="WHISPER / "+wall["marker"], **wall["source"]))

    rows.extend(sources.get("events", []))
    if "relief" in sources:
        rows.append(dict(label="Inertial relief", **{k: sources["relief"][k] for k in ("force_n", "moment_nm")}))
    errors = {}
    for key in ("force_n", "moment_nm"):
        parts = np.array([row[key] for row in rows])
        residual = float(np.linalg.norm(parts.sum(axis=0)-total[key]))
        scale = float(np.linalg.norm(parts, axis=1).sum())
        if not np.isfinite([residual, scale]).all() or residual > 1.e-9*scale+1.e-9:
            raise ValueError("Installed load budget disagrees with assembled "+key+".")
        errors[key] = residual
    return dict(effective_m_s2=(gravity-frame).tolist(), rows=rows, absolute_error=errors)


def describe(case, audit):
    def vector(values):
        return ", ".join(f"{v:.6g}" for v in values)

    lines = ["Load case    "+(case.case_name or "Installed assembly")]
    effective = np.subtract(case.gravity, case.frame)
    lines.append(f"Gravity minus frame [m/s²]    {vector(effective)}    "
                 f"vertical factor {-effective[2]/STANDARD_G:.5g} g (-Z)")
    relief = audit["sources"].get("relief")
    if relief:
        lines[-1] = "Free flight   /   external loads and gravity before inertia relief"
        lines += ["Mass centre [m]    "+vector(relief["cg_m"]),
                  "Linear acceleration [m/s²]    "+vector(relief["acceleration_m_s2"]),
                  "Angular acceleration [rad/s²]    "+vector(relief["angular_rad_s2"])]
    if "load_budget" in audit["sources"]:
        lines.append("Source    |    force XYZ [N]    |    moment XYZ [N m] about "+vector(case.origin_m)+" m")
        for row in audit["sources"]["load_budget"]["rows"]:
            lines.append(f'{row["label"]}    |    {vector(row["force_n"])}    |    {vector(row["moment_nm"])}')
        errors = audit["sources"]["load_budget"]["absolute_error"]
        lines.append(f'Assembly difference    {errors["force_n"]:.3g} N    {errors["moment_nm"]:.3g} N m')
    return lines
