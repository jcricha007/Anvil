"""Windows dispatch and replay with manufactured records. No executable is launched."""
import json
import os
import shutil
import sys
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("whisper.pressure_exchange")
from whisper import standalone_windows
from whisper.preparation import verify_prepared
from anvil import general_fsi_native as native
from anvil.fitted_exchange import exchange
from anvil.fitted_native_exchange import run
from test_fitted_exchange import setup
from test_fitted_pair import TET, exterior

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows participant")


@pytest.mark.parametrize("fault", ["none", "cancel", "mesh", "binary"])
def test_dispatch_and_replay(tmp_path, monkeypatch, fault):
    _, plan = setup(tmp_path, monkeypatch, "su2")
    visited = []
    cancel = Event()
    target = tmp_path/"owned"
    # Only the digest is needed here. Replace BOTH native calls before entering run().
    executable = Path(sys.executable)
    if fault == "binary":
        executable = tmp_path/"pin.exe"
        executable.write_bytes(b"before")

    def move(reference, config, packet, motion, output, exe, budget):
        visited.append("motion")
        assert exe == executable and packet["marker"] == "interface"
        if fault == "cancel":
            cancel.set()
        if fault == "binary":
            executable.write_bytes(b"changed")
        src = exterior(tmp_path/"moved", monkeypatch, points=TET+motion)
        if fault == "mesh":
            return reference
        return (src/"inputs/mesh.su2").read_bytes()

    def solve(package, output, *, executable, timeout_seconds, cancel):
        visited.append("flow")
        assert executable == options["su2_cfd"] and 0 < timeout_seconds <= 120
        cancel.check()
        verify_prepared(package)
        moved = tmp_path/"moved/job/run"
        for name in ("mesh.su2", "case.cfg"):
            assert (package/"native"/name).read_bytes() == (moved/"inputs"/name).read_bytes()
        shutil.copytree(moved, output)

    monkeypatch.setattr(native, "deform_reference", move)
    monkeypatch.setattr(standalone_windows, "execute_prepared", solve)
    options = dict(su2_def=executable, su2_cfd=executable, cancel_event=cancel,
                   recipe=dict(walls=["interface"], farfield=["outer"]))
    if fault == "none":
        report = run(plan, tmp_path, target, **options)
        assert visited == ["motion", "flow"]
        assert json.loads((target/"equilibrium.json").read_text()) == report
        assert exchange(json.loads((target/"replay.json").read_text()), target) == report
    else:
        with pytest.raises(InterruptedError if fault == "cancel" else ValueError):
            run(plan, tmp_path, target, **options)
        assert visited == ["motion"]
        assert not (target/"equilibrium.json").exists()
