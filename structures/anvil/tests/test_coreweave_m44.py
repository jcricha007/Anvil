import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.design_tree import package, unpack, safe


def test_relocate_and_restore(tmp_path):
    work = tmp_path/"work"
    work.mkdir()
    (work/"data.json").write_bytes(b"{}")
    (work/"ignore.exe").touch()
    path = tmp_path/"A.cwproj"
    history = package(path, specimen(90), [specimen()], work)
    back, folder = unpack(path, tmp_path)
    assert history == back == [specimen(), specimen(90)]
    assert folder != work and list(folder.iterdir()) == [folder/"data.json"]
    assert (folder/"data.json").read_bytes() == b"{}"
    with pytest.raises(FileExistsError):
        package(path, specimen())


@pytest.mark.parametrize("name", ["../a.json", "C:/a.json", "a:/x.json", "a/NUL.json", "a\\b.json", "a./x.json"])
def test_paths(name):
    with pytest.raises(ValueError):
        safe(name)
