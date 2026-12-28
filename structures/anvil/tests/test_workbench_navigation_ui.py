"""Isolated Qt process so it cannot conflict with Tk tests."""
import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_navigation_and_cancellable_exchange(tmp_path):
    pytest.importorskip('PySide6')
    pytest.importorskip('pyvistaqt')
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    helper = Path(__file__).with_name('qt_navigation_acceptance.py')
    result = subprocess.run([sys.executable, str(helper), str(tmp_path)], env=env,
                            capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path/'navigation-passed.txt').read_text() == 'passed'
