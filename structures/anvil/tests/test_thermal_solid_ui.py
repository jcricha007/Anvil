"""Real Qt review plus opt-in VTK/desktop lifecycle in isolated processes."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode",["review","spatial","workbench"])
def test_thermal_desktop(tmp_path,mode):
    pytest.importorskip("PySide6")
    environment=os.environ.copy()
    if mode=="review":environment["QT_QPA_PLATFORM"]="offscreen"
    else:
        if environment.get("ANVIL_QT_TEST")!="1":pytest.skip("Set ANVIL_QT_TEST=1 for thermal desktop routing")
        pytest.importorskip("pyvistaqt")
        display=environment.pop("ANVIL_QT_TEST_DISPLAY",None)
        if display:
            environment["DISPLAY"]=display;environment.pop("PYVISTA_OFF_SCREEN",None)
    helper=Path(__file__).with_name("qt_thermal_solid_acceptance.py")
    p=subprocess.run([sys.executable,str(helper),str(tmp_path),mode],env=environment,capture_output=True,text=True,timeout=120)
    assert p.returncode==0,p.stdout+"\n"+p.stderr
    assert f"thermal solid {mode} checks passed" in p.stdout
