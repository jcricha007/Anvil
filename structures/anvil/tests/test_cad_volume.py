"""Independent CAD volume integration and body selection checks."""
import pytest
pytest.importorskip('OCP')
from OCP.BRep import BRep_Builder
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools
from OCP.TopoDS import TopoDS_Compound
from anvil.cad_volume import adaptive_volume
from anvil.models import CaseError


def test_adaptive_volume_matches_analytic_solid(tmp_path):
    path = tmp_path / 'box.brep'
    BRepTools.Write_s(BRepPrimAPI_MakeBox(.3, .05, .05).Shape(), str(path))
    result = adaptive_volume(path)
    assert result['volume_m3'] == pytest.approx(.00075, rel=1e-10)
    assert max(result['estimated_relative_errors']) <= 1e-5


def test_adaptive_volume_refuses_multiple_bodies(tmp_path):
    builder, assembly = BRep_Builder(), TopoDS_Compound()
    builder.MakeCompound(assembly)
    builder.Add(assembly, BRepPrimAPI_MakeBox(.3, .05, .05).Shape())
    builder.Add(assembly, BRepPrimAPI_MakeBox(.2, .05, .05).Shape())
    path = tmp_path / 'assembly.brep'
    BRepTools.Write_s(assembly, str(path))
    with pytest.raises(CaseError, match='one valid CAD solid'):
        adaptive_volume(path)


@pytest.mark.parametrize('errors,passes', [([1e-4, 1e-8, 1e-10], True), ([1e-3]*4, False)])
def test_integration_refines_until_two_estimates_meet_original_tolerance(tmp_path, monkeypatch, errors, passes):
    from OCP.BRepGProp import BRepGProp
    path = tmp_path/'box.brep'
    BRepTools.Write_s(BRepPrimAPI_MakeBox(.3, .05, .05).Shape(), str(path))
    integrate = BRepGProp.VolumeProperties_s
    attempted = []
    def controlled(shape, props, tolerance, closed):
        integrate(shape, props, tolerance, closed)
        attempted.append(tolerance)
        return errors[len(attempted)-1]
    monkeypatch.setattr(BRepGProp, 'VolumeProperties_s', controlled)
    if passes:
        result = adaptive_volume(path)
        assert result['tolerances'] == [1e-7, 1e-9, 1e-11]
        assert result['estimated_relative_errors'] == errors
        assert result['volume_m3'] == pytest.approx(.00075, rel=1e-10)
    else:
        with pytest.raises(CaseError, match='did not converge'):
            adaptive_volume(path)
        assert attempted == [1e-7, 1e-9, 1e-11, 1e-13]
