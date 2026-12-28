"""Explicit prepare/run/replay editor for the bounded native 3D FSI backend."""
import json
from pathlib import Path
import queue
import threading
from PySide6 import QtCore,QtWidgets as Q
from .background import start_background
from .general_fsi import GENERAL_FSI_DEFAULTS,GeneralFSISettings,validate_general_fsi_document


LABELS=dict(pressure_bundle='Verified WHISPER pressure bundle',solid_case='Structural case JSON',
    recipe='Canonical recipe JSON (blank for preserved capsule)',region='Structural face region',
    su2_cfd='SU2_CFD 8.5.0 executable',su2_def='SU2_DEF 8.5.0 executable',
    calculix='CalculiX 2.23 executable',output='Fresh prepared run folder',
    max_iterations='Maximum equilibrium iterations',relaxation='Displacement relaxation')


def general_fsi_worker(action, fields, directory, messages, cancel):
    from .general_fsi_native import prepare_general_fsi,run_general_fsi,read_general_fsi_run,_json,verify_preparation
    def checkpoint():
        if cancel.is_set():raise InterruptedError('General FSI task canceled.')
    try:
        checkpoint()
        if action=='prepare':
            s=GeneralFSISettings(region=fields['region'],max_iterations=int(fields['max_iterations']),
                                 relaxation=float(fields['relaxation']))
            directory=prepare_general_fsi(fields['pressure_bundle'],_json(fields['solid_case']),
                None if not fields['recipe'].strip() else _json(fields['recipe']),s,fields['output'],
                su2_cfd=fields['su2_cfd'],su2_def=fields['su2_def'],calculix=fields['calculix'],checkpoint=checkpoint)
            checkpoint();*_,transfer=verify_preparation(directory,checkpoint=checkpoint)
            value=dict(prepared=str(directory),interface=transfer.proof)
        elif action=='run':
            value=run_general_fsi(directory,cancel_event=cancel)
        else:value=read_general_fsi_run(directory,checkpoint=checkpoint)
        checkpoint();messages.put((action,value,None))
    except Exception as exc:messages.put((action,None,exc))


class GeneralFSIDialog(Q.QDialog):
    def __init__(self,parent):
        super().__init__(parent);self.setWindowTitle('ANVIL | 3D quasi-static FSI');self.resize(1000,740)
        self.busy=False;self._closing=False;self.prepared=None
        self.messages=queue.Queue();self.cancel_event=threading.Event()
        initial=getattr(parent,'_anvil_tool_documents',{}).get('general_fsi',
            dict(format='anvil-general-fsi-draft',version=1,fields=GENERAL_FSI_DEFAULTS.copy()))
        initial=validate_general_fsi_document(initial)
        layout=Q.QVBoxLayout(self)
        note=Q.QLabel('Experimental steady Euler pressure / linear solid equilibrium on a 3D interface. '
            'Preserved WHISPER capsules retain exact CFD settings. Single connected interface, small motion; '
            'transient, shear, flutter and aircraft qualification are unavailable. This editor uses coincident interface points; '
            'nonmatching transfer requires explicit bounds through the CLI/service. Native execution requires Windows.')
        note.setWordWrap(True);layout.addWidget(note)
        self.setup=Q.QWidget();form=Q.QFormLayout(self.setup);layout.addWidget(self.setup)
        self.fields={}
        for key,label in LABELS.items():
            row=Q.QHBoxLayout();field=Q.QLineEdit(initial['fields'][key]);field.setMaxLength(2048)
            self.fields[key]=field;row.addWidget(field);field.textChanged.connect(self.edited)
            if key not in ('region','max_iterations','relaxation'):
                button=Q.QPushButton('Choose');button.clicked.connect(lambda checked=False,k=key:self.choose(k));row.addWidget(button)
            form.addRow(label,row)
        actions=Q.QHBoxLayout();layout.addLayout(actions);self.buttons=[]
        for label,slot in [('Prepare interface',self.prepare),('Run prepared coupling',self.run),
                           ('Replay retained run',self.replay),('Save draft',self.save),('Open draft',self.open)]:
            button=Q.QPushButton(label);button.clicked.connect(slot);actions.addWidget(button);self.buttons.append(button)
        self.run_button=self.buttons[1];self.run_button.setEnabled(False)
        self.cancel_button=Q.QPushButton('Cancel task');self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel);actions.addWidget(self.cancel_button)
        self.details=Q.QPlainTextEdit();self.details.setReadOnly(True);layout.addWidget(self.details,1)
        self.status=Q.QLabel('Choose existing verified source/model files, then prepare a fresh coupling run.')
        self.status.setWordWrap(True);layout.addWidget(self.status)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.poll);self.timer.start(100);self.remember()

    def document(self):return validate_general_fsi_document(dict(format='anvil-general-fsi-draft',version=1,
        fields={k:w.text() for k,w in self.fields.items()}))

    def remember(self):
        parent=self.parent()
        if not hasattr(parent,'_anvil_tool_documents'):parent._anvil_tool_documents={}
        parent._anvil_tool_documents['general_fsi']=self.document()

    def edited(self,*_):
        self.remember();self.prepared=None
        if hasattr(self,'run_button'):self.run_button.setEnabled(False);self.details.clear()

    def choose(self,key):
        if key=='pressure_bundle':value=Q.QFileDialog.getExistingDirectory(self,'Select verified WHISPER pressure bundle')
        elif key=='output':value,_=Q.QFileDialog.getSaveFileName(self,'Choose a fresh prepared run folder')
        else:value,_=Q.QFileDialog.getOpenFileName(self,LABELS[key])
        if value:self.fields[key].setText(value)

    def prepare(self):self.start('prepare')
    def run(self):
        if self.prepared:self.start('run',self.prepared)

    def replay(self):
        directory=Q.QFileDialog.getExistingDirectory(self,'Select retained general FSI run')
        if directory:self.start('replay',directory)

    def start(self,action,directory=None):
        if self.busy:return
        self.busy=True;self.cancel_event.clear();self.pending_document=self.document();self.setup.setEnabled(False)
        for button in self.buttons:button.setEnabled(False)
        self.cancel_button.setEnabled(True);self.status.setText('Preparing interface evidence.' if action=='prepare' else
            'Running owned native coupling and independent checks.' if action=='run' else 'Replaying retained native evidence.')
        fields=self.pending_document['fields'];messages=self.messages;cancel=self.cancel_event
        try:start_background(lambda:general_fsi_worker(action,fields,directory,messages,cancel))
        except Exception as exc:messages.put((action,None,exc))

    def cancel(self):self.cancel_event.set();self.status.setText('Cancellation requested; waiting for owned execution and checks to stop.')

    def poll(self):
        try:action,value,error=self.messages.get_nowait()
        except queue.Empty:return
        self.busy=False;self.setup.setEnabled(True);self.cancel_button.setEnabled(False)
        for button in self.buttons:button.setEnabled(True)
        self.run_button.setEnabled(False)
        if self._closing:self.reject();return
        if self.document()!=self.pending_document:error=ValueError('Draft changed; explicitly replay any retained result.')
        if error or self.cancel_event.is_set():self.prepared=None;self.details.clear();self.status.setText(str(error or 'Canceled.'));return
        self.details.setPlainText(json.dumps(value,indent=2))
        if action=='prepare':
            self.prepared=value['prepared'];self.run_button.setEnabled(True)
            self.status.setText('Interface prepared. Native coupling has not run; press Run prepared coupling to execute.')
        else:
            self.prepared=None
            self.status.setText('Native evidence replay passed within the declared equilibrium tolerances. See scope and compatibility residual.')

    def save(self):
        path,_=Q.QFileDialog.getSaveFileName(self,'Save general FSI draft','general-fsi.json','JSON (*.json)')
        if path:Path(path).write_text(json.dumps(self.document(),indent=2),encoding='utf-8')

    def open(self):
        path,_=Q.QFileDialog.getOpenFileName(self,'Open general FSI draft','','JSON (*.json)')
        if not path:return
        try:
            if Path(path).stat().st_size>32*1024:raise ValueError('Draft exceeds 32 KiB.')
            draft=validate_general_fsi_document(json.loads(Path(path).read_text(encoding='utf-8')))
            for key,value in draft['fields'].items():self.fields[key].setText(value)
            self.edited()
        except Exception as exc:self.status.setText(str(exc))

    def done(self,result):
        if self.busy:self._closing=True;self.cancel();return
        self.remember();self.timer.stop();super().done(result)
    def reject(self):self.done(Q.QDialog.Rejected)
    def closeEvent(self,event):
        if self.busy:self._closing=True;self.cancel();event.ignore()
        else:self.done(Q.QDialog.Rejected);event.accept()
