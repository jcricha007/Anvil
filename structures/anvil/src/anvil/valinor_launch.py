"""Open a model in its own native desktop, without replacing an existing editor."""

import argparse
import hashlib
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys

from .valinor_models import decode, read_bytes


PLANAR = {"plane_stress", "mesh_project", "planar_mesh"}
SOLIDS = {"solid3d", "solid_eigen", "solid_nonlinear", "structural_project", "solid_mesh"}


def _child(*args):
    return subprocess.Popen(
        [sys.executable, "-P", "-m", "anvil.valinor_launch", *args],
        stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def launch_browser():
    # Keep the Qt and Tk event loops in separate processes.
    if find_spec("PySide6") is None:
        raise ValueError("Install the workbench3d extra for the VALINOR browser.")
    return _child()


def launch_copy(path, summary):
    if summary["kind"] not in PLANAR | SOLIDS:
        raise ValueError("Use the corresponding ANVIL tool to open this input.")
    return _child(str(path), "--expected", summary["sha256"])


def show_solid(window, kind, model):
    """Populate a fresh workbench created without the default CAD."""
    if kind == "solid_eigen":
        window.load_eigen_model(model)
    elif kind == "solid_nonlinear":
        window.load_nonlinear_model(model)
    elif kind == "solid3d":
        window.display_static_model(model)
    elif kind == "solid_mesh":
        window.set_mesh(model)
    elif kind == "structural_project":
        window.set_mesh(model.mesh)
    else:
        raise ValueError("Select an editable ANVIL solid or structural project.")


def open_file(path=None, expected=None):
    path = Path(path).absolute() if path else None
    if path is None or path.suffix.lower() == ".valinor":
        from .valinor_ui import browse

        return browse(path)
    if path.suffix.lower() != ".json":
        raise ValueError("Choose a .valinor project or a native .json model.")
    raw = read_bytes(path)
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("The extracted model changed before opening.")
    kind, model = decode(raw)
    if kind in PLANAR:
        from .gui import main as classic

        return classic(initial=(kind, model))
    if kind not in SOLIDS:
        raise ValueError("Open this input from its corresponding ANVIL analysis tool.")
    from .solid_qt_ui import SolidWorkbench, Q
    from PySide6.QtCore import QTimer

    app = Q.QApplication.instance() or Q.QApplication([sys.argv[0]])
    window = SolidWorkbench(startup_preset=False)
    show_solid(window, kind, model)
    window.setWindowTitle("ANVIL | " + path.name)
    window.show()
    if kind == "structural_project":
        QTimer.singleShot(0, lambda: window.show_structural_editor(model))
    return app.exec()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?")
    parser.add_argument("--expected")
    args = parser.parse_args()
    try:
        return open_file(args.path, args.expected)
    except (OSError, ImportError, ValueError, RuntimeError) as exc:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication([sys.argv[0]])
        message = QMessageBox()
        message.setWindowTitle("ANVIL")
        message.setText("Could not open the project copy.")
        message.setDetailedText(str(exc))
        message.exec()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
