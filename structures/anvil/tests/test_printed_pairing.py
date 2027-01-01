"""The printed CAD reader and job evidence must agree on a verified selection."""
import json
import sys

import pytest
from anvil import printed_evidence

pytest.importorskip("anvil.printed_cad")
from test_printed_cad import fixture


def test_form_round_trip(tmp_path,monkeypatch,capsys):
    fixture(tmp_path)
    job=tmp_path/"fixture.job"
    job.write_bytes(b"software check")
    args=["printed_evidence",str(tmp_path),str(job)]
    monkeypatch.setattr(sys,"argv",args)
    assert printed_evidence.main()==0
    doc=json.loads(capsys.readouterr().out)
    doc.update(source="software test",mass_limit_pct=2,cg_limit_mm=.5,coupon_limit_pct=5)
    obs=dict(mass_g=1,cg_mm=[150,50,0],uncertainty_g=.01,uncertainty_mm=.1)
    doc["parts"]["Wing.Web"].update(**obs,specimen="piece",printer="fixture",material="PLA",
        foundry_revision="1",foundry_sha256="1"*64,orientation_deg=[0,0,0])
    doc["assembly"].update(**obs,specimen="kit")
    record=tmp_path/"measurements.json"
    record.write_text(json.dumps(doc))
    args.append(str(record))
    assert printed_evidence.main()==0
    result=json.loads(capsys.readouterr().out)
    assert result["within_bounds"] and result["sizing_on_hold"]
    job.write_bytes(b"changed")
    with pytest.raises(ValueError,match="Job"):
        printed_evidence.main()
