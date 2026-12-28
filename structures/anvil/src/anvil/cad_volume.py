"""Adaptive volume integration over the selected SI CAD body, independent of its mesh."""
import math
from .models import CaseError


def adaptive_volume(path):
    try:
        from OCP.BRep import BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.TopoDS import TopoDS_Shape
        from OCP.TopAbs import TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer
    except ImportError as exc:
        raise CaseError('Thin-feature CAD meshing requires cadquery-ocp-novtk==7.9.3.1.1; install ANVIL with its workbench3d extra.') from exc
    shape = TopoDS_Shape()
    if not BRepTools.Read_s(shape, str(path), BRep_Builder()):
        raise CaseError('Could not read selected CAD for volume verification.')
    solids = TopExp_Explorer(shape, TopAbs_SOLID)
    if not solids.More():
        raise CaseError('Volume verification requires one closed CAD solid.')
    solid = solids.Current()
    solids.Next()
    if solids.More() or not BRepCheck_Analyzer(solid).IsValid():
        raise CaseError('Volume verification requires one valid CAD solid.')
    values, errors, tolerances = [], [], []
    for tolerance in (1e-7, 1e-9, 1e-11, 1e-13):
        props = GProp_GProps()
        error = BRepGProp.VolumeProperties_s(solid, props, tolerance, True)
        values.append(float(props.Mass()))
        errors.append(float(error))
        tolerances.append(tolerance)
        if not math.isfinite(values[-1]) or values[-1] <= 0 or not math.isfinite(errors[-1]) or errors[-1] < 0:
            raise CaseError('Adaptive CAD volume integration returned invalid volume/error estimates.')
        # A valid trimmed surface may need tighter integration than the initial
        # pass. Require two successive accepted estimates and stable volume;
        # retain every attempted tolerance instead of relaxing the criterion.
        if (len(values) >= 2 and max(errors[-2:]) <= 1e-5
                and abs(values[-2] - values[-1]) / values[-1] <= 1e-5):
            return dict(method='OpenCASCADE adaptive surface integration', volume_m3=values[-1],
                        tolerances=tolerances, volumes_m3=values, estimated_relative_errors=errors)
    raise CaseError('Adaptive CAD volume integration did not converge.')
