"""Cancellable WHISPER evidence review without blocking the Qt event loop."""
import queue
import threading
from PySide6 import QtCore, QtWidgets as Q
from .background import start_background
from .whisper_exchange import inspect_whisper_export


class WhisperExchangeDialog(Q.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("WHISPER → ANVIL | Evidence review")
        self.resize(820, 620)
        self.directory = None
        self.receipt_sha256 = None
        self.busy = False
        self._close_pending = False
        self.messages = queue.Queue()
        self.cancel_event = threading.Event()
        layout = Q.QVBoxLayout(self)
        heading = Q.QLabel("Review CFD evidence alongside your structural model")
        heading.setObjectName("workflowHeading")
        layout.addWidget(heading)
        note = Q.QLabel("Choose a WHISPER exported run folder containing receipt.json and source/. "
                        "The bundled source and reports are replayed by WHISPER before display. "
                        "This review does not apply pressure, temperature or forces to the active solid.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.path_label = Q.QLabel("No WHISPER export selected")
        self.path_label.setTextFormat(QtCore.Qt.PlainText)
        self.path_label.setWordWrap(True)
        layout.addWidget(self.path_label)
        row = Q.QHBoxLayout()
        self.choose_button = Q.QPushButton("Choose WHISPER export…")
        self.choose_button.clicked.connect(self.choose)
        row.addWidget(self.choose_button)
        self.verify_button = Q.QPushButton("Recheck saved source")
        self.verify_button.setEnabled(False)
        self.verify_button.clicked.connect(self.begin)
        row.addWidget(self.verify_button)
        self.cancel_button = Q.QPushButton("Cancel review")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self.cancel_event.set())
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.status = Q.QLabel("Evidence review only. Pressure-field mapping is a separate workflow milestone.")
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = Q.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Quantity", "Verified snapshot"])
        self.table.setEditTriggers(Q.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, Q.QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        layout.addWidget(self.table, 1)
        self.notes = Q.QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(140)
        layout.addWidget(self.notes)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def choose(self):
        directory = Q.QFileDialog.getExistingDirectory(self, "Choose WHISPER exported run")
        if directory:
            self.directory = directory
            self.receipt_sha256 = None
            self.path_label.setText(directory)
            self.begin()

    def begin(self):
        if self.busy or not self.directory:
            return
        self.busy = True
        self.cancel_event = threading.Event()
        self.table.setRowCount(0)
        self.notes.clear()
        self.status.setText("Verifying bundled CFD evidence…")
        self.choose_button.setEnabled(False)
        self.verify_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        directory, pin = self.directory, self.receipt_sha256
        messages, cancelled = self.messages, self.cancel_event

        def checkpoint():
            if cancelled.is_set():
                raise RuntimeError("Review cancelled; no data was applied.")

        def work():
            try:
                value = inspect_whisper_export(directory, expected_receipt_sha256=pin, checkpoint=checkpoint)
                checkpoint()
                messages.put((value, None))
            except Exception as exc:
                messages.put((None, str(exc)))

        start_background(work)

    def poll(self):
        try:
            value, error = self.messages.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        self.choose_button.setEnabled(True)
        self.verify_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._close_pending:
            self.reject()
            return
        if self.cancel_event.is_set():
            self.status.setText("Review cancelled; no data was applied.")
        elif error:
            self.status.setText("Review unavailable: " + error)
        else:
            self.receipt_sha256 = value["receipt_sha256"]
            self.status.setText("Source consistency verified. Numerical: " + value["numerical"] +
                                ". Physical validation: " + value["physical"] + ". No loads applied.")
            rows = [(name.replace("_", " ").capitalize(), value[name]) for name in
                    ("execution", "integrity", "numerical", "physical", "receipt_binding", "source_sha256", "receipt_sha256")]
            for key in ("lift", "drag", "side_force", "rolling_moment", "pitching_moment", "yawing_moment"):
                number = value["coefficients"].get(key)
                rows.append((key.replace("_", " ").capitalize() + " coefficient [1]",
                             "Unavailable" if number is None else f"{number:.8g}"))
            self.table.setRowCount(len(rows))
            for index, (name, content) in enumerate(rows):
                self.table.setItem(index, 0, Q.QTableWidgetItem(name))
                self.table.setItem(index, 1, Q.QTableWidgetItem(str(content)))
            self.table.resizeColumnToContents(0)
            self.notes.setPlainText("Hash consistency is not authenticity or physical qualification.\n" +
                                    "\n".join(value["warnings"]))

    def reject(self):
        if self.busy:
            self._close_pending = True
            self.cancel_event.set()
            self.status.setText("Cancelling review before closing…")
            return
        self.timer.stop()
        super().reject()

    def closeEvent(self, event):
        if self.busy:
            self.reject()
            event.ignore()
        else:
            self.timer.stop()
            event.accept()
