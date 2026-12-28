"""Optional real Qt/VTK review and workbench lifecycle checks."""

from pathlib import Path
import os
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode",["review","spatial","workbench"])
def test_thermoelastic_desktop(tmp_path,mode):
    pytest.importorskip("PySide6")
    environment=os.environ.copy()
    if mode=="review":environment["QT_QPA_PLATFORM"]="offscreen"
    else:
        if environment.get("ANVIL_QT_TEST")!="1":pytest.skip("Set ANVIL_QT_TEST=1 for thermoelastic desktop routing")
        pytest.importorskip("pyvistaqt")
        display=environment.pop("ANVIL_QT_TEST_DISPLAY",None)
        if display:
            environment["DISPLAY"]=display;environment.pop("PYVISTA_OFF_SCREEN",None)
    p=subprocess.run([sys.executable,str(Path(__file__).with_name("qt_thermoelastic_acceptance.py")),str(tmp_path),mode],
        env=environment,capture_output=True,text=True,timeout=120)
    assert p.returncode==0,p.stdout+"\n"+p.stderr
