"""Review physical preload, checked frequencies, modal mass and normalized shapes."""

from PySide6 import QtCore, QtWidgets as Q
from .modal_ui import _table, ModalParticipationDialog
from .prestressed_archives import read_prestressed_run


class PrestressedModalDialog(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent)
        self.loaded = loaded
        self.child_windows = []
        self.setWindowTitle("ANVIL | Checked prestressed modal results")
        self.resize(1220, 820)
        layout = Q.QVBoxLayout(self)
        result = loaded["result"]
        status = Q.QLabel(
            "Elastic preload and both perturbation stages replayed. Native tangent is positive definite.\n"
            f"Physical mesh mass: {result['mass_kg']:.9g} kg\nArchive: {loaded['directory']}"
        )
        status.setWordWrap(True)
        layout.addWidget(status)
        self.table = _table(
            [
                "Mode",
                "Frequency [Hz]",
                "Effective X [%]",
                "Effective Y [%]",
                "Effective Z [%]",
            ],
            [
                [
                    m["mode"],
                    m["frequency_hz"],
                    *[
                        "—" if f is None else f * 100
                        for f in m["effective_mass_fraction"]
                    ],
                ]
                for m in loaded["participation"]["modes"]
            ],
        )
        layout.addWidget(self.table, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        lines = [
            "Preload source SHA-256: " + loaded["report"]["preload_manifest_sha256"],
            "Effective fractions use the free-DOF reference mass; they are not fractions of the physical mesh mass.",
            "Limits: principal Green strain 0.01; elastic stress error 2e-4; repeated preload difference 2e-5.",
            "Tangent limits: scaled pivot > 1e-10; modal energy error 2e-4; action backward error 2e-6.",
        ]
        for title, checks in [
            ("Preload equilibrium", loaded["preload"]["result"]["checks"]),
            ("Elastic state", result["preload_checks"]),
            ("Tangent", result["tangent_checks"]),
            ("Eigenpairs", result["checks"]),
        ]:
            lines.append(title + ":")
            lines.extend(f"  {k}: {v:.9g}" for k, v in checks.items())
        for stage, checks in result["state_matches"].items():
            lines.append(
                f"{stage} repeated preload: maximum scaled difference {max(checks.values()):.9g}"
            )
        self.detail.setPlainText("\n".join(lines))
        layout.addWidget(self.detail, 2)
        warning = Q.QLabel("\n".join(result["warnings"]))
        warning.setWordWrap(True)
        layout.addWidget(warning)
        self.message = Q.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        for label, slot in [
            ("Review checked preload", self.open_preload),
            ("Review modal mass", self.open_mass),
            ("Review mode shapes", self.open_shapes),
            ("Export checked CSV", self.export_csv),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(label)
            button.clicked.connect(slot)
            actions.addWidget(button)

    def checked(self):
        return read_prestressed_run(
            self.loaded["directory"], expected_report=self.loaded["report"]
        )

    def open_preload(self):
        try:
            from .nonlinear_review import NonlinearReview
            from .nonlinear_review_ui import NonlinearReviewDialog

            loaded = self.checked()
            NonlinearReviewDialog(
                NonlinearReview(loaded["preload"]["directory"]), self
            ).exec()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL preload review refused", str(exc))

    def open_mass(self):
        try:
            ModalParticipationDialog(self.checked(), self).exec()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL mass review refused", str(exc))

    def open_shapes(self):
        try:
            from .solid_qt_ui import SolidWorkbench

            loaded = self.checked()
            window = SolidWorkbench()
            window.setParent(self, QtCore.Qt.WindowType.Window)
            window.load_eigen_review(loaded)
            self.child_windows.append(window)
            window.show()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL shape review refused", str(exc))

    def export_csv(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "CSV outside immutable prestressed run"
        )
        if not path:
            return
        try:
            from .eigen_archives import export_eigen_csv

            self.checked()
            self.message.setText(
                "Checked CSV exported to "
                + str(export_eigen_csv(self.loaded["directory"], path))
            )
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL prestressed export refused", str(exc))

    def done(self, result):
        for child in self.child_windows:
            child.close()
        super().done(result)


class PrestressedWorkbenchMixin:
    def run_prestressed_request_ui(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Run prepared prestressed modal request", "", "ANVIL request (*.json)"
        )
        if not path:
            return
        try:
            from .io import read_utf8_text
            from .prestressed_modal import PrestressedModalRequest

            request = PrestressedModalRequest.model_validate_json(read_utf8_text(path))
            source = None
            if request.source_manifest_sha256 is not None:
                source = Q.QFileDialog.getExistingDirectory(
                    self, "Select the exact bound nonlinear preload archive"
                )
                if not source:
                    return
            self.start_job(
                "prestressed-modal",
                request,
                executable=self.value("executable") or None,
                preload_directory=source,
            )
        except Exception as exc:
            self.error(exc)

    def run_prestressed_from_archive_ui(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "Select a checked elastic nonlinear preload archive"
        )
        if not path:
            return
        try:
            from .prestressed_modal import request_from_preload

            request = request_from_preload(
                path,
                density_kg_m3=float(self.value("density")),
                modes=int(self.value("eigenmodes")),
                timeout_s=float(self.value("eigentimeout")),
            )
            self.start_job(
                "prestressed-modal",
                request,
                executable=self.value("executable") or None,
                preload_directory=path,
            )
        except Exception as exc:
            self.error(exc)

    def open_prestressed_ui(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "Review checked prestressed modal archive"
        )
        if not path:
            return
        try:
            PrestressedModalDialog(read_prestressed_run(path), self).exec()
        except Exception as exc:
            self.error(exc)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Review checked prestressed modal results"
    )
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    loaded = read_prestressed_run(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = PrestressedModalDialog(loaded)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
