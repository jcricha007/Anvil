"""Optional standalone 3D desktop launcher, independent of Tk and Qt imports."""

from importlib.metadata import version, PackageNotFoundError
import subprocess, sys
from .models import CaseError


def launch_workbench():
    problems = []
    for package, qualified in [
        ("PySide6-Essentials", "6.10.2"),
        ("pyvistaqt", "0.13.1"),
        ("pyvista", "0.49.1"),
        ("vtk", "9.7.1"),
    ]:
        try:
            installed = version(package)
        except PackageNotFoundError:
            problems.append(f"{package}=={qualified} (missing)")
        else:
            if installed != qualified:
                problems.append(f"{package}=={qualified} (installed {installed})")
    if problems:
        raise CaseError(
            f"ANVIL 3D desktop dependencies need attention in {sys.executable}:\n"
            + "\n".join(f"- {problem}" for problem in problems)
            + "\nInstall ANVIL with .[workbench3d] in this Python environment."
        )
    try:
        return subprocess.Popen(
            [sys.executable, "-m", "anvil.solid_qt_ui"],
            stdin=subprocess.DEVNULL,
            shell=False,
        )
    except OSError as exc:
        raise CaseError(
            f"Could not start the ANVIL 3D desktop using {sys.executable}: {exc}"
        ) from exc
