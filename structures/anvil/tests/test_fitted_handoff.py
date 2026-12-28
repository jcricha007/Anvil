from zipfile import ZipFile

import pytest
pytest.importorskip("scipy")
from anvil.fitted_handoff import inherit
from test_fitted_assembly import fixture


def package(kit, step):
    step.write_bytes((kit/"structure.step").read_bytes())
    archive = step.with_suffix(".step.anvil.zip")
    with ZipFile(archive, "w") as out:
        for path in kit.iterdir():
            if path.name != "structure.step":
                out.write(path, path.name)
    return archive


def test_active_step_kit_and_stale_link(tmp_path):
    kit, step = tmp_path/"kit", tmp_path/"plane.step"
    fixture(kit)
    assert inherit("", tmp_path) is None and inherit(step, tmp_path) is None
    assert inherit(kit/"structure.step", tmp_path)[0] == kit
    archive = package(kit, step)
    folder, link = inherit(step, tmp_path)
    assert (folder/"load-path.json").read_bytes() == (kit/"load-path.json").read_bytes()
    link.check(str(step))
    with pytest.raises(ValueError, match="changed"):
        link.check(kit/"structure.step")
    archive.write_bytes(archive.read_bytes()+b" ")
    with pytest.raises(ValueError, match="changed"):
        link.check(step)


@pytest.mark.parametrize("change", ["step", "load-path.json", "../outside", "extra", "truncated"])
def test_refuse_invalid_automatic_input(tmp_path, change):
    kit, step = tmp_path/"kit", tmp_path/"plane.step"
    fixture(kit)
    if change == "load-path.json":
        (kit/change).write_bytes(b"{}")
    archive = package(kit, step)
    if change == "step":
        step.write_bytes(b"changed")
    if change in ("../outside", "extra"):
        with ZipFile(archive, "a") as out:
            out.writestr(change, b"bad")
    if change == "truncated":
        archive.write_bytes(b"bad")
    with pytest.raises(ValueError):
        inherit(step, tmp_path)
    assert not (tmp_path/"outside").exists()
