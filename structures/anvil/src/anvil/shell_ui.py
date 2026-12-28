"""Modal shell-panel authoring and independent native result review."""
import json
import os
import queue
import threading
from pathlib import Path
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor
from .background import start_background
from .shell_models import SHELL_DRAFT_DEFAULTS, validate_shell_document, case_from_shell_document, shape8
from .shell_native import solve_shell, read_shell_run, render_shell_deck

LABELS=dict(name='Panel name',role='Structural role',length='Length [m]',width='Width [m]',thickness='Thickness [m]',
    nx='Elements along length',ny='Elements along width',E='Young modulus [Pa]',nu='Poisson ratio',pressure='Pressure opposite normal [Pa]',
    tip='Total tip force X, Y, Z [N]',origin='Origin X, Y, Z [m]',axis_x='Length direction X, Y, Z',axis_y='Width direction X, Y, Z')


def shell_grid(case, result=None, scale=1.):
    import pyvista as pv
    points=np.asarray(case.nodes); u=np.zeros_like(points) if result is None else np.asarray(result['displacement_m'])
    triangles=[]; centers=[]; center_u=[]; elements=[]
    weights,_=shape8(0.,0.)
    for e,row in enumerate(case.quads):
        centers.append(weights@points[list(row)]); center_u.append(weights@u[list(row)])
        ring=[row[j] for j in (0,4,1,5,2,6,3,7)]
        for i in range(8):
            triangles.append([3,ring[i],ring[(i+1)%8],len(points)+e]); elements.append(e)
    u=np.vstack((u,center_u)); points=np.vstack((points,centers))+float(scale)*u
    grid=pv.PolyData(points,np.asarray(triangles).ravel())
    grid.point_data['Displacement [m]']=np.linalg.norm(u,axis=1)
    if result is not None: grid.cell_data['Peak integration-point von Mises [Pa]']=np.asarray(result['element_peak_von_mises_pa'])[elements]
    return grid


def shell_worker(action, data, output, executable, messages, cancel):
    def checkpoint():
        if cancel.is_set(): raise InterruptedError('Shell task canceled.')
    try:
        if action=='solve':
            case=case_from_shell_document(data)
            directory=solve_shell(case,output,executable=executable or None,cancel_event=cancel)
        else: directory=Path(data)
        checkpoint(); value=read_shell_run(directory,checkpoint=checkpoint)
        messages.put((value,None))
    except Exception as exc: messages.put((None,exc))


class ShellPanelDialog(Q.QDialog):
    def __init__(self,parent):
        super().__init__(parent); self.setWindowTitle('ANVIL | Shell panels'); self.resize(1200,820)
        self.busy=False; self._closing=False; self.loaded=None; self.case=None
        self.messages=queue.Queue(); self.cancel_event=threading.Event()
        documents=getattr(parent,'_anvil_tool_documents',{})
        self.initial_document=documents.get('shell',dict(format='anvil-shell-draft',version=1,fields=SHELL_DRAFT_DEFAULTS.copy()))
        self.initial_document=validate_shell_document(self.initial_document)
        layout=Q.QVBoxLayout(self)
        note=Q.QLabel('Author an orientable thin skin, rib or spar panel. This solver handles one planar isotropic S8 panel; '
                      'joined/curved airframes and laminate shell execution need separate validation.')
        note.setWordWrap(True); layout.addWidget(note)
        split=Q.QSplitter(); layout.addWidget(split,1)
        setup=Q.QWidget(); form=Q.QFormLayout(setup); self.fields={}
        for key,label in LABELS.items():
            field=Q.QLineEdit(self.initial_document['fields'][key]); field.setMaxLength(1024); self.fields[key]=field; form.addRow(label,field)
            field.textChanged.connect(self.edited)
        self.executable=Q.QLineEdit(os.environ.get('ANVIL_CALCULIX_EXECUTABLE',''))
        if not self.executable.text() and hasattr(parent,'inputs') and 'executable' in parent.inputs:
            self.executable.setText(parent.value('executable'))
        form.addRow('CalculiX 2.23 executable',self.executable)
        choose=Q.QPushButton('Choose CalculiX'); choose.clicked.connect(self.choose_solver); form.addRow(choose)
        self.output=Q.QLineEdit(str(Path('runs').resolve())); form.addRow('Retained runs folder',self.output)
        scroll=Q.QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(setup); scroll.setMinimumWidth(375)
        split.addWidget(scroll); self.setup=setup
        right=Q.QWidget(); right_layout=Q.QVBoxLayout(right); split.addWidget(right)
        top=Q.QHBoxLayout(); right_layout.addLayout(top)
        self.field=Q.QComboBox(); self.field.addItems(['Displacement [m]','Peak integration-point von Mises [Pa]']); self.field.currentTextChanged.connect(self.redraw)
        top.addWidget(self.field)
        top.addWidget(Q.QLabel('Deformation scale'))
        self.scale=Q.QDoubleSpinBox(); self.scale.setRange(0,10000); self.scale.setDecimals(2); self.scale.setValue(1); self.scale.valueChanged.connect(self.redraw); top.addWidget(self.scale)
        self.plotter=QtInteractor(right,auto_update=False,multi_samples=0); self.plotter.set_background('#101010'); right_layout.addWidget(self.plotter.interactor,3)
        self.details=Q.QPlainTextEdit(); self.details.setReadOnly(True); right_layout.addWidget(self.details,1)
        buttons=Q.QHBoxLayout(); layout.addLayout(buttons)
        self.actions=[]
        for label,slot in [('Preview panel',self.preview),('Save draft',self.save_draft),('Open draft',self.open_draft),
                           ('Export input',self.export_input),('Run shell analysis',self.run),('Review shell run',self.review)]:
            button=Q.QPushButton(label); button.clicked.connect(slot); buttons.addWidget(button); self.actions.append(button)
        self.cancel_button=Q.QPushButton('Cancel task'); self.cancel_button.setEnabled(False); self.cancel_button.clicked.connect(self.cancel_task); buttons.addWidget(self.cancel_button)
        self.status=Q.QLabel('Drafts stay separate from the active solid model. Positive pressure acts opposite the panel normal.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        self.timer=QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)
        self.remember(); self.preview()

    def document(self):
        return validate_shell_document(dict(format='anvil-shell-draft',version=1,fields={key:field.text() for key,field in self.fields.items()}))

    def remember(self):
        parent=self.parent()
        if not hasattr(parent,'_anvil_tool_documents'): parent._anvil_tool_documents={}
        parent._anvil_tool_documents['shell']=self.document()

    def edited(self,*_):
        self.remember(); self.case=self.loaded=None
        self.plotter.clear(); self.details.clear(); self.status.setText('Draft changed. Preview or solve to refresh results.')

    def choose_solver(self):
        value,_=Q.QFileDialog.getOpenFileName(self,'Select CalculiX 2.23 executable')
        if value: self.executable.setText(value)

    def preview(self):
        try:
            self.case=case_from_shell_document(self.document()); self.loaded=None; self.redraw()
            self.details.setPlainText(f'{len(self.case.nodes)} nodes / {len(self.case.quads)} S8 elements\n'
                f'Thickness {self.case.thickness_m:g} m; {len(self.case.clamped_nodes)} fully clamped nodes along the length origin.\n'
                'The view shows the midsurface. Bending stresses come from expanded 3D integration points after solving.')
            self.status.setText('Panel input validated. Native analysis and physical checks have not run.')
        except Exception as exc: self.status.setText(str(exc))

    def save_draft(self):
        path,_=Q.QFileDialog.getSaveFileName(self,'Save shell draft','shell-panel.json','JSON (*.json)')
        if path:
            try:
                Path(path).write_text(json.dumps(self.document(),indent=2),encoding='utf-8')
                self.status.setText('Shell draft saved, including incomplete fields.')
            except Exception as exc: self.status.setText(str(exc))

    def open_draft(self):
        path,_=Q.QFileDialog.getOpenFileName(self,'Open shell draft','','JSON (*.json)')
        if path:
            try:
                if Path(path).stat().st_size>32*1024: raise ValueError('Shell draft exceeds 32 KiB.')
                document=validate_shell_document(json.loads(Path(path).read_text(encoding='utf-8')))
                for key,value in document['fields'].items():
                    self.fields[key].blockSignals(True); self.fields[key].setText(value); self.fields[key].blockSignals(False)
                self.edited(); self.preview()
            except Exception as exc: self.status.setText(str(exc))

    def export_input(self):
        try:
            case=case_from_shell_document(self.document()); text=render_shell_deck(case)
            path,_=Q.QFileDialog.getSaveFileName(self,'Export CalculiX shell input','shell-panel.inp','CalculiX (*.inp)')
            if path: Path(path).write_text(text,encoding='ascii'); self.status.setText('Exported solver input; no result certification.')
        except Exception as exc: self.status.setText(str(exc))

    def run(self):
        if self.busy: return
        try: case_from_shell_document(self.document())
        except Exception as exc: self.status.setText(str(exc)); return
        self.start('solve',self.document())

    def review(self):
        if self.busy: return
        path=Q.QFileDialog.getExistingDirectory(self,'Select a checked shell run')
        if path: self.start('review',path)

    def start(self,action,data):
        self.pending_action=action; self.pending_document=self.document()
        self.loaded=None; self.busy=True; self.cancel_event.clear(); self.setup.setEnabled(False)
        for button in self.actions: button.setEnabled(False)
        self.cancel_button.setEnabled(True); self.status.setText('Running native shell analysis and independent checks…' if action=='solve' else 'Replaying shell native evidence…')
        output,executable,messages,cancel=self.output.text(),self.executable.text(),self.messages,self.cancel_event
        start_background(lambda:shell_worker(action,data,output,executable,messages,cancel))

    def cancel_task(self):
        self.cancel_event.set(); self.status.setText('Cancellation requested; waiting for the owned task to stop…')

    def poll(self):
        try: value,error=self.messages.get_nowait()
        except queue.Empty: return
        self.busy=False; self.setup.setEnabled(True)
        for button in self.actions: button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._closing: self.reject(); return
        if self.pending_action=='solve' and self.document()!=self.pending_document:
            error=ValueError('Shell draft changed during the solve. Completed evidence remains available for explicit review.')
        if self.cancel_event.is_set() or error:
            self.case=self.loaded=None; self.plotter.clear()
            self.status.setText(str(error or 'Canceled. Any completed archive remains available for explicit review.')); return
        self.loaded=value; self.case=value['case']; self.redraw(); result=value['result']
        self.details.setPlainText(str(value['directory'])+'\n'
            +f"Result material: E={self.case.material.young_modulus_pa:g} Pa, nu={self.case.material.poisson_ratio:g}; thickness={self.case.thickness_m:g} m.\n"
            +result['scope']+'\n\n'+'\n'.join(f'{key}: {v:.6g}' for key,v in result['checks'].items())
            +'\n\nPrinted-displacement precision: '+json.dumps(result['precision_diagnostics']))
        self.status.setText('Verified archived result displayed. Draft inputs at left remain unchanged.' if self.pending_action=='review' else
                           'Native shell evidence and physical checks passed for the current draft. The active solid model is unchanged.')

    def redraw(self,*_):
        if self.case is None: return
        result=self.loaded['result'] if self.loaded else None
        grid=shell_grid(self.case,result,self.scale.value()); self.plotter.clear()
        if result:
            label=self.field.currentText(); self.plotter.add_mesh(grid,scalars=label,cmap='turbo',preference='cell' if label.startswith('Peak') else 'point',
                scalar_bar_args=dict(title=label,title_font_size=12,label_font_size=10,color='white',height=.12,position_y=.02,position_x=.1,width=.8))
        else: self.plotter.add_mesh(grid,color='#b8c9cf',show_edges=True)
        self.plotter.view_isometric(); self.plotter.reset_camera(); self.plotter.render()

    def done(self,result):
        if self.busy: self._closing=True; self.cancel_task(); return
        self.remember(); self.timer.stop(); self.plotter.close(); super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self,event):
        if self.busy: self._closing=True; self.cancel_task(); event.ignore()
        else: self.done(Q.QDialog.Rejected); event.accept()
