"""Launch the ANVIL desktop, model checks or command line from this checkout."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


SOURCE = Path(__file__).resolve().parent / "structures" / "anvil" / "src"


def use_checkout():
    """Keep fresh Python workers and the desktop on the same ANVIL sources."""
    if not (SOURCE / "anvil" / "__init__.py").is_file():
        raise RuntimeError(f"Missing ANVIL sources under {SOURCE}")
    sys.path.insert(0, str(SOURCE))
    previous = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(SOURCE) + (os.pathsep + previous if previous else "")
    import anvil

    if Path(anvil.__file__).resolve().parent != SOURCE / "anvil":
        raise RuntimeError(f"ANVIL was imported from outside this checkout: {anvil.__file__}")
    return anvil


def check(anvil):
    """Exercise the bundled STEP and an analytical FEA case without opening a window."""
    import gmsh
    import numpy
    import OCP
    import pyccx
    import scipy
    from anvil.aircraft_presets import is_vulcan, vulcan_preview, write_vulcan
    from anvil.fitted_benchmark import benchmark
    from anvil.gui import AnvilWorkbench
    from anvil.solid_qt_ui import SolidWorkbench

    preview = vulcan_preview()
    with TemporaryDirectory(prefix="anvil-check-") as directory:
        if not preview["curves"] or not is_vulcan(write_vulcan(directory)):
            raise ValueError("Vulcan Rev 001 CAD and preview do not match")

    axial = benchmark(2, bending=False)
    if not math.isclose(axial["end_m"], 8e-6, rel_tol=1e-9) or not (
        axial["displacement_relative_l2"] < 1e-9
    ):
        raise ValueError("The 80 mm prism failed the uniform extension check")
    print(json.dumps({
        "anvil": anvil.__version__,
        "desktops": [SolidWorkbench.__name__, AnvilWorkbench.__name__],
        "gmsh": gmsh.__version__,
        "numpy": numpy.__version__,
        "scipy": scipy.__version__,
        "vulcan_step_sha256": preview["step_sha256"],
        "vulcan_preview_curves": len(preview["curves"]),
        "extension_m": axial["end_m"],
        "displacement_relative_l2": axial["displacement_relative_l2"],
        "external_solver_run": False,
    }, indent=2, allow_nan=False))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Start the ANVIL 3D structural workbench.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check the desktop, CAD and elastic prism.")
    mode.add_argument("--2d", dest="planar", action="store_true", help="Open the classic Tk desktop.")
    mode.add_argument("--version", action="store_true", help="Print the ANVIL version.")
    mode.add_argument("--cli", nargs=argparse.REMAINDER, help="Pass remaining arguments to the ANVIL CLI.")
    mode.add_argument("--valinor", nargs=argparse.REMAINDER, help="Transfer saved VALINOR models.")
    mode.add_argument("--open", type=Path, help="Open a VALINOR project browser or native model.")
    mode.add_argument("--valinor-live", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    try:
        anvil = use_checkout()
        if options.version:
            print(f"anvil {anvil.__version__}")
            return 0
        if options.check:
            return check(anvil)
        if options.valinor_live:
            from anvil.valinor_live import launch

            return launch()
        if options.open:
            if options.open.name == "printed.json":
                from anvil.solid_qt_ui import main as desktop
                return desktop([sys.argv[0], "--printed", str(options.open.absolute())])
            from anvil.valinor_launch import open_file

            return open_file(options.open)
        if options.valinor is not None:
            from anvil.valinor import main as exchange

            return exchange(options.valinor or ["--help"])
        if options.cli is not None:
            from anvil.cli import main as cli

            return cli(options.cli or ["--help"])
        if options.planar:
            from anvil.gui import main as classic

            return classic()
        from anvil.solid_qt_ui import main as desktop

        return desktop([sys.argv[0]])
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"ANVIL failed to start: {exc}", file=sys.stderr)
        if isinstance(exc, ImportError):
            print("See README.md for the Python packages required by this workflow.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
