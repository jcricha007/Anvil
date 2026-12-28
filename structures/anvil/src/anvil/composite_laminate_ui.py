"""Laminate section authoring; draft state belongs to the host workspace."""
from pathlib import Path

from PySide6 import QtCore, QtWidgets as Q

from .beam_archives import _bytes
from .composite_laminates import analyze_laminate, example_laminate, from_coreweave_candidate
from .composite_laminate_documents import (document_from_request, request_from_document,
                                         validate_laminate_document)
from .composite_laminate_archives import (read_laminate_request, write_laminate_request,
    save_laminate_run, read_laminate_run, export_laminate_csv)


class LaminateSectionDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Composite laminate sections')
        self.resize(1120, 780)
        self.busy = False
        self._loading = True
        self.origin = self.result = self.archive = None
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Author an orthotropic ply stack and evaluate its membrane/bending response. '
                       'This section calculation does not solve a shell mesh or assess strength.')
        note.setWordWrap(True); layout.addWidget(note)
        self.frame_note = Q.QLabel()
        self.frame_note.setTextFormat(QtCore.Qt.PlainText)
        self.frame_note.setWordWrap(True)
        layout.addWidget(self.frame_note)
        self.name = Q.QLineEdit(); self.name.setMaxLength(160)
        form = Q.QFormLayout(); form.addRow('Section name', self.name); layout.addLayout(form)
        self.name.textChanged.connect(self.changed)
        load_box = Q.QGroupBox('Section resultants'); load_grid = Q.QGridLayout(load_box)
        self.loads = []
        for i, title in enumerate(('Nx [N/m]', 'Ny [N/m]', 'Nxy [N/m]', 'Mx [N]', 'My [N]', 'Mxy [N]')):
            field = Q.QLineEdit(); field.setMaxLength(80); field.textChanged.connect(self.changed)
            load_grid.addWidget(Q.QLabel(title), i//3*2, i%3)
            load_grid.addWidget(field, i//3*2+1, i%3); self.loads.append(field)
        layout.addWidget(load_box)
        self.tabs = Q.QTabWidget(); layout.addWidget(self.tabs, 1)
        stack = Q.QWidget(); stack_layout = Q.QVBoxLayout(stack)
        stack_layout.addWidget(Q.QLabel('Order runs from negative z to positive z. Positive angles rotate x toward y about +z.'))
        self.plies = Q.QTableWidget(0, 3)
        self.plies.setHorizontalHeaderLabels(['Material ID', 'Angle [deg]', 'Thickness [mm]'])
        self.plies.horizontalHeader().setSectionResizeMode(Q.QHeaderView.Stretch)
        self.plies.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        self.plies.itemChanged.connect(self.changed); stack_layout.addWidget(self.plies)
        stack_buttons = Q.QHBoxLayout(); stack_layout.addLayout(stack_buttons)
        for text, action in [('Add ply', self.add_ply), ('Remove ply', self.remove_ply),
                             ('Move toward −z', lambda: self.move_ply(-1)), ('Move toward +z', lambda: self.move_ply(1))]:
            button = Q.QPushButton(text); button.clicked.connect(action); stack_buttons.addWidget(button)
        self.tabs.addTab(stack, 'Ply stack')
        materials = Q.QWidget(); material_layout = Q.QVBoxLayout(materials)
        self.materials = Q.QTableWidget(0, 8)
        self.materials.setHorizontalHeaderLabels(['ID', 'Name', 'E1 [GPa]', 'E2 [GPa]', 'G12 [GPa]', 'ν12', 'Density [kg/m³]', 'Source'])
        self.materials.horizontalHeader().setSectionResizeMode(7, Q.QHeaderView.Stretch)
        self.materials.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        self.materials.itemChanged.connect(self.changed); material_layout.addWidget(self.materials)
        material_layout.addWidget(Q.QLabel('Density may be blank; areal mass then remains unknown. Source identifies your material evidence.'))
        material_buttons = Q.QHBoxLayout(); material_layout.addLayout(material_buttons)
        for text, action in [('Add material', self.add_material), ('Remove material', self.remove_material)]:
            button = Q.QPushButton(text); button.clicked.connect(action); material_buttons.addWidget(button)
        self.tabs.addTab(materials, 'Material cards')
        self.results = Q.QPlainTextEdit(); self.results.setReadOnly(True); self.tabs.addTab(self.results, 'Results')
        imports = Q.QHBoxLayout()
        layout.addLayout(imports)
        for text, action in [('Import COREWEAVE candidate', self.import_coreweave),
                             ('Import COREWEAVE zone', self.import_zone)]:
            button = Q.QPushButton(text)
            button.clicked.connect(action)
            imports.addWidget(button)
        publish = Q.QPushButton("Publish to Coreweave")
        publish.clicked.connect(self.publish_zone)
        imports.addWidget(publish)
        map_button = Q.QPushButton('Map shell loads')
        map_button.clicked.connect(self.map_shell_loads)
        imports.addWidget(map_button)
        actions = Q.QHBoxLayout(); layout.addLayout(actions)
        for text, action in [('Open section', self.open_request), ('Save section', self.save_request),
            ('Calculate', self.calculate),
            ('Save analysis', self.save_analysis), ('Open analysis', self.open_analysis)]:
            button = Q.QPushButton(text); button.clicked.connect(action); actions.addWidget(button)
        self.export_button = Q.QPushButton('Export ply CSV'); self.export_button.clicked.connect(self.export_csv)
        self.export_button.setEnabled(False); actions.addWidget(self.export_button)
        self.status = Q.QLabel(); self.status.setWordWrap(True); layout.addWidget(self.status)
        documents = getattr(parent, '_anvil_tool_documents', {})
        self.set_document(documents.get('laminate', document_from_request(example_laminate())))

    @staticmethod
    def rows(table):
        return [[table.item(row, column).text() if table.item(row, column) else ''
                 for column in range(table.columnCount())] for row in range(table.rowCount())]

    @staticmethod
    def fill(table, rows):
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row): table.setItem(i, j, Q.QTableWidgetItem(value))

    def document(self):
        return validate_laminate_document(dict(schema_version='1.0', kind='laminate_editor_draft',
            name=self.name.text(), material_rows=self.rows(self.materials), ply_rows=self.rows(self.plies),
            loads=[field.text() for field in self.loads], origin=self.origin))

    def set_document(self, value):
        document = validate_laminate_document(value)
        self._loading = True
        self.name.setText(document['name']); self.origin = document['origin']
        section = self.origin.get('section') if self.origin else None
        self.frame_note.setVisible(section is not None)
        if section:
            axes = '   '.join(k+' = ('+', '.join(f'{v:.6g}' for v in section[k])+')' for k in 'xyz')
            self.frame_note.setText(f"Source zone {section['label']} · {len(section['faces'])} face(s) · "
                                    f"{section['area_m2']:.6g} m² · saved snapshot, freshness unchecked\n"
                                    f"Enter local resultants. Section axes in global coordinates    {axes}")
        self.fill(self.materials, document['material_rows']); self.fill(self.plies, document['ply_rows'])
        for field, value in zip(self.loads, document['loads']): field.setText(value)
        self._loading = False; self.changed()

    def changed(self, *_):
        if self._loading: return
        self.result = self.archive = None; self.results.clear(); self.export_button.setEnabled(False)
        try:
            document = self.document()
            parent = self.parent()
            if not hasattr(parent, '_anvil_tool_documents'): parent._anvil_tool_documents = {}
            parent._anvil_tool_documents['laminate'] = document
            try:
                request_from_document(document)
                self.status.setText('Draft retained in this workspace. Calculate to refresh the section response.')
            except ValueError:
                self.status.setText('Incomplete or invalid values are retained as a draft. Correct them before calculation.')
        except ValueError as exc:
            self.status.setText('Draft exceeds the supported editor bounds; shorten the input to retain it. '+str(exc))

    def request(self): return request_from_document(self.document())

    def add_ply(self):
        rows = self.rows(self.plies)
        if len(rows) >= 256: self.status.setText('A section supports at most 256 plies.'); return
        material = self.materials.item(0, 0).text() if self.materials.rowCount() else ''
        rows.append([material, '0', '0.125']); self._loading = True; self.fill(self.plies, rows)
        self._loading = False; self.changed()

    def remove_ply(self):
        self.plies.removeRow(self.plies.currentRow()); self.changed()

    def move_ply(self, offset):
        rows = self.rows(self.plies); index = self.plies.currentRow(); target = index+offset
        if index < 0 or not 0 <= target < len(rows): return
        rows[index], rows[target] = rows[target], rows[index]
        self._loading = True; self.fill(self.plies, rows); self.plies.selectRow(target)
        self._loading = False; self.changed()

    def add_material(self):
        rows = self.rows(self.materials)
        if len(rows) >= 32: self.status.setText('A section supports at most 32 material cards.'); return
        rows.append([f'ply_{len(rows)+1}', 'New material', '', '', '', '', '', ''])
        self._loading = True; self.fill(self.materials, rows); self._loading = False; self.changed()

    def remove_material(self):
        self.materials.removeRow(self.materials.currentRow()); self.changed()

    def display(self, result):
        self.result = result
        mass = 'not supplied' if result['areal_mass_kg_m2'] is None else f"{result['areal_mass_kg_m2']:.7g} kg/m²"
        vector = lambda values: ', '.join(f'{value:.8g}' for value in values)
        lines = [result['scope'], '', f"Thickness: {result['thickness_m']*1000:.7g} mm",
                 f"Areal mass: {mass}",
                 f"Midplane strain [εx, εy, γxy]: {vector(result['midplane_strain'])}",
                 f"Curvature [κx, κy, κxy] [1/m]: {vector(result['curvature_per_m'])}",
                 f"Strain energy: {result['strain_energy_j_per_m2']:.8g} J/m²", '',
                 f"Relative check errors: resultants {result['checks']['resultant_relative']:.3g}; "
                 f"energy {result['checks']['energy_work_relative']:.3g}"]
        for title, key in [('A [N/m]', 'a_n_per_m'), ('B [N]', 'b_n'), ('D [N m]', 'd_n_m')]:
            lines.extend(['', title, *['  '.join(f'{v: .8e}' for v in row) for row in result[key]]])
        lines.extend(['', 'Ply-face local stresses [σ1, σ2, τ12] in Pa:'])
        for ply in result['plies']:
            for face in ply['faces']:
                lines.append(f"{ply['ply']:3d} {face['face']:10s} z={face['z_m']:.7g} m: "+
                             ', '.join(f'{v:.8g}' for v in face['stress_12_pa']))
        if self.origin and self.origin['kind'] in ('coreweave-zone', 'mapped-zone'):
            section = self.origin['section']
            lines.extend(['', self.frame_note.text(), 'Source project SHA-256 '+section['project_sha256'],
                          'Source zone ID '+section['zone_id'], 'Schedule revision '+section['schedule_revision'],
                          'The origin describes the imported stack. Edits belong to this ANVIL request.'])
        elif self.origin:
            lines.extend(['', 'Origin: COREWEAVE candidate '+self.origin['study_sha256'],
                          'The current editable section has its own request identity; imported candidates remain unqualified.'])
        self.results.setPlainText('\n'.join(lines)); self.tabs.setCurrentWidget(self.results)
        self.status.setText('Section equilibrium and energy checks passed. No strength margin or shell displacement is calculated.')

    def calculate(self):
        try: self.display(analyze_laminate(self.request()))
        except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def open_request(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Open laminate section', '', 'JSON (*.json)')
        if path:
            try: self.set_document(document_from_request(read_laminate_request(path)))
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def save_request(self):
        try: request = self.request()
        except ValueError as exc: self.status.setText(str(exc)); return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Save laminate section', 'laminate-section.json', 'JSON (*.json)')
        if path:
            try: write_laminate_request(request, path); self.status.setText('Saved section: '+path)
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def save_analysis(self):
        try: request = self.request()
        except ValueError as exc: self.status.setText(str(exc)); return
        output = Q.QFileDialog.getExistingDirectory(self, 'Save checked laminate analysis')
        if output:
            try:
                self.archive = save_laminate_run(request, output)
                loaded = read_laminate_run(self.archive); self.display(loaded['result']); self.export_button.setEnabled(True)
                self.status.setText('Saved and independently replayed: '+str(self.archive))
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def open_analysis(self):
        directory = Q.QFileDialog.getExistingDirectory(self, 'Open checked laminate analysis')
        if directory:
            try:
                loaded = read_laminate_run(directory)
                self.set_document(document_from_request(loaded['request'])); self.archive = loaded['directory']
                self.display(loaded['result']); self.export_button.setEnabled(True)
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def export_csv(self):
        if self.archive is None: return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Export checked ply stresses', 'laminate-plies.csv', 'CSV (*.csv)')
        if path:
            try: export_laminate_csv(self.archive, path); self.status.setText('Exported: '+path)
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def map_shell_loads(self):
        from .coreweave_mapping import prepare, accept
        if not self.origin or 'section' not in self.origin:
            self.status.setText('Import a planar zone first.')
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Confirm original zone file', '', 'Coreweave (*.cwgeom)')
        if not path:
            return
        archive = Q.QFileDialog.getExistingDirectory(self, 'Choose checked airframe shell run')
        if not archive:
            return
        patch, ok = Q.QInputDialog.getText(self, 'Shared global coordinates', 'Exact shell patch name')
        if not ok:
            return
        try:
            origin = dict(self.origin, kind='coreweave-zone')
            origin.pop('mapping', None)
            data = prepare(_bytes(Path(path), 16*1024*1024), origin, archive, patch)
            values = data['values'].reshape(-1, 6)
            fmt = lambda row: ', '.join(f'{v:.5g}' for v in row)
            samples = ['Area average (may hide peaks)'] + [
                f"{i+1} · element {data['elements'][i//9]+1}, station {i%9+1} · {fmt(row)}"
                for i, row in enumerate(values)]
            selected, ok = Q.QInputDialog.getItem(self, 'One-way loads from isotropic shell',
                f"Confirm common global coordinates and midplane. Coverage 100% ({data['area_weights'].sum():.6g} m²)."
                f"\nN [N/m], M [N] in zone axes. Ranges only, never combined into a case."
                f"\nMin {fmt(values.min(0))}\nMax {fmt(values.max(0))}\nReplace all loads with", samples, 1, False)
            if ok:
                self.set_document(accept(self.document(), data, samples.index(selected)))
                self.status.setText('Historical one-way loads. Re-map after changing the source or stiffness.')
        except (ImportError, ValueError, OSError, RuntimeError) as exc:
            self.status.setText(str(exc))

    def publish_zone(self):
        from .coreweave_review import publish
        if not self.archive or not self.origin or self.origin['kind'] not in ('coreweave-zone', 'mapped-zone'):
            self.status.setText('Save or reopen a Coreweave zone analysis before publishing.')
            return
        case, accepted = Q.QInputDialog.getText(self, 'Load case', 'Stable load case ID')
        if not accepted:
            return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Publish checked section', 'section.cwrun',
                                                'Coreweave review (*.cwrun)')
        if path:
            try:
                publish(self.archive, path, case)
                self.status.setText('Open this packet in Coreweave → Review Anvil → Open packet.')
            except (ValueError, OSError) as exc:
                self.status.setText(str(exc))

    def import_zone(self):
        from .composite_laminate_zones import scheduled_zones, zone_draft
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Import a saved COREWEAVE zone', '', 'Coreweave (*.cwgeom)')
        if not path:
            return
        try:
            raw = _bytes(Path(path), 16*1024*1024)
            label, ok = Q.QInputDialog.getItem(self, 'COREWEAVE zone', 'Scheduled zone',
                                              scheduled_zones(raw), 0, False)
            if not ok:
                return
            self.set_document(zone_draft(raw, label))
            self.tabs.setCurrentIndex(0)
            self.loads[0].setFocus()
            self.status.setText('Check local axes and ply order. Enter all six resultants, including explicit zeros.')
        except (ValueError, OSError, ImportError) as exc:
            self.status.setText(str(exc))

    def import_coreweave(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Import COREWEAVE flat study candidate', '', 'JSON (*.json)')
        if not path: return
        try:
            from oxcart_coreweave.model import analyze
            raw = _bytes(Path(path), 512*1024); report = analyze(raw)
            zone_id, ok = Q.QInputDialog.getItem(self, 'COREWEAVE zone', 'Candidate zone', [z['zone_id'] for z in report['zones']], 0, False)
            if not ok: return
            zone = next(z for z in report['zones'] if z['zone_id'] == zone_id)
            load_id, ok = Q.QInputDialog.getItem(self, 'COREWEAVE load case', 'Membrane load', [c['id'] for c in zone['load_cases']], 0, False)
            if not ok: return
            self.set_document(document_from_request(from_coreweave_candidate(raw, zone_id, load_id)))
            self.status.setText('Imported candidate as an editable section. Material qualification and structural mesh assignment are separate.')
        except (ValueError, OSError, ImportError) as exc: self.status.setText(str(exc))
