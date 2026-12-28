"""Upstream inventory is a roadmap, not a claim that every solver is usable."""

from importlib import metadata, resources
import json


def integration_inventory() -> list[dict]:
    entries = json.loads(
        resources.files("anvil")
        .joinpath("data/integrations.json")
        .read_text(encoding="utf-8")
    )
    for entry in entries:
        entry["available"] = False
        packages = {
            "meshio": ("meshio", "3.0.0"),
            "Trimesh": ("trimesh", "5.1.1"),
            "SolidsPy": ("solidspy", "1.1.0.post1"),
            "Gmsh": ("gmsh", "4.15.2"),
            "PyCCX": ("PyCCX", "0.2.0"),
            "PyVista": ("pyvista", "0.49.1"),
            "VTK": ("vtk", "9.7.1"),
            "PyVistaQt": ("pyvistaqt", "0.13.1"),
            "Qt for Python": ("PySide6-Essentials", "6.10.2"),
        }
        entry["installed_version"] = None
        if entry["status"] == "implemented" and entry["name"] in packages:
            package, qualified = packages[entry["name"]]
            try:
                entry["installed_version"] = metadata.version(package)
                entry["available"] = entry["installed_version"] == qualified
            except metadata.PackageNotFoundError:
                pass
            if entry["name"] != "SolidsPy":
                entry["availability_state"] = "package_only_native_not_probed"
        if entry["name"] in {"MYSTRANSolver", "elmerfem", "CalculiX"}:
            entry["availability_state"] = "not_probed"
    return entries
