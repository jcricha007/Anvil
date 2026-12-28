"""Single-document VALINOR workbench. Only the host writes its project session."""

from concurrent.futures import Future
import hashlib
import json
import os
from pathlib import Path
import sys
from threading import Thread
import time

from .valinor_models import _summary, decode, describe, read_bytes


EDITABLE = {"solid3d", "solid_eigen", "solid_nonlinear", "structural_project"}
LIMIT = 8192


class Session:
    """Run a bounded, sequential control channel. The host owns the scratch folder."""

    def __init__(self, folder, ui):
        self.folder = Path(folder)
        self.ui = ui
        self.index = 0
        self.accepted = self.pending = None
        self.frozen = False
        self.observed = self.changed = None

    def open(self, message):
        name = message.get("name")
        if (self.index != 1 or not isinstance(name, str) or not 0 < len(name) <= 256
                or any(not c.isprintable() for c in name)):
            raise ValueError("Invalid workbench activation.")
        path = self.folder / "input.json"
        if path.is_symlink() or not path.is_file():
            raise ValueError("The host must supply a local input.json.")
        raw = read_bytes(path)
        if hashlib.sha256(raw).hexdigest() != message.get("sha256"):
            raise ValueError("The selected model changed before opening.")
        kind, model = decode(raw)
        if kind not in EDITABLE:
            raise ValueError("Use the project browser to extract this analysis input.")
        summary = _summary(raw, kind, model)
        baseline = self.ui("open", name, kind, model)
        self.accepted = hashlib.sha256(baseline).hexdigest()
        self.observed, _ = self.ui("observe")
        return {"summary": summary}

    def handle(self, message):
        if type(message.get("id")) is not int or message["id"] != self.index + 1:
            raise ValueError("Out-of-order workbench request.")
        self.index += 1
        action = message.get("action")
        if action == "open":
            return self.open(message)
        if self.accepted is None:
            raise ValueError("No model is open.")
        if action == "ack":
            if not self.pending or self.pending != message.get("sha256"):
                raise ValueError("Unexpected model acknowledgement.")
            self.accepted, self.pending = self.pending, None
            self.ui("ack")
            return {}
        if action == "resume":
            self.frozen = False
            self.ui("resume")
            return {}
        if action == "quit" and self.frozen and not self.pending:
            return {"quit": True}
        if self.frozen:
            raise ValueError("Resume the editor before sending another request.")
        if action == "focus":
            self.ui("focus")
            return {}
        if action not in ("poll", "sync", "freeze"):
            raise ValueError("Unsupported workbench request.")
        if self.pending:
            raise ValueError("Acknowledge the previous update first.")

        # Poll only the inexpensive edit marker until input has settled. Explicit
        # synchronization always reads and validates the full native editor state.
        marker, flags = self.ui("observe")
        now = time.monotonic()
        if marker != self.observed:
            self.observed, self.changed = marker, now
        if action == "poll" and not flags["save"] and not flags["close"]:
            if self.changed is None:
                return dict(flags, dirty=False)
            if now - self.changed < 1.5:
                return dict(flags, dirty=True)
        freezing = action == "freeze"
        raw = self.ui("capture", freezing)
        try:
            digest = hashlib.sha256(raw).hexdigest()
            result = dict(flags, dirty=digest != self.accepted)
            if result["dirty"]:
                result["summary"] = describe(raw)
                with (self.folder / f"update-{self.index}.json").open("xb") as output:
                    output.write(raw)
                self.pending = digest
            self.changed = None
            self.frozen = freezing
            if action == "poll":
                self.ui("polled")
            return result
        except Exception:
            if freezing:
                self.ui("resume")
            raise

    def serve(self, reader, writer):
        quitting = False
        try:
            while raw := reader.readline(LIMIT + 1):
                if len(raw) > LIMIT or not raw.endswith(b"\n"):
                    return
                message = json.loads(raw.decode("utf-8"))
                if not isinstance(message, dict):
                    return
                try:
                    result = self.handle(message)
                except Exception as error:
                    result = {"error": str(error)[:512] or "Unable to synchronize the editor."}
                reply = {"id": self.index, **result}
                writer.write(json.dumps(reply, allow_nan=False).encode() + b"\n")
                writer.flush()
                if result.get("quit"):
                    quitting = True
                    return
        except (OSError, ValueError, RecursionError):
            pass
        finally:
            self.ui("quit" if quitting else "disconnect")


def launch():
    # Third-party CAD libraries may print diagnostics. Keep stdout for the host.
    from PySide6 import QtCore as C, QtWidgets as Q
    from .valinor_editor import Editor

    app = Q.QApplication.instance() or Q.QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    desktop = Editor()

    class Dispatch(C.QObject):
        requested = C.Signal(object)

        def __init__(self):
            super().__init__()
            self.requested.connect(self.invoke, C.Qt.QueuedConnection)

        def invoke(self, call):
            future, action, args = call
            try:
                future.set_result(getattr(desktop, action)(*args))
            except Exception as error:
                future.set_exception(error)

        def call(self, action, *args):
            future = Future()
            self.requested.emit((future, action, args))
            return future.result()

    dispatch = Dispatch()
    session = Session(Path.cwd(), dispatch.call)
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0) as pipe:
        if sys.stderr is not None:
            os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        else:
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
        reader = Thread(target=session.serve, args=(sys.stdin.buffer, pipe), daemon=True)
        C.QTimer.singleShot(0, reader.start)
        return app.exec()
