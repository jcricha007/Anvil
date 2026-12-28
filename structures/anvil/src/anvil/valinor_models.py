"""Validate portable model bytes without interpreting paths or starting native jobs."""

import hashlib
from importlib import import_module
import json
import math
from pathlib import Path

from pydantic import ValidationError


MAX_BYTES = 128 * 1024**2
# The dispatch table belongs to the application. No module or class name is
# ever taken directly from the project file.
_MODELS = {
    "plane_stress": ("models", "AnalysisCase"),
    "mesh_project": ("regions", "MeshProject"),
    "planar_mesh": ("mesh", "MeshDefinition"),
    "planar_geometry": ("geometry", "GeometryRequest"),
    "solid_geometry": ("solids", "SolidGeometry"),
    "solid_mesh": ("solids", "SolidMesh"),
    "solid3d": ("solids", "SolidCase"),
    "solid_eigen": ("solid_eigen", "SolidEigenRequest"),
    "solid_nonlinear": ("solid_nonlinear", "SolidNonlinearRequest"),
    "structural_project": ("structural_projects", "StructuralProject"),
    "bonded_assembly": ("assemblies", "BondedAssemblyCase"),
    "bonded_bar": ("assembly_meshing", "BondedBarRequest"),
    "frame2d": ("structural", "StructuralCase"),
    "flat_shell": ("structural", "StructuralCase"),
    "beam_cantilever": ("beams", "BeamCantilever"),
    "shell_panel": ("shell_models", "ShellCase"),
    "airframe_shell": ("airframe_shell_models", "AirframeShellCase"),
    "composite_laminate_section": ("composite_laminates", "LaminateRequest"),
    "layered_composite_case": ("layered_composite_models", "LayeredCompositeCase"),
    "planar_contact": ("contact", "ContactRecipe"),
    "planar_contact_mesh": ("contact", "ContactRequest"),
    "contact_sensitivity": ("contact_studies", "ContactStudy"),
    "steady_thermal": ("thermal", "ThermalCase"),
    "steady_thermal_solid": ("thermal_solids", "SolidThermalCase"),
    "thermal_bar": ("thermal_solid_meshing", "ThermalBarRequest"),
    "thermoelastic_setup": ("thermoelastic_solids", "ThermoelasticSetup"),
    "thermoelastic_solid": ("thermoelastic_solids", "ThermoelasticCase"),
    "transient_thermal_bar": ("transient_thermal_meshing", "TransientBarRequest"),
    "transient_thermal_solid": ("transient_thermal", "TransientThermalCase"),
    "transient_thermal_timestep_study": ("transient_thermal_studies", "TransientThermalStudy"),
    "modal_study": ("modal_studies", "ModalStudyRequest"),
    "prestressed_modal": ("prestressed_modal", "PrestressedModalRequest"),
    "nonlinear_study": ("nonlinear_studies", "NonlinearStudyRequest"),
    "forced_dynamics": ("forced_dynamics", "ForcedDynamicsRequest"),
    "forced_mode_study": ("forced_dynamics_studies", "ForcedModeStudy"),
    "forced_time_study": ("forced_time_studies", "ForcedTimeStudy"),
    "forced_joint_study": ("forced_joint_studies", "ForcedJointStudy"),
    "plate_study": ("studies", "StudyRequest"),
    "mesh_project_study": ("project_studies", "ProjectStudyRequest"),
    "refined_box_mesh": ("mesh_refinement", "RefinedBoxGeometry"),
    "pressure_surface": ("transfer", "PressureSurface"),
    "workflow": ("workflow", "WorkflowProject"),
    "moose_conduction": ("moose_conduction", "MooseConduction"),
    "moose_mesh_study": ("moose_study", "MooseMeshStudy"),
    "fenics_precice_thermal_reference": ("fenics_coupling", "ThermalPairReference"),
    "laminate_editor_draft": ("composite_laminate_documents", "LaminateDocument"),
    "strength_assessment": ("strength_models", "StrengthRequest"),
    "displacement_static": ("displacement", "DisplacementRequest"),
    "harmonic_reconstruction": ("harmonic", "HarmonicRequest"),
    "harmonic_sensitivity": ("harmonic_studies", "HarmonicSensitivityRequest"),
    "harmonic_frequency_refinement": ("harmonic_refinement", "HarmonicRefinementRequest"),
}


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON fields are not supported.")
        obj[key] = value
    return obj


def _finite(number):
    value = float(number)
    if not math.isfinite(value):
        raise ValueError("Non-finite numbers cannot be transferred.")
    return value


def _kind(obj):
    if "kind" in obj:
        return obj["kind"]
    if "analysis" in obj or "constraints" in obj:
        return "plane_stress"
    if "points_m" in obj and "pressure_pa" in obj:
        return "pressure_surface"
    if "systems" in obj:
        return "workflow"
    if "left_temperature_k" in obj and "area_m2" in obj:
        return "moose_conduction"
    if "case" in obj and "levels" in obj:
        return "moose_mesh_study"
    if "shape" in obj:
        return "planar_geometry" if obj["shape"] in ("plate_hole", "filleted_l_bracket") else "solid_geometry"
    for field, kind in (("plate", "plate_study"), ("project", "mesh_project_study"),
                        ("mesh", "mesh_project"), ("tetrahedra", "solid_mesh"),
                        ("triangles", "planar_mesh")):
        if field in obj:
            return kind
    return None


def decode(raw):
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("ANVIL models must be nonempty and at most 128 MiB.")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                         parse_float=_finite, parse_constant=_finite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Expected a UTF-8 ANVIL model JSON file.") from exc
    if not isinstance(obj, dict):
        raise ValueError("Expected an ANVIL model object.")
    if obj.get("format") in ("anvil-shell-draft", "anvil-airframe-shell-draft"):
        from .tool_documents import validate_tool_documents

        key = "shell" if obj["format"] == "anvil-shell-draft" else "airframe_shell"
        return key + "_draft", validate_tool_documents({key: obj})[key]
    kind = _kind(obj)
    if not isinstance(kind, str) or kind not in _MODELS:
        raise ValueError("Unsupported ANVIL model type. Choose a saved input model.")
    module, cls = _MODELS[kind]
    try:
        implementation = import_module("." + module, __package__)
        if kind == "moose_conduction":
            model = implementation.validated_case(obj)
        else:
            model = getattr(implementation, cls).model_validate(obj)
    except ValidationError as exc:
        raise ValueError(f"Invalid {kind} model. {exc.errors(include_input=False)[0]['msg']}") from exc
    return kind, model


def read_bytes(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("ANVIL models must be nonempty and at most 128 MiB.")
    return data


def describe(raw):
    """A path-free review record. Never include filenames, material names or solver options."""
    return _summary(raw, *decode(raw))


def _summary(raw, kind, model):
    """Summarize a validated model without parsing the same mesh twice."""
    case = getattr(model, "case", model)
    if kind == "mesh_project_study":
        case = model.project
    assignments = case.setup if kind in {"mesh_project", "mesh_project_study"} else case
    mesh = getattr(case, "mesh", case)
    nodes = getattr(mesh, "nodes", getattr(mesh, "points_m", []))
    cells = (getattr(mesh, "tetrahedra", None) or getattr(mesh, "triangles", None)
             or getattr(mesh, "members", []))
    scenarios = getattr(case, "cases", [])
    return {
        "schema": "anvil-review/1", "kind": kind, "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "nodes": len(nodes), "elements": len(cells),
        "bodies": len(getattr(case, "bodies", [])), "cases": len(scenarios),
        "supports": sum(len(getattr(assignments, attr, [])) for attr in ("supports", "constraints"))
                    + sum(len(s.boundaries) for s in scenarios),
        "loads": sum(len(getattr(assignments, attr, [])) for attr in (
                     "loads", "forces", "surface_loads", "edge_forces", "edge_tractions", "point_forces"))
                 + sum(len(s.loads) for s in scenarios),
    }
