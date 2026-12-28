"""Review the static mass inventory separately from structural material cards."""
import numpy as np
from PySide6 import QtWidgets as Q

from .fitted_equipment import OTHER, Attachment, Mount, MountGroup, Review, patches, validate_review
from .solid_workspace_ui import label


def _xyz(values):
    return ", ".join(str(v) for v in values)


class ExtraSupports(Q.QWidget):
    """Additional springs share one equipment resultant, independent of mesh density."""
    def __init__(self, members, invalidate):
        super().__init__()
        self.members = members
        self.invalidate = invalidate
        self.rows = []
        self.box = Q.QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.details = Q.QWidget()
        self.form = Q.QFormLayout(self.details)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.first = Q.QLineEdit()
        self.first.textChanged.connect(invalidate)
        self.form.addRow("First patch [N/m]", self.first)
        self.form.addRow(label("Enter total isotropic stiffness per patch. Load sharing assumes a rigid item "
                               "and fixed spring bases. Airframe motion does not redistribute this load."))
        self.box.addWidget(self.details)
        self.details.hide()
        self.add = Q.QPushButton("Add another attachment")
        self.add.clicked.connect(lambda: self.append())
        self.box.addWidget(self.add)

    def append(self, patch=None):
        group = Q.QGroupBox("Additional attachment")
        form = Q.QFormLayout(group)
        member = Q.QComboBox()
        member.addItems(self.members)
        member.setCurrentIndex(-1)
        centre, radius, stiffness = Q.QLineEdit(), Q.QLineEdit(), Q.QLineEdit()
        if patch:
            member.setCurrentText(patch.part)
            centre.setText(_xyz(patch.centre_mm))
            radius.setText(str(patch.radius_mm))
            stiffness.setText(str(patch.stiffness_n_m))
        member.currentIndexChanged.connect(self.invalidate)
        form.addRow("Load into", member)
        for title, field in (("Centre XYZ [mm]", centre), ("Radius [mm]", radius),
                             ("Total [N/m]", stiffness)):
            field.textChanged.connect(self.invalidate)
            form.addRow(title, field)
        remove = Q.QPushButton("Remove attachment")
        form.addRow(remove)
        row = member, centre, radius, stiffness

        def drop():
            self.rows.remove(row)
            self.box.removeWidget(group)
            group.hide()
            group.deleteLater()
            self.details.setVisible(bool(self.rows))
            self.add.setEnabled(True)
            self.invalidate()

        remove.clicked.connect(drop)
        self.rows.append(row)
        self.box.insertWidget(self.box.count()-1, group)
        self.add.setEnabled(len(self.rows) < 11)
        self.details.show()
        self.invalidate()

    def value(self, first):
        if not self.rows:
            return first
        entries = [Attachment(**first.model_dump(), stiffness_n_m=float(self.first.text()))]
        for member, centre, radius, stiffness in self.rows:
            entries.append(Attachment(part=member.currentText(), radius_mm=float(radius.text()),
                centre_mm=tuple(map(float, centre.text().replace(",", " ").split())),
                stiffness_n_m=float(stiffness.text())))
        return MountGroup(patches=entries)


class EquipmentPage(Q.QScrollArea):
    def __init__(self, invalidate):
        super().__init__()
        self.invalidate = invalidate
        self.setWidgetResizable(True)
        content = Q.QWidget()
        self.setWidget(content)
        box = Q.QVBoxLayout(content)
        self.summary = label("Open a HELIX STEP kit on Study.", "readout")
        box.addWidget(self.summary)
        self.cuts = label("")
        self.nominal = Q.QCheckBox("I accept the uncut skins for this study")
        self.nominal.toggled.connect(invalidate)
        box.addWidget(self.cuts)
        box.addWidget(self.nominal)
        self.systems = Q.QCheckBox()
        self.systems.toggled.connect(invalidate)
        box.addWidget(self.systems)
        self.systems.hide()
        self.note = label("Select attachments per item or exclude its mass. The sphere selects surface nodes "
                          "on that member. Check the preview for both sides of thin walls. "
                          "Gravity and frame acceleration act at the listed CG. No box stiffness is added.")
        box.addWidget(self.note)
        self.overlap = label("Check whether Other installed mass already includes any boxes listed here. "
                             "Exclude any duplicate mass before previewing.")
        box.addWidget(self.overlap)
        self.forms = Q.QVBoxLayout()
        box.addLayout(self.forms)
        box.addStretch()
        self.rows = {}
        self.extra = {}
        for w in (self.cuts, self.nominal, self.note, self.overlap):
            w.hide()

    def populate(self, kit, captured):
        self.rows.clear()
        self.extra.clear()
        while self.forms.count():
            old = self.forms.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        inv = kit["installation"]
        items, cuts = inv["equipment"], inv["excluded_cuts"]
        pin = inv.get("systems_sha256")
        self.systems.setVisible(bool(pin))
        self.systems.setChecked(bool(pin and captured and captured.equipment
                                     and captured.equipment.systems_sha256 == pin))
        if pin:
            states = inv["fuel_states"]
            values = " / ".join(f'{states[key]["mass_kg"]:.5g}' for key in ("empty", "selected", "full"))
            self.systems.setText(f"Systems kg, empty / selected / full   {values}\n"
                                 "I reviewed the selected fill, dry hardware and potential duplicate mass.")
        self.cuts.setVisible(bool(cuts))
        self.nominal.setVisible(bool(cuts))
        self.nominal.setChecked(bool(captured and captured.equipment and captured.equipment.nominal_skins))
        self.cuts.setText("The structural kit omits these skin edits. Local stresses at their edges "
                          "are unavailable.\n"+"\n".join(f'{c["name"]} on {c["skin"]}' for c in cuts))
        self.note.setVisible(bool(items))
        self.overlap.setVisible(len(items) > 1 and any(item["name"] == OTHER for item in items))
        if not (items or cuts):
            self.summary.setText("No equipment loads or omitted skin edits. Review machined service regions "
                                 "on Study. Re-export the kit after changing the HELIX layout.")
            return
        members = sorted(b["name"] for b in kit["parts"])
        for item in items:
            name = item["name"]
            cg = _xyz([round(v*1000, 9) for v in item["cg_m"]])
            group = Q.QGroupBox(f'{name}    /    {item["mass_kg"]:.6g} kg')
            form = Q.QFormLayout(group)
            form.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
            form.addRow("CG [mm]", label(cg))
            choice = Q.QComboBox()
            choice.addItem("Choose a member...")
            choice.addItem("Exclude from this study")
            for part in members:
                choice.addItem(part, part)
            form.addRow("Load into", choice)
            centre, radius = Q.QLineEdit(cg), Q.QLineEdit()
            form.addRow("Centre XYZ [mm]", centre)
            form.addRow("Radius [mm]", radius)
            extra = self.extra[name] = ExtraSupports(members, self.invalidate)
            form.addRow(extra)
            if captured:
                mount = captured.equipment.mounts[name] if captured.equipment else None
                if isinstance(mount, MountGroup):
                    extra.first.setText(str(mount.patches[0].stiffness_n_m))
                    for patch in mount.patches[1:]:
                        extra.append(patch)
                    mount = mount.patches[0]
                if mount:
                    choice.setCurrentIndex(choice.findData(mount.part))
                    centre.setText(_xyz(mount.centre_mm))
                    radius.setText(str(mount.radius_mm))
                else:
                    choice.setCurrentIndex(1)
            self.rows[name] = choice, centre, radius, item["mass_kg"]
            choice.currentIndexChanged.connect(self.changed)
            centre.textChanged.connect(self.invalidate)
            radius.textChanged.connect(self.invalidate)
            self.forms.addWidget(group)
        self.changed()

    def changed(self, *_):
        kg = 0.
        pending = excluded = 0
        for name, (choice, centre, radius, mass) in self.rows.items():
            mounted = bool(choice.currentData())
            self.extra[name].setVisible(mounted)
            centre.setEnabled(mounted)
            radius.setEnabled(mounted)
            if mounted:
                kg += mass
            elif choice.currentIndex() == 1:
                excluded += 1
            else:
                pending += 1
        self.summary.setText(f"Selected {kg:.6g} kg    /    {pending} undecided    /    {excluded} excluded")
        self.invalidate()

    def settings(self, kit):
        if not self.rows and not kit["installation"]["excluded_cuts"]:
            return None
        mounts = {}
        for name, (choice, centre, radius, _) in self.rows.items():
            if choice.currentIndex() == 1:
                mounts[name] = None
            elif choice.currentData():
                try:
                    first = Mount(part=choice.currentData(), radius_mm=float(radius.text()),
                                  centre_mm=tuple(map(float, centre.text().replace(",", " ").split())))
                    mounts[name] = self.extra[name].value(first)
                except ValueError as exc:
                    raise ValueError(f"Check the member, centre, radius and stiffness for {name}.") from exc
        review = Review(mounts=mounts, nominal_skins=self.nominal.isChecked(),
                        systems_sha256=kit["installation"].get("systems_sha256")
                        if self.systems.isChecked() else None)
        validate_review(kit, review)
        return review


def report_lines(equipment, total):
    lines = [f'Equipment included    {equipment["mass_kg"]:.6g} kg    Loaded mass    {total:.6g} kg']
    for p in equipment["applied"]:
        force = ", ".join(f"{v:.5g}" for v in p["force_n"])
        moment = ", ".join(f"{v:.5g}" for v in p["moment_nm"])
        lines.append(f'{p["name"]} on {p["part"]}    {p["nodes"]} surface nodes    '
                     f'Force [N] {force}    Moment [N m] {moment}')
        for patch in p.get("attachments", []):
            vector = ", ".join(f"{v:.5g}" for v in patch["force_n"])
            lines.append(f'  {patch["part"]}   {patch["nodes"]} nodes   {patch["stiffness_n_m"]:.5g} N/m'
                         f'   Force [N] {vector}   Peak spring travel [mm] {patch["peak_extension_m"]*1000:.5g}')
    for p in equipment["excluded"]:
        lines.append(f'Excluded    {p["name"]}    {p["mass_kg"]:.6g} kg')
    for cut in equipment["excluded_cuts"]:
        lines.append(f'Uncut skin    {cut["skin"]}    omitted {cut["name"]}')
    return lines


def show_mounts(plot, review, chosen):
    """Mark the actual loaded nodes and the lever arm, including on isolated members."""
    from .fitted_equipment import patch_nodes
    from .fitted_pressure import boundary
    points = review["x"]
    cache = review.setdefault("mount_nodes", {})
    def entries():
        for item in review["equipment"]:
            for row, patch in zip(item.get("attachments", [item]), patches(review["mounts"][item["name"]]), strict=True):
                yield item, row, patch

    for item, row, patch in entries():
        member = row["part"]
        if chosen and chosen != member:
            continue
        if member not in cache:
            b = next(b for b in review["bodies"] if b["name"] == member)
            faces = boundary(review["cells"][b["first"]:b["stop"]])
            cache[member] = np.unique(faces)
        ids = patch_nodes(points, cache[member], patch)
        plot.add_points(points[ids], color="#ffa540", point_size=7, render_points_as_spheres=True,
                        render=False, pickable=False)
        arm = np.asarray([item["cg_m"], row["patch_mean_m"]])
        plot.add_lines(arm, color="#ffe4ad", width=2)
        plot.add_points(arm[:1], color="#fff3bb", point_size=14, render_points_as_spheres=True,
                        render=False, pickable=False)
