"""Author, execute and replay a laminate solid panel with unsmoothed ply review."""
import json
import os
import queue
import threading
from pathlib import Path
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor
from .background import start_background
from .layered_composite_models import (validate_layered_composite_document, default_layered_composite_document,
    case_from_layered_composite_document, layered_mesh, frame)
from .layered_composite_native import solve_layered_composite, read_layered_composite_run, render_layered_composite_deck


def layered_composite_grid(case,result=None,scale=1.):
    import pyvista as pv
    mesh=layered_mesh(case);points=mesh['nodes'];cells=mesh['cells']
    u=np.zeros_like(points) if result is None else np.asarray(result['displacement_m'])
    grid=pv.UnstructuredGrid(np.column_stack((np.full(len(cells),20),cells)).ravel(),
        np.full(len(cells),pv.CellType.QUADRATIC_HEXAHEDRON,dtype=np.uint8),points+float(scale)*u)
    grid.cell_data['Ply index']=mesh['element_ply']+1
    grid.point_data['Displacement [m]']=np.linalg.norm(u,axis=1)
    return grid


def layered_composite_worker(action,data,output,executable,messages,cancel):
    def checkpoint():
        if cancel.is_set(): raise InterruptedError('Layered composite task canceled.')
    try:
        checkpoint()
        directory=solve_layered_composite(case_from_layered_composite_document(data),output,
            executable=executable or None,cancel_event=cancel) if action=='solve' else Path(data)
        checkpoint(); value=read_layered_composite_run(directory,checkpoint=checkpoint); checkpoint()
        messages.put((value,None))
    except Exception as exc: messages.put((None,exc))


class LayeredCompositeDialog(Q.QDialog):
    def __init__(self,parent):
        super().__init__(parent); self.setWindowTitle('ANVIL | Layered composite FE'); self.resize(1200,850)
        self.busy=False; self._closing=False; self.loaded=None;self.case=None
        self.messages=queue.Queue(); self.cancel_event=threading.Event()
        self.initial_document=validate_layered_composite_document(getattr(parent,'_anvil_tool_documents',{}).get(
            'layered_composite',default_layered_composite_document()))
        layout=Q.QVBoxLayout(self)
        note=Q.QLabel('Explicit perfectly bonded C3D20 laminate solids. Author all nine 3-D orthotropic constants and '
            'orthonormal global ply axes. The x-origin face is fully clamped; tip forces are global and positive top pressure acts opposite the normal. '
            'Synthetic example properties are numerical fixtures, without design allowables.')
        note.setWordWrap(True); layout.addWidget(note)
        split=Q.QSplitter(); layout.addWidget(split,1)
        self.setup=Q.QWidget(); left=Q.QVBoxLayout(self.setup); split.addWidget(self.setup)
        self.editor=Q.QPlainTextEdit(self.initial_document['request_json']); self.editor.setObjectName('layeredRequest')
        left.addWidget(Q.QLabel('Laminate request JSON (SI, maximum 32 KiB)')); left.addWidget(self.editor,1)
        form=Q.QFormLayout(); left.addLayout(form)
        self.executable=Q.QLineEdit(os.environ.get('ANVIL_CALCULIX_EXECUTABLE','')); form.addRow('CalculiX 2.23',self.executable)
        self.output=Q.QLineEdit(str(Path('runs').resolve())); form.addRow('Retained runs folder',self.output)
        right=Q.QWidget(); rl=Q.QVBoxLayout(right); split.addWidget(right)
        self.details=Q.QPlainTextEdit(); self.details.setReadOnly(True); rl.addWidget(self.details,1)
        view_controls=Q.QHBoxLayout();rl.addLayout(view_controls)
        self.field=Q.QComboBox();self.field.addItems(['Ply index','Displacement [m]']);view_controls.addWidget(self.field)
        view_controls.addWidget(Q.QLabel('Deformation scale'));self.scale=Q.QDoubleSpinBox();self.scale.setRange(0,10000);self.scale.setValue(1);view_controls.addWidget(self.scale)
        self.selected_only=Q.QCheckBox('Selected ply only');view_controls.addWidget(self.selected_only)
        self.plotter=QtInteractor(right,auto_update=False,multi_samples=0);self.plotter.set_background('#101010');rl.addWidget(self.plotter.interactor,3)
        self.field.currentTextChanged.connect(self.redraw);self.scale.valueChanged.connect(self.redraw);self.selected_only.toggled.connect(self.redraw)
        controls=Q.QHBoxLayout(); rl.addLayout(controls)
        controls.addWidget(Q.QLabel('Ply')); self.ply=Q.QComboBox(); controls.addWidget(self.ply)
        controls.addWidget(Q.QLabel('Integration-point page')); self.page=Q.QSpinBox(); self.page.setRange(1,1); controls.addWidget(self.page)
        self.table=Q.QTableWidget(0,14); self.table.setHorizontalHeaderLabels(['Element','IP']+['S'+v+' [Pa]' for v in ('11','22','33','12','13','23')]+['e'+v for v in ('11','22','33','12','13','23')])
        self.table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers); rl.addWidget(self.table,3)
        self.ply.currentIndexChanged.connect(self.select_ply); self.page.valueChanged.connect(self.refresh_table)
        buttons=Q.QHBoxLayout(); layout.addLayout(buttons); self.actions=[]
        for label,slot in [('Validate draft',self.validate),('Open draft',self.open_draft),('Save draft',self.save_draft),
            ('Export input',self.export_input),('Run layered FE',self.run),('Replay retained run',self.review)]:
            button=Q.QPushButton(label); button.clicked.connect(slot); buttons.addWidget(button); self.actions.append(button)
        self.cancel_button=Q.QPushButton('Cancel task'); self.cancel_button.setEnabled(False); self.cancel_button.clicked.connect(self.cancel_task); buttons.addWidget(self.cancel_button)
        self.status=Q.QLabel(); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.editor.textChanged.connect(self.edited)
        self.timer=QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)
        self.remember(); self.validate()

    def document(self):
        return validate_layered_composite_document(dict(format='anvil-layered-composite-draft',version=1,request_json=self.editor.toPlainText()))

    def remember(self):
        parent=self.parent()
        if not hasattr(parent,'_anvil_tool_documents'): parent._anvil_tool_documents={}
        parent._anvil_tool_documents['layered_composite']=self.document()

    def clear_result(self):
        self.loaded=None;self.case=None; self.ply.clear(); self.table.setRowCount(0); self.details.clear();self.plotter.clear()

    def edited(self):
        self.clear_result()
        try: self.remember(); self.status.setText('Draft changed. Validate or run to refresh the result.')
        except Exception as exc: self.status.setText(str(exc)+' The last bounded draft remains retained.')

    def validate(self):
        try:
            self.clear_result()
            case=case_from_layered_composite_document(self.document()); mesh=layered_mesh(case)
            self.case=case;self.ply.addItems([f'{i+1}: {p.material_id}' for i,p in enumerate(case.plies)]);self.redraw()
            self.details.setPlainText(f'{len(case.plies)} plies; {len(mesh["cells"])} C3D20 elements; {len(mesh["nodes"])} shared nodes.\n'
                + '\n'.join(f'Ply {i+1}: {p.material_id}; {p.thickness_m:g} m; {p.through_elements} elements through thickness.' for i,p in enumerate(case.plies)))
            self.status.setText('Authoring valid. Native analysis has not run; no strength assessment is implied.')
        except Exception as exc: self.status.setText(str(exc))

    def open_draft(self):
        path,_=Q.QFileDialog.getOpenFileName(self,'Open layered composite draft','','JSON (*.json)')
        if not path:return
        try:
            if Path(path).stat().st_size>128*1024: raise ValueError('Draft file exceeds 128 KiB.')
            document=validate_layered_composite_document(json.loads(Path(path).read_text(encoding='utf-8')))
            self.editor.setPlainText(document['request_json']); self.validate()
        except Exception as exc:self.status.setText(str(exc))

    def save_draft(self):
        try:
            document=self.document(); path,_=Q.QFileDialog.getSaveFileName(self,'Save layered composite draft','layered-composite.json','JSON (*.json)')
            if path: Path(path).write_text(json.dumps(document,indent=2),encoding='utf-8'); self.status.setText('Saved draft, including incomplete JSON.')
        except Exception as exc:self.status.setText(str(exc))

    def export_input(self):
        try:
            deck=render_layered_composite_deck(case_from_layered_composite_document(self.document()))
            path,_=Q.QFileDialog.getSaveFileName(self,'Export CalculiX input','layered-composite.inp','CalculiX (*.inp)')
            if path:Path(path).write_text(deck,encoding='ascii'); self.status.setText('Exported input. Native verification has not run.')
        except Exception as exc:self.status.setText(str(exc))

    def run(self):
        if self.busy:return
        try:case_from_layered_composite_document(self.document())
        except Exception as exc:self.status.setText(str(exc));return
        self.start('solve',self.document())

    def review(self):
        if self.busy:return
        path=Q.QFileDialog.getExistingDirectory(self,'Select a layered composite native run')
        if path:self.start('review',path)

    def start(self,action,data):
        self.pending_action=action;self.pending_document=self.document();self.clear_result()
        self.busy=True;self.cancel_event.clear();self.setup.setEnabled(False)
        for button in self.actions:button.setEnabled(False)
        self.cancel_button.setEnabled(True);self.status.setText('Running native solve and independent checks.' if action=='solve' else 'Replaying native evidence and physical checks.')
        output,executable,messages,cancel=self.output.text(),self.executable.text(),self.messages,self.cancel_event
        start_background(lambda:layered_composite_worker(action,data,output,executable,messages,cancel))

    def cancel_task(self):
        self.cancel_event.set();self.status.setText('Cancellation requested; waiting for the owned task to stop.')

    def poll(self):
        try:value,error=self.messages.get_nowait()
        except queue.Empty:return
        self.busy=False;self.setup.setEnabled(True)
        for button in self.actions:button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._closing:self.reject();return
        try:
            if self.pending_action=='solve' and self.document()!=self.pending_document:error=ValueError('Draft changed during execution; use explicit archive replay.')
        except Exception as exc:error=exc
        if self.cancel_event.is_set() or error:
            self.clear_result();self.status.setText(str(error or 'Task canceled.'));return
        self.loaded=value;result=value['result'];case=value['case'];self.case=case
        self.details.setPlainText(str(value['directory'])+'\n'+result['scope']+'\n\n'
            +'\n'.join(f'{key}: {v:.6g}' for key,v in result['checks'].items())
            +'\n\nLocal tensor order 11,22,33,12,13,23; strain shear is tensor shear. All 27 native points per element; no averaging.\n'
            +json.dumps(result['ply_review'],indent=2))
        self.ply.addItems([f'{i+1}: {p.material_id}' for i,p in enumerate(case.plies)])
        self.select_ply();self.redraw();self.status.setText('Verified native archive displayed. Draft inputs remain unchanged. Per-ply tensors do not supply strength allowables.')

    def select_ply(self,*_):
        self.redraw()
        if not self.loaded:return
        count=sum(p==self.ply.currentIndex() for p in self.loaded['result']['element_ply'])*27
        self.page.setRange(1,max(1,(count+255)//256));self.page.setValue(1);self.refresh_table()

    def refresh_table(self,*_):
        if not self.loaded:return
        result=self.loaded['result'];p=self.ply.currentIndex();rows=[(e,q) for e,owner in enumerate(result['element_ply']) if owner==p for q in range(27)]
        selected=rows[(self.page.value()-1)*256:self.page.value()*256];self.table.setRowCount(len(selected))
        for row,(e,q) in enumerate(selected):
            values=[str(e+1),str(q+1)]+[f'{v:.7g}' for v in result['ip_stress_local_pa'][e][q]+result['ip_strain_local'][e][q]]
            for col,value in enumerate(values):self.table.setItem(row,col,Q.QTableWidgetItem(value))

    def redraw(self,*_):
        if self.case is None:return
        result=self.loaded['result'] if self.loaded else None
        grid=layered_composite_grid(self.case,result,self.scale.value())
        if self.selected_only.isChecked():grid=grid.extract_cells(np.flatnonzero(np.asarray(grid.cell_data['Ply index'])==self.ply.currentIndex()+1))
        self.plotter.clear();label=self.field.currentText()
        self.plotter.add_mesh(grid,scalars=label,preference='cell' if label=='Ply index' else 'point',show_edges=True,cmap='turbo',
            scalar_bar_args=dict(title=label,title_font_size=12,label_font_size=10,color='white',height=.12,position_y=.02,position_x=.1,width=.8))
        axes=frame(self.case.axis_x,self.case.axis_y);center=np.mean(grid.points,axis=0)
        distance=max(self.case.length_m,self.case.width_m)
        self.plotter.camera_position=[center+distance*(.35*axes[:,0]-.5*axes[:,1]+axes[:,2]),center,axes[:,1]]
        self.plotter.reset_camera();self.plotter.render()

    def done(self,result):
        if self.busy:self._closing=True;self.cancel_task();return
        try:self.remember()
        except ValueError:pass
        self.timer.stop();self.plotter.close();super().done(result)

    def reject(self):self.done(Q.QDialog.Rejected)

    def closeEvent(self,event):
        if self.busy:self._closing=True;self.cancel_task();event.ignore()
        else:self.done(Q.QDialog.Rejected);event.accept()
