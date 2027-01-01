"""Release reporting must preserve failures, skips and incomplete sessions."""
from pathlib import Path
import runpy

import pytest

SCRIPT = Path(__file__).resolve().parents[1]/"scripts"/"Test-Release.py"
runner = runpy.run_path(str(SCRIPT))


@pytest.mark.parametrize("kind",["skipped","failure","error"])
def test_incomplete(tmp_path,kind):
    path = tmp_path/"report.xml"
    path.write_text(f'<testsuite><testcase classname="A" name="ok"/>'
                    f'<testcase classname="B" name="bad"><{kind} message="why"/></testcase></testsuite>')
    result=runner["summarize"](path,0)
    key={"skipped":"skipped","failure":"failures","error":"errors"}[kind]
    assert not result["complete"] and result["passed"]==1
    assert result[key]==[dict(test="B.bad",message="why")]


def test_missing_or_failed_session(tmp_path):
    path=tmp_path/"not-yet.xml"
    assert not runner["summarize"](path,0)["complete"]
    path.write_text("<testsuite/>")
    assert not runner["summarize"](path,0)["complete"]
    path.write_text('<testsuite><testcase name="ok"/></testsuite>')
    assert runner["summarize"](path,0)["complete"]
    assert not runner["summarize"](path,1)["complete"]
