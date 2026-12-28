import hashlib
import json

import pytest

from anvil.willow_shaft import read_transfer, shaft_case


def transfer(root):
    payload = {"anvil.json": b'{"shape":"step","step_units":"mm","mesh_size_m":0.001}',
               "component.step": b"fixture", "design.json": b"{}"}
    for filename, content in payload.items():
        (root/filename).write_bytes(content)
    hashes = {k: hashlib.sha256(v).hexdigest() for k,v in payload.items()}
    data = dict(schema_version=1, component="Motor_shaft", flow_axis="-Z", units="mm",
                sha256=hashes, design_revision="sha256:"+hashes["design.json"])
    (root/"transfer.json").write_text(json.dumps(data))
    return data


def test_read_and_bind(tmp_path):
    manifest = transfer(tmp_path)
    data, recipe = read_transfer(tmp_path)
    assert data == manifest
    assert recipe.mesh_size_m == .001
    for name in manifest["sha256"]:
        transfer(tmp_path)
        (tmp_path/name).write_bytes(b"changed")
        with pytest.raises(ValueError, match="digest"):
            read_transfer(tmp_path)


@pytest.mark.parametrize("key,value", [("component","Battery"), ("units","m"), ("design_revision","other")])
def test_wrong_transfer(tmp_path, key, value):
    manifest = transfer(tmp_path)
    manifest[key] = value
    (tmp_path/"transfer.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        read_transfer(tmp_path)


@pytest.mark.parametrize("force", [[0,0,0], [0,float("inf"),0], [1,2]])
def test_invalid_load_before_case(force):
    with pytest.raises(ValueError):
        shaft_case(None, None, force)
