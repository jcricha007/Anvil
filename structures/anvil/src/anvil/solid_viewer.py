"""Optional PyVista/VTK review, isolated from the Tk event loop and core imports."""

import argparse, subprocess, sys
from pathlib import Path
import numpy as np
from .models import CaseError


def solid_grid(case, result=None):
    from importlib.metadata import version

    if version("pyvista") != "0.49.1" or version("vtk") != "9.7.1":
        raise CaseError(
            "Install the qualified viewer extra: PyVista 0.49.1 and VTK 9.7.1."
        )
    import pyvista as pv

    from .solids import SolidMesh
    mesh = case if isinstance(case, SolidMesh) else case.mesh
    cells = np.column_stack(
        [np.full(len(mesh.tetrahedra), 10), mesh.tetrahedra]
    ).ravel()
    grid = pv.UnstructuredGrid(
        cells,
        np.full(len(mesh.tetrahedra), pv.CellType.QUADRATIC_TETRA),
        np.asarray(mesh.nodes),
    )
    grid.point_data["node_id_zero_based"] = np.arange(len(mesh.nodes))
    grid.cell_data["element_id_zero_based"] = np.arange(len(mesh.tetrahedra))
    if result is not None:
        u = np.asarray(result["displacement_m"])
        grid["displacement_m"] = u
        for j, label in enumerate("xyz"):
            grid[f"u{label}_m"] = u[:, j]
        grid["displacement_magnitude_m"] = np.linalg.norm(u, axis=1)
        grid["reaction_n"] = np.asarray(result["reaction_n"])
        for j, label in enumerate(["xx", "yy", "zz", "xy", "yz", "zx"]):
            grid[f"nodal_s{label}_pa"] = np.asarray(result["nodal_stress_pa"])[:, j]
        grid["nodal_von_mises_pa"] = np.asarray(result["nodal_von_mises_pa"])
        for j, label in enumerate(["max", "mid", "min"]):
            grid[f"nodal_principal_{label}_pa"] = np.asarray(
                result["nodal_principal_pa"]
            )[:, j]
        # Explicit peak over native Gauss points, not an averaged cell stress.
        grid.cell_data["ip_peak_von_mises_pa"] = np.max(
            result["ip_von_mises_pa"], axis=1
        )
        for name, values in result.get("print_strength", {}).get("element_peaks", {}).items():
            grid.cell_data[name] = values
    return grid


def export_solid_vtu(directory, output):
    from .solid_archives import read_for_export

    loaded = read_for_export(directory)
    p = Path(output).resolve()
    src = loaded["directory"].resolve()
    if p == src or src in p.parents:
        raise CaseError("Export outside the immutable run directory.")
    if p.suffix.lower() != ".vtu" or p.exists():
        raise CaseError("Choose a new .vtu output path.")
    p.parent.mkdir(parents=True, exist_ok=True)
    grid = solid_grid(loaded["case"], loaded["result"])
    grid.save(p)
    return p


def launch_solid_viewer(directory, *, mesh=False):
    """The desktop owns only a process handle; VTK owns its separate event loop."""
    from importlib.metadata import version, PackageNotFoundError

    try:
        if version("pyvista") != "0.49.1" or version("vtk") != "9.7.1":
            raise CaseError("Install ANVIL with the qualified viewer extra.")
    except PackageNotFoundError as exc:
        raise CaseError("Install ANVIL with .[viewer] to launch 3D review.") from exc
    args = [sys.executable, "-m", "anvil.solid_viewer", str(Path(directory).resolve())]
    if mesh:
        args.append("--mesh")
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, shell=False)


def view(directory, *, mesh=False, screenshot=None):
    import pyvista as pv

    if mesh:
        from .solids import SolidMesh
        from .io import read_utf8_text

        m = SolidMesh.model_validate_json(read_utf8_text(Path(directory) / "mesh.json"))
        # Grid needs only the mesh, no analysis supports.
        from types import SimpleNamespace

        grid = solid_grid(SimpleNamespace(mesh=m))
        case = None
        result = None
    else:
        from .solid_archives import read_solid_run

        loaded = read_solid_run(directory)
        case = loaded["case"]
        result = loaded["result"]
        grid = solid_grid(case, result)
    plot = pv.Plotter(off_screen=screenshot is not None, window_size=(1200, 850))
    plot.set_background("#17232e")
    plot.add_axes()
    plot.show_grid()
    plot.add_text(
        "ANVIL | 3D solids | m, N, Pa\nNodal stress: extrapolated/averaged | Gauss peak: unaveraged",
        font_size=10,
    )
    state = {
        "field": "nodal_von_mises_pa" if result else None,
        "scale": 0.0,
        "mode": "solid",
    }
    original = grid.points.copy()

    def redraw():
        plot.clear_plane_widgets()
        for key in [
            "solid",
            "clipped",
            "section",
            "clipped-outline",
            "section-outline",
        ]:
            plot.remove_actor(key, render=False)
        grid.points = original + (
            np.asarray(result["displacement_m"]) * state["scale"] if result else 0
        )
        scalars = state["field"]
        if state["mode"] == "clip":
            plot.add_mesh_clip_plane(
                grid,
                name="clipped",
                scalars=scalars,
                normal="x",
                show_edges=True,
                cmap="turbo",
            )
        else:
            plot.add_mesh(
                grid,
                name="solid",
                scalars=scalars,
                show_edges=True,
                opacity=0.2 if state["mode"] == "section" else 1.0,
                cmap="turbo",
                scalar_bar_args={"title": scalars or "Mesh"},
            )
            if state["mode"] == "section":
                plot.add_mesh_slice(
                    grid, normal="x", scalars=scalars, name="section", cmap="turbo"
                )

        plot.render()

    redraw()
    if mesh:
        from .solids import FACES

        labels = []
        points = []
        for name, pairs in m.face_regions.items():
            if not name.startswith("face_"):
                continue
            ids = sorted(
                {m.tetrahedra[e][j] for e, f in pairs for j in FACES[f - 1][:3]}
            )
            labels.append(name)
            points.append(np.asarray(m.nodes)[ids].mean(axis=0))
        if points:
            plot.add_point_labels(points, labels, font_size=12, always_visible=True)
    if not screenshot:
        if result:
            fields = [
                "displacement_magnitude_m",
                "ux_m",
                "uy_m",
                "uz_m",
                "nodal_von_mises_pa",
                "nodal_sxx_pa",
                "nodal_syy_pa",
                "nodal_szz_pa",
                "nodal_sxy_pa",
                "nodal_syz_pa",
                "nodal_szx_pa",
                "nodal_principal_max_pa",
                "nodal_principal_mid_pa",
                "nodal_principal_min_pa",
                "ip_peak_von_mises_pa",
            ]

            def cycle():
                state["field"] = fields[
                    (fields.index(state["field"]) + 1) % len(fields)
                ]
                redraw()

            plot.add_key_event("f", cycle)
            maximum = float(np.linalg.norm(result["displacement_m"], axis=1).max())
            span = float(np.ptp(original, axis=0).max())
            limit = min(1e6, max(1.0, span / (10 * max(maximum, 1e-300))))

            def scale(value):
                state["scale"] = float(value)
                redraw()

            plot.add_slider_widget(
                scale,
                [0, limit],
                value=0,
                title="Deformation scale",
                pointa=(0.2, 0.1),
                pointb=(0.8, 0.1),
            )

        def set_mode(mode):
            state["mode"] = mode
            redraw()

        plot.add_key_event("c", lambda: set_mode("clip"))
        plot.add_key_event("s", lambda: set_mode("section"))
        plot.add_key_event("r", lambda: set_mode("solid"))

        # Probe chooses an actual input node; report coordinates/displacement/stress.
        def probe(point):
            i = grid.find_closest_point(point)
            text = f"Node {i} | xyz m: {original[i]}"
            if result:
                text += f'\nu m: {np.asarray(result["displacement_m"])[i]}\nnodal VM Pa: {result["nodal_von_mises_pa"][i]:.6g}'
            plot.add_text(text, name="probe", position="lower_left", font_size=10)

        plot.enable_surface_point_picking(
            callback=probe, show_point=True, left_clicking=False
        )
        plot.add_text(
            "F field | C draggable clip | S draggable section | R reset | Right-click probe\nMouse: rotate / pan / zoom. Deformation scale is visual only.",
            position="upper_right",
            font_size=9,
        )
    plot.view_isometric()
    plot.show(screenshot=str(screenshot) if screenshot else None)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory")
    p.add_argument("--mesh", action="store_true")
    p.add_argument("--screenshot", type=Path)
    a = p.parse_args()
    view(a.directory, mesh=a.mesh, screenshot=a.screenshot)
