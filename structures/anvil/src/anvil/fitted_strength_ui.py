"""Member-level yield and mesh review for the installed assembly dialog."""
import json
from pathlib import Path

from PySide6 import QtCore, QtWidgets as Q

from .beam_archives import _bytes
from .fitted_strength import Allowable, Criteria, assess, report
from .solid_workspace_ui import label


class StrengthPage(Q.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        layout = Q.QVBoxLayout(self)
        layout.addWidget(label("Isotropic yield screening only. Select a member to enter a reviewed limit. "
                               "A positive margin can still be mesh-sensitive."))
        settings = Q.QHBoxLayout()
        self.factor = Q.QDoubleSpinBox()
        self.factor.setRange(1., 1000.)
        self.factor.setDecimals(3)
        self.factor.setSingleStep(.1)
        self.tolerance = Q.QDoubleSpinBox()
        self.tolerance.setRange(.01, 100.)
        self.tolerance.setSuffix(" %")
        for title, field in (("Safety factor", self.factor), ("Change limit", self.tolerance)):
            settings.addWidget(Q.QLabel(title))
            settings.addWidget(field)
            field.valueChanged.connect(self.update_results)
        layout.addLayout(settings)
        self.summary = label("", "readout")
        layout.addWidget(self.summary)
        self.table = Q.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Member", "VM [MPa]", "Margin", "Mesh"])
        self.table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(Q.QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, Q.QHeaderView.Stretch)
        self.table.currentCellChanged.connect(self.selection)
        self.table.cellDoubleClicked.connect(self.locate)
        layout.addWidget(self.table, 3)
        form = Q.QFormLayout()
        self.limit = Q.QLineEdit()
        self.limit.setPlaceholderText("No allowable")
        self.basis = Q.QLineEdit()
        self.basis.setMaxLength(240)
        self.basis.setPlaceholderText("Data sheet, revision and condition")
        form.addRow("Yield [MPa]", self.limit)
        form.addRow("Source", self.basis)
        layout.addLayout(form)
        actions = Q.QHBoxLayout()
        for title, fn in (("Apply", self.apply_limit), ("FOUNDRY yield", self.import_yield), ("Clear", self.clear_limit),
                          ("Show stress", self.locate), ("Lowest margin", self.lowest)):
            actions.addWidget(owner.button(title, fn))
        layout.addLayout(actions)
        self.detail = Q.QPlainTextEdit()
        self.detail.setMinimumHeight(188)
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 2)
        tools = Q.QHBoxLayout()
        for title, fn in (("Check 3 meshes...", self.compare), ("Load limits...", self.restore),
                          ("Save report...", self.save)):
            tools.addWidget(owner.button(title, fn))
        layout.addLayout(tools)
        self.reset()

    def reset(self, review=None):
        self.review = None
        self.levels = None
        self.limits = {}
        self.rows = {}
        self.factor.setValue(1.)
        self.tolerance.setValue(5.)
        self.table.setRowCount(0)
        self.limit.clear()
        self.basis.clear()
        self.detail.clear()
        self.summary.setText("Solve or reopen a study to review strength.")
        self.setEnabled(bool(review))
        if review:
            self.review = review
            parts = review["parts"]
            names = sorted(parts, key=lambda name: -parts[name]["peak_von_mises_pa"])
            self.table.setRowCount(len(names))
            for i, name in enumerate(names):
                for j in range(4):
                    self.table.setItem(i, j, Q.QTableWidgetItem(name if j == 0 else ""))
                self.table.item(i, 0).setToolTip(name)
            self.update_results()
            self.table.setCurrentCell(0, 0)

    def selected(self):
        i = self.table.currentRow()
        return self.table.item(i, 0).text() if i >= 0 else None

    def criteria(self):
        return Criteria(safety_factor=self.factor.value(), tolerance_percent=self.tolerance.value(),
                        allowables=self.limits)

    def selection(self, *_):
        if self.review and (name := self.selected()):
            limit = self.limits.get(name)
            self.limit.setText(str(limit.yield_mpa) if limit else "")
            self.basis.setText(limit.basis if limit else "")
            self.describe(name)

    def import_yield(self):
        from .fitted_strength import foundry_limit
        if self.review and (name := self.selected()):
            try:
                self.limits[name] = foundry_limit(self.review.get("card_evidence", {}).get(name, {}))
            except ValueError as exc:
                self.owner.status.setText(str(exc))
                return
            self.selection()
            self.update_results()

    def apply_limit(self):
        name = self.selected()
        if name:
            try:
                value = Allowable(yield_mpa=float(self.limit.text()), basis=self.basis.text())
                proposed = dict(self.limits)
                proposed[name] = value
                settings = self.criteria()
                settings.allowables = proposed
                assess(self.review["parts"], settings, evidence=self.review.get("card_evidence"))
            except ValueError:
                self.owner.status.setText("Enter a finite positive yield stress in MPa and its source.")
                return
            self.limits = proposed
            self.selection()
            self.update_results()
            self.owner.status.setText("Applied the yield limit to "+name+" for this review.")

    def clear_limit(self):
        self.limits.pop(self.selected(), None)
        self.update_results()
        self.selection()

    def update_results(self, *_):
        if not self.review:
            return
        self.rows = assess(self.review["parts"], self.criteria(), self.levels, evidence=self.review.get("card_evidence"))
        for i in range(self.table.rowCount()):
            row = self.rows[self.table.item(i, 0).text()]
            self.table.item(i, 1).setText(f'{row["peak_von_mises_pa"]*1.e-6:.5g}')
            margin = row["margin"]
            self.table.item(i, 2).setText(f"{margin:+.4g}" if margin is not None else "—")
            self.table.item(i, 2).setToolTip(row["yield_status"])
            self.table.item(i, 3).setText(row["mesh"]["status"] if self.levels else "—")
        over = sum(row["yield_status"] == "Over limit" for row in self.rows.values())
        missing = sum(row["margin"] is None for row in self.rows.values())
        mesh = "No mesh series"
        if self.levels:
            count = sum(bool(row["mesh"]["issues"]) for row in self.rows.values())
            mesh = f"{count} flagged for mesh review"
        self.summary.setText(f"Sizing on hold  /  {over} over limit   /   {missing} without a margin   /   {mesh}")
        if name := self.selected():
            self.describe(name)

    def describe(self, name):
        row = self.rows[name]
        limit = self.limits.get(name)
        lines = [row["sizing"]+" / "+", ".join(row["holds"]), name+"   /   "+self.review["cards"][name]["name"],
                 f'{row["yield_status"]}   |   peak displacement {row["max_displacement_m"]*1000:.5g} mm']
        if "peak_centre_m" in row:
            lines.append("Peak cell XYZ [mm]   "+", ".join(f"{v*1000:.5g}" for v in row["peak_centre_m"]))
        if limit:
            lines.append(f"Applied yield {limit.yield_mpa:g} MPa   /   {limit.basis}")
        if not self.levels:
            lines.append("Open the finest study and choose two coarser solutions to check changes.")
        else:
            result = row["mesh"]
            lines.append("Cells / peak stress [MPa] / displacement [mm]")
            for level in self.levels:
                p = level["members"][name]
                lines.append(f'{p["cells"]:,}   /   {p["peak_von_mises_pa"]*1.e-6:.5g}   /   '
                             f'{p["max_displacement_m"]*1.e3:.5g}')
            for change in result["changes_relative_to_finer"]:
                fields = [f"{change[k]:.2%}" if change[k] is not None else "n/a"
                          for k in ("peak_von_mises_pa", "max_displacement_m")]
                lines.append("Stress / motion change    "+" / ".join(fields)+
                             f'    peak shift {change["peak_shift_m"]*1000:.4g} mm')
            lines.append(", ".join(result["issues"]) or "Stable under the selected checks only.")
        self.detail.setPlainText("\n".join(lines))

    def locate(self, *_):
        if name := self.selected():
            self.owner.field.setCurrentText("von Mises [MPa]")
            self.owner.member.setCurrentIndex(self.owner.member.findData(name))

    def lowest(self):
        available = [(row["margin"], name) for name, row in self.rows.items() if row["margin"] is not None]
        if not available:
            self.owner.status.setText("No numerical yield margins. Apply a limit to a loaded member.")
            return
        name = min(available)[1]
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).text() == name:
                self.table.setCurrentCell(i, 0)
                self.locate()
                break

    def compare(self):
        paths = {}
        for key, title in (("coarse", "Select the coarsest solved study"), ("middle", "Select the middle solved study")):
            path = Q.QFileDialog.getExistingDirectory(self, title)
            if not path:
                return
            paths[key] = path
        self.levels = None
        self.update_results()
        self.owner.verify("member_trends", **paths)

    def accept_trends(self, receipt):
        if not self.review or any(receipt[k] != self.review[k] for k in ("pin", "report")):
            raise ValueError("The reviewed solution changed.")
        levels = receipt["member_trends"]
        report(self.review, self.criteria(), levels)
        self.levels = levels
        self.update_results()

    def save(self):
        if self.limit.isModified() or self.basis.isModified():
            self.owner.status.setText("Apply or clear the edited member limit before saving.")
            return
        path, _ = Q.QFileDialog.getSaveFileName(self, "New strength report", "strength.json", "JSON (*.json)")
        if path:
            try:
                target = Path(path)
                if target.resolve().is_relative_to(Path(self.review["directory"]).resolve()):
                    raise ValueError("Save outside the retained study.")
                data = report(self.review, self.criteria(), self.levels)
                with target.open("x", encoding="utf-8") as f:
                    json.dump(data, f, allow_nan=False, indent=2)
                self.owner.status.setText("Saved applied limits and member results to "+path)
            except (ValueError, OSError) as exc:
                self.owner.status.setText(str(exc))

    def restore(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, "Read limits for this solution", "", "JSON (*.json)")
        if path:
            try:
                data = json.loads(_bytes(Path(path), 16*1024**2))
                if (not isinstance(data, dict) or data.get("format") != "anvil-installed-strength-v1"
                        or data.get("preview_sha256") != self.review["pin"]
                        or data.get("solution_sha256") != self.review["report"]):
                    raise ValueError("Select a strength report for this solved study.")
                settings = Criteria.model_validate(data.get("criteria"))
                assess(self.review["parts"], settings, evidence=self.review.get("card_evidence"))
                if (not 1. <= settings.safety_factor <= self.factor.maximum()
                        or round(settings.safety_factor, 3) != settings.safety_factor
                        or round(settings.tolerance_percent, 2) != settings.tolerance_percent
                        or settings.tolerance_percent < self.tolerance.minimum()):
                    raise ValueError("Factor or change limit is outside the editor range.")
                self.limits = settings.allowables
                self.factor.setValue(settings.safety_factor)
                self.tolerance.setValue(settings.tolerance_percent)
                self.update_results()
                self.selection()
                self.owner.status.setText("Loaded criteria only. Results are computed from the current solution.")
            except (ValueError, OSError) as exc:
                self.owner.status.setText(str(exc)[:500])
