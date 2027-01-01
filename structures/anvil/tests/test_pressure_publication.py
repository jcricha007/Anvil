"""A cancelled WHISPER export must not replace previously reviewed pressure."""
import pytest

whisper = pytest.importorskip("whisper.pressure_exchange")
from test_pressure_exchange import source


def test_cancel_publish_replay(tmp_path):
    run = source(tmp_path)
    cfg = dict(marker="interface", reference_pressure_pa=100325)
    history = []
    for cycle in range(3):
        dest = tmp_path/f"wall-{cycle}"
        calls = 0

        def checkpoint():
            nonlocal calls
            calls += 1
            if calls == 4:
                raise InterruptedError("cancel")

        with pytest.raises(InterruptedError):
            whisper.export_pressure(run,dest,**cfg,checkpoint=checkpoint)
        assert not dest.exists() and not list(tmp_path.glob(".pressure-*"))
        record = whisper.export_pressure(run,dest,**cfg)
        history.append((dest,record,(dest/"pressure.json").read_bytes()))
        with pytest.raises((ValueError,FileExistsError)):
            whisper.export_pressure(run,dest,**cfg)
        for path,packet,original in history:
            assert (path/"pressure.json").read_bytes()==original
            assert whisper.inspect_pressure(path)==packet
