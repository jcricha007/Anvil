"""Mock COM ownership/error behavior only; real export has a separate native gate."""

import json, sys
from pathlib import Path
from types import SimpleNamespace
import pytest
from anvil import solidworks_bridge as bridge
from anvil.models import SolveError, CaseError


@pytest.mark.parametrize("mode", ["success", "reused", "open-failed", "save-failed"])
@pytest.mark.parametrize("suffix", ["sldprt", "sldasm"])
def test_read_only_dedicated_export_and_cleanup(tmp_path, monkeypatch, mode, suffix):
    source = tmp_path / ("model." + suffix)
    source.write_bytes(b"unmodified source")
    (tmp_path / "request.json").write_text(json.dumps({"source": str(source)}))
    calls = []

    class Variant:
        def __init__(self, kind, value):
            self.value = value

    def save(name, version, options, pdf, advanced, error, warning):
        calls.append(("save", name, version, options))
        if mode == "save-failed":
            error.value = 8
            return False
        Path(name).write_text("ISO-10303-21;\n")
        return True

    doc = SimpleNamespace(
        GetPathName=lambda: str(source),
        ClearSelection2=lambda all: calls.append(("clear", all)),
        GetTitle=lambda: "part.sldprt",
        Extension=SimpleNamespace(SaveAs3=save),
    )

    def opendoc(path, kind, options, config, error, warning):
        calls.append(("open", path, kind, options))
        if mode == "open-failed":
            error.value = 2
            return None
        return doc

    app = SimpleNamespace(
        GetProcessID=lambda: 22,
        Visible=True,
        OpenDoc6=opendoc,
        ActivateDoc3=lambda *a: doc,
        RevisionNumber=lambda: "33.0",
        CloseDoc=lambda title: calls.append(("close", title)),
        ExitApp=lambda: calls.append(("exit",)),
    )
    client = SimpleNamespace(DispatchEx=lambda name: app, VARIANT=Variant)
    pythoncom = SimpleNamespace(
        CoInitialize=lambda: calls.append(("initialize",)),
        CoUninitialize=lambda: calls.append(("uninitialize",)),
        VT_BYREF=1,
        VT_I4=2,
    )
    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setattr(bridge, "_pids", lambda: {22} if mode == "reused" else {11})
    monkeypatch.setattr(
        bridge,
        "_process_identity",
        lambda pid: {"pid": pid, "image": "SLDWORKS.exe", "created": 123},
    )
    if mode == "success":
        bridge._export(tmp_path)
        assert (tmp_path / "converted.step").is_file()
        assert json.loads((tmp_path / "solidworks-export.json").read_text())[
            "dedicated_instance"
        ]
    else:
        with pytest.raises(SolveError):
            bridge._export(tmp_path)
    assert source.read_bytes() == b"unmodified source"
    assert calls[-1] == ("uninitialize",)
    if mode == "reused":
        assert not any(c[0] in {"open", "exit", "close"} for c in calls)
    else:
        assert ("open", str(source), 2 if suffix == "sldasm" else 1, 3) in calls
        assert ("exit",) in calls


def test_nonwindows_bridge_fails_before_creating_run(tmp_path):
    if __import__("os").name == "nt":
        pytest.skip("Non-Windows contract")
    with pytest.raises(CaseError, match="Windows"):
        bridge.convert_solidworks(tmp_path / "part.sldprt", tmp_path / "runs")
    assert not (tmp_path / "runs").exists()
