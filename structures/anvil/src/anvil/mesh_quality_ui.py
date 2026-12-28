"""Inspect cell quality on the reference C3D10 mesh."""

import argparse
from pathlib import Path
import numpy as np
from PySide6 import QtWidgets as Q
from pyvistaqt import QtInteractor
from .mesh_quality import FIELDS, mesh_quality, export_quality_csv
from .mesh_refinement import read_refined_mesh
from .solid_viewer import solid_grid
from .models import CaseError
from .nonlinear_archives import _outside


class MeshQualityDialog(Q.QDialog):
    def __init__(self, mesh, parent=None, *, archive=None, evidence=None):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | C3D10 mesh quality")
        self.resize(1180, 800)
        self.archive = Path(archive) if archive else None
        self.quality = evidence["quality"] if evidence else mesh_quality(mesh)
        self.grid = solid_grid(mesh)
        for key, values in self.quality["fields"].items():
            self.grid.cell_data[key] = values
        layout = Q.QVBoxLayout(self)
        info = f"{self.quality['elements']} C3D10 elements / {self.quality['nodes']} nodes | Volume {self.quality['volume_m3']:.9g} m³"
        if evidence:
            region = mesh.provenance["refinement"]["region"]
            opposite = region[0] + ("max" if region.endswith("min") else "min")
            info += "\n" + "   ".join(
                f"{r}: {evidence['faces'][r]['facets']} facets, median area {evidence['faces'][r]['median_facet_area_m2']:.6g} m²"
                for r in [region, opposite]
            )
        layout.addWidget(Q.QLabel(info))
        bar = Q.QHBoxLayout()
        layout.addLayout(bar)
        self.metric_selector = Q.QComboBox()
        bar.addWidget(self.metric_selector)
        for key, title in FIELDS.items():
            self.metric_selector.addItem(title, key)
        btn = Q.QPushButton("Fit / iso")
        btn.clicked.connect(self.fit)
        bar.addWidget(btn)
        self.summary = Q.QLabel()
        layout.addWidget(self.summary)
        body = Q.QHBoxLayout()
        layout.addLayout(body, 1)
        self.table = Q.QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["Element (0-based)", "Value"])
        self.table.setSelectionBehavior(
            Q.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMaximumWidth(265)
        body.addWidget(self.table)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        body.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#10212b")
        self.plotter.add_axes()
        self.caption = Q.QLabel(
            "Mean ratio measures corner shape (regular tetrahedron = 1). The normalized Jacobian samples the quadratic map at 15 locations. These are geometry diagnostics; solution accuracy requires a response study."
        )
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        save = Q.QPushButton("Export all element values to CSV")
        save.clicked.connect(self.export_csv)
        actions.addWidget(save)
        close = Q.QPushButton("Close")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        self.table.currentCellChanged.connect(self.highlight)
        self.metric_selector.currentIndexChanged.connect(self.draw)
        self.draw()
        self.fit()

    def draw(self, *_):
        key = self.metric_selector.currentData()
        values = np.asarray(self.quality["fields"][key])
        stats = self.quality["statistics"][key]
        self.summary.setText(
            f"Min {stats['minimum']:.8g}   Median {stats['median']:.8g}   Max {stats['maximum']:.8g}   |   Select from the 25 lowest values to highlight an element."
        )
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(min(25, len(values)))
        for i, e in enumerate(np.argsort(values, kind="stable")[:25]):
            self.table.setItem(i, 0, Q.QTableWidgetItem(str(e)))
            self.table.setItem(i, 1, Q.QTableWidgetItem(f"{values[e]:.9g}"))
        self.table.setCurrentCell(0, 0)
        self.table.blockSignals(False)
        lo, hi = stats["minimum"], stats["maximum"]
        opts = dict(
            cmap="viridis",
            scalar_bar_args=dict(title=self.metric_selector.currentText(), color="white"),
        )
        if hi - lo <= 1e-9 * max(abs(lo), abs(hi), 1e-300):
            mid = (hi + lo) / 2
            pad = max(abs(mid) * 1e-6, 1e-12)
            opts.update(
                cmap=["#41b6c4"],
                n_colors=1,
                clim=(mid - pad, mid + pad),
                annotations={mid: f"{mid:.8g}"},
            )
            opts["scalar_bar_args"]["n_labels"] = 0
        self.plotter.remove_actor("mesh", render=False)
        self.plotter.add_mesh(
            self.grid,
            scalars=key,
            preference="cell",
            show_edges=True,
            opacity=0.77,
            name="mesh",
            reset_camera=False,
            **opts,
        )
        self.highlight()

    def highlight(self, *_):
        row = self.table.currentRow()
        if row < 0:
            return
        e = int(self.table.item(row, 0).text())
        self.highlighted_element = e
        cell = self.grid.extract_cells([e])
        self.plotter.add_mesh(
            cell,
            style="wireframe",
            color="#ffad42",
            line_width=4,
            name="selected",
            scalars=None,
            show_scalar_bar=False,
            reset_camera=False,
        )
        self.plotter.render()

    def fit(self):
        self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.plotter.render()

    def export_csv(self):
        file, _ = Q.QFileDialog.getSaveFileName(
            self,
            "Export new quality CSV outside the mesh archive",
            "mesh-quality.csv",
            "CSV (*.csv)",
        )
        if not file:
            return
        try:
            path = Path(file)
            if self.archive:
                path = _outside(self.archive, path)
                _, evidence = read_refined_mesh(self.archive)
                if evidence["quality"]["mesh_sha256"] != self.quality["mesh_sha256"]:
                    raise CaseError("Mesh changed since review; reopen the archive.")
            self.caption.setText(
                "Exported " + str(export_quality_csv(self.quality, path))
            )
        except (OSError, ValueError) as exc:
            self.caption.setText(str(exc))

    def done(self, result):
        self.plotter.close()
        super().done(result)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    mesh, evidence = read_refined_mesh(args.archive)
    _app = Q.QApplication.instance() or Q.QApplication([])
    dialog = MeshQualityDialog(mesh, archive=args.archive, evidence=evidence)
    dialog.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
